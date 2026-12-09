# Sync

How a day written on one device reaches the others, and why a day is never lost or silently overwritten along the way. This page
is for anyone who works on the server or on a client (the web app, the iOS app, the Android app to come), and for anyone who wants
to understand what happens between a tap on a phone and the same day appearing in a browser.

The rules here come from the contract, [`moncycle_app_open_api.yaml`](../www_data/api/moncycle_app_open_api.yaml) (section 8,
"Keeping a local copy in sync"). That file is authoritative. This page explains it, says how each client applies it, and lists what
an audit of the four code bases found (December 2026).

- [In one minute](#in-one-minute)
- [What is synced](#what-is-synced)
- [The server side](#the-server-side)
- [The loop a client runs](#the-loop-a-client-runs)
- [Two devices, one day: revisions and conflicts](#two-devices-one-day-revisions-and-conflicts)
- [The clients](#the-clients)
- [Audit findings](#audit-findings)
- [Changing the sync](#changing-the-sync)
- [Where it lives in the code](#where-it-lives-in-the-code)

## In one minute

- **The server is the meeting point, not the master of the device.** Each client keeps its own copy (localStorage on the web, a
  SwiftData store on iOS, Room on Android) and works on it offline. Sync sends local changes to the server and pulls what other
  devices wrote.
- **One endpoint pulls everything:** `GET /api/v3/timeline_sync?since=<cursor>`. The cursor is a timestamp **from the server's
  clock** that the client keeps and sends back unchanged. A device's own clock never decides what it receives.
- **One endpoint writes a day:** `POST /api/v3/day/{date}` (the whole day) or `DELETE /api/v3/day/{date}` (clear it). The date is
  the identity of a day: there are no client-side ids to reconcile.
- **Every day has a `revision`**, a counter the server moves by one at every write. A client says which revision its change was
  based on (`If-Match`). If someone else wrote the day in the meantime, the server refuses with `412` and returns its version, and
  **the person chooses which version to keep**. No software picks a side for them.
- **Deletions travel as data.** A cleared day stays as an empty row that comes back in the next sync. A deleted label is simply
  missing from the full list of labels that every sync carries.

## What is synced

| What | How it travels | Notes |
|---|---|---|
| **Days** | Only the ones that changed since the cursor (plus the rest of their cycle, see below) | One day = one date = one observation. Sent whole, read whole. |
| **Labels** (`descriptions`: the words a person uses for sensations and observations) | **The whole list**, at every sync, with `useCount` | They are few, and sending them all is how a deletion reaches a client. |
| **Cycles** (`cycles`: each with its id, first day, type, comment, `finished` and `revision`) | **The whole list**, at every sync, newest first | Same reason. Written with `/api/v3/cycle` (and by `cycleFirstDay` on a day); a cycle made, moved or deleted re-stamps its first day(s), which brings the days after them. |
| **Cycle starts** (`allCyclesFirstDay`) and **pauses** (`allObservationPausedDates`) | **The whole list**, at every sync, newest first | Same reason. Every day also carries its own `cycleFirstDay` / `observationPaused` flags. |
| **Account and settings** | **Not in the sync.** `GET /api/v3/account`, with an `ETag` (a `304` when nothing changed) | Written with `POST /api/v3/account` (partial: only the fields sent change). |

Fields a client never computes and never sends meaningfully: `cycleStartDate`, `cycleDay`, `lastWriteDb` and `revision`. The server
works them out and accepts them on a write only so that a day read can be sent back as it is.

## The server side

### The cursor: the database's clock, with a safety margin

Every write of a day goes through one SQL statement, `db_querie_update_day_timeline()`, which sets `last_write_db =
CURRENT_TIMESTAMP` and `revision = revision + 1`. The sync selects on that column and nothing else:

```
days written since  =  last_write_db >= since - 120 seconds      (SYNC_OVERLAP_SECONDS)
```

`data_sync()` reads `NOW()` **before** it reads anything else, and answers it as `syncTimestamp`. Whatever is written while the
answer is being built is stamped later than that moment, so it comes in the next sync. The 120-second overlap covers writes that
were stamped just before the cursor but committed just after it. As a result, **a client receives some days twice**, and its merge
must tolerate that. In practice, replacing the stored day is enough.

The client's own clock (`lastWriteClientUtc`) is stored and returned, but it never selects what a sync returns. A test,
`test_the_clock_of_the_client_does_not_decide_what_is_sent`, holds the server to that.

### What a sync returns: the changed days and the rest of their cycle

When the first day of a cycle is set or cleared, every following day of that cycle gets a new `cycleStartDate` and `cycleDay`, but
those rows were not written. So `data_sync_days()` does not stop at the written dates: for each one it returns **every day from that
date up to the next cycle start** (`data_cycle_tails()` merges these into a few date ranges, two queries per range). A client
therefore never has to compute a cycle in order to show what the server says. It can recompute cycles for its own unsent changes,
but the server's answer always wins once it arrives.

The first sync (no `since`) returns the whole timeline. The answer is not paged: a day is about 500 bytes, so fifteen years of daily
observations are a few megabytes.

### Deletions without tombstones

- **A cleared day** (`DELETE /day/{date}`, or a `POST` of an empty day) **keeps its row**, empty, with a new stamp and revision. It
  comes back in `days` as an empty day, which a client reads as "forget this day". The revision survives, so the next write of that
  date can still name it.
- **A deleted label** disappears from `descriptions`. Before it is deleted, every day that carries it is stamped and moves its
  revision (`db_querie_update_day_timeline_touch_day_description()`), so those days come back in the sync without it.
- **A renamed or retyped label** does the same: its days are stamped, so every client sees them with the new name.

### Writing a day: one writer per account, two guards

A write of a day (`data_save_day()`, `data_clear_day()`) is one transaction. It starts by locking the account row
(`SELECT ... FOR UPDATE`), so two concurrent requests for one account queue up instead of racing. Under that lock,
`data_day_for_write()` reads the stored day and applies **one** of two guards:

| The request carries | The server compares | Refused with | Meaning |
|---|---|---|---|
| `If-Match: "7"` | the stored revision with 7 (`"0"`: "I believe this day has no row"; `*`: "only if it has one") | **`412 revision_mismatch`**, with `details.current` = the day as it is now | Someone wrote this day after you read it. Nothing was written. |
| no `If-Match` | the stored write moment with the request's `lastWriteClientUtc` | **`409 stale_write`** | A later write exists: yours is an old change being replayed. |

Two details of the clock guard. The **same** moment is accepted, so a write sent twice (a retry after a lost answer) is harmless.
The stored moment counts as **at most** the database's own `last_write_db`, so a device whose clock runs ahead cannot lock the
others out. When `If-Match` matches, the clocks are not compared at all: the client has proved it saw the latest version, so a late
clock must not block it.

A successful write answers the day **in its stored form** (texts cleaned, labels in lower case, the new `revision`) and an `ETag`
holding that revision. A client keeps both, and can write again with that `ETag` without reading the day first.

### Things that move revisions without a `POST /day`

- renaming, retyping or deleting a label (every day that carries it);
- an NFP import (`POST /api/v3/import`), which is an explicit overwrite: it does not check `If-Match` or the clocks, but it does move
  the revisions, so every client's next sync picks the days up and any unsent change made on top of the old version will get a
  `412`.

## The loop a client runs

The contract gives this loop. Each step makes the next one safe:

```
1. SEND    your unsent labels, then your unsent days (POST / DELETE /day/{date}),
           each day with If-Match = the revision the change was based on.
             200/201/204  -> keep the day answered (stored form + new revision)
             412          -> keep your change, put the day aside for the person, carry on
             409          -> (only without If-Match) a later write exists: drop yours
2. ACCOUNT GET /account with If-None-Match              (304 when nothing changed)
3. PULL    GET /timeline_sync?since=<lastSync>          (first time: no parameter)
4. MERGE   - each returned day replaces yours; an empty day means "forget this day";
           - the labels and the lists of cycles and pauses replace yours;
           - EXCEPT a day changed locally since step 1, or one put aside in step 1:
             keep yours and the revision it was based on (the next send gets a 412,
             and the person chooses then)
5. SAVE    syncTimestamp as lastSync, only after step 4 is stored
```

Sending before pulling means a device first gets its own changes onto the server, then receives everything else, including the
server's version of its own days. Saving the cursor last means a crash in the middle repeats the pull instead of skipping it: a
cursor must never be ahead of the data it describes.

## Two devices, one day: revisions and conflicts

This is the scenario the revisions exist for:

> Device B reads 12 March at 9:00 (revision 4). At 10:00 device A changes 12 March: revision 5. At 11:00 B, which was offline, sends
> its own change of 12 March, based on what it saw at 9:00.

Before revisions, the server compared clocks, B's later write won, and A's change was gone without anyone being told. Now:

1. B sends `If-Match: "4"`. The server holds revision 5: **`412 revision_mismatch`**, nothing is written, and `details.current`
   holds A's version.
2. B keeps its change, takes it out of the send queue and puts it in a **list of days to check**. Both versions are kept on the
   device, which goes on sending its other days.
3. The person sees the two versions side by side and chooses:
   - **keep mine**: B sends its version again, with `If-Match: "5"` (the revision of the version the person just saw). Another
     `412` means a third device wrote meanwhile, and the person is shown the new version;
   - **keep the server's**: B drops its change and stores A's day.

There is one automatic settlement. If B's change and the server's day are **the same day** once the computed fields
(`cycleStartDate`, `cycleDay`, `lastWriteDb`, `revision`) and `lastWriteClientUtc` are set aside, label lists are compared as sets
and texts in their stored form, then there is nothing to choose: the client takes the server's day. This happens more often than it
sounds, for example when the same observation is entered on a phone and in a browser.

While a day waits in the list, a sync that brings a **newer** server version updates the server side of the comparison. The person
always chooses against the latest version.

## The clients

All three clients follow the same contract. Where they differ, the difference is deliberate, and the tables below say so. "Android"
describes the **target design** of its study documents (`docs/ARCHITECTURE_CIBLE_SYNCHRONISATION_V3.md`,
`docs/DECISIONS_ARCHITECTURE_SYNC_V3.md` in that repository). None of it is implemented yet, and every backend call is still a stub.

### Local copy and offline work

| | Web app | iOS | Android (target, not built) |
|---|---|---|---|
| Local store | `localStorage`, in the API's own JSON (`data_day_YYYY-MM-DD`, `data_account`, `data_descriptions`...). In memory only on a public device | SwiftData store, file protection `Complete` (no sync while the phone is locked) | Room: business tables plus `day_sync_meta`, `sync_state`, `sync_outbox`, `day_conflict` |
| Works with no account | No: the web app needs a session | **Yes**: local-first, sync is opt-in and never a precondition for using the app | Yes: local today, sync planned |
| Where unsent changes wait | `data_pending` (days), `data_pending_descriptions` (new labels), `data_pending_cycles` (cycles: create, update, delete, release; one per cycle, in the order made) | `Day.hasUnsentChanges` + `baseRevision` on the day itself; `PendingLabelOperation`; `StoredCycle.pending` (cycles: create, update, delete, release; one per cycle, sent in the order made) | `sync_outbox` (intentions, no content), context persisted before the network call |
| Cursor | `data_last_sync`, written after the merge | `SyncState.cursor`, **saved in the same transaction as the merge** | `sync_state`, server cursor treated as opaque |
| End of session | `localStorage` is erased, **unsent changes and conflicts included** (a warning is shown when the page is closed with changes waiting) | Token, cursor and ETag go. **Data and queue stay** unless the person asks to erase them | Not decided |

### When a sync runs

| | Web app | iOS | Android (target) |
|---|---|---|---|
| Triggers | page load, return to the page, `online`, after each write (queue flush), retries; the note of a cycle is written when its field is left, or when the page is hidden or closed while it is edited | launch, foreground, 2 s after an edit (debounced), pull to refresh, network back, retries, `BGAppRefreshTask`, leaving the app after an edit | Not decided |
| Periodic polling | **Yes**: every 15 s with focus, 60 s visible without focus, ±20 % jitter; paused when hidden, offline or in back-off | No (the triggers above, plus background refresh) | Not decided |
| Throttle on return | no new sync within 20 s of a good one, if nothing is waiting | the same: 20 s | |
| Retry back-off | 5 s, 15 s, 60 s, 5 min | 5 s, 15 s, 60 s, 5 min (a longer `Retry-After` wins, capped at 1 h) | |
| Writes in flight | 3 days at a time | 3 days at a time | |

### Order of the loop

| Step | Web app | iOS |
|---|---|---|
| Generation check | `GET /server_info`, once per page load: out of the web app's range, nothing is sent | `GET /server_info`, once: out of range, nothing is sent (`unsupportedServer`) |
| 1 | send new labels, then cycles (one at a time, in the order made), then days (a day whose cycle's release has not gone waits for it) | **`GET /account` first**: a different `userId` stops the run before anything is sent |
| 2 | re-read days the server refused (`reload_stale`) | label operations (create, rename, retype, delete), then cycles (one at a time, in the order made), then days (a day whose cycle's release has not gone waits for it) |
| 3 | `GET /account` (ETag) | `POST /account` with only the fields changed on the phone |
| 4 | `GET /timeline_sync` and merge | `GET /timeline_sync`, merge and cursor in one transaction |

iOS reads the account first on purpose: a phone that was signed in to another account must not send its days to this one. It also
sends label operations before days, because a rename sent after the days that carry the new name would be refused as
`duplicate_name`, and cycles before days, as the web app does (a release must go before the day that unticks its first day). Both differences are allowed by the contract, which describes the steps but does not require that exact order.

### Writing days and labels

| | Web app | iOS | Android (target) |
|---|---|---|---|
| Write a day | `POST /day/{date}` with `If-Match` = base revision; the days left to fill in of a finished cycle can be marked `dayNotObserved` at once (one write per day, each day kept as it is) | the same | the same; "conditional creation" of a date written offline |
| Write a cycle | queued: `POST /cycle` (no `If-Match`; the answer's id replaces the local one), `POST` / `DELETE /cycle/{id}` with `If-Match` = base revision; a make, move or delete marks its first day(s) in the queued days (`cycles_to_days`). A **release** (`POST /cycle/{id}` `{comment: ""}`) empties the comment of a cycle the person deletes through its first day (unticked, or cleared), so that the write of the day, sent after it, deletes the cycle: a change of a comment moves no day revision, the day's base holds | the same (`SyncEngine.send(cycles:)`), with one difference: a cycle started on a day that has no change waiting is a `create` and the day is only marked as given; a day being edited carries the flag in its own write. Ticking or unticking a first day in the day form makes or removes the cycle through the day's write (a release first when the cycle has a comment) | not yet |
| `409 cycle_has_content` (a day write that would delete a cycle with a comment) | the day form asks before a write that deletes a cycle and sends a release first when the copy knows the comment; a comment written elsewhere meanwhile still gets the 409: the change is dropped, the cycle comes back from `details.cycle`, the person is told and can open the cycle's options | the same: the day's change is dropped, the server's day (`GET /day/{date}`) and `details.cycle` are taken, the person is told (`SyncChange.cycleKeptDays`, listed under "Cycles" in "Days to check"); the day form asks before a write that deletes a cycle with a note | |
| `409 cycle_exists` / `cycle_finished` / `stale_write` / `404` on a cycle | the change is dropped, the cycles are read again (`GET /cycle`), the person is told why (`cycle_exists`: that cycle can be opened) | the change is dropped and the person is told (`SyncChange.refusedCycles`); the next pull's `cycles` brings the server's back (no extra `GET /cycle`). A `412` on a cycle is a conflict (below) | |
| Clear a day | `DELETE /day/{date}?lastWriteClientUtc=` with `If-Match` | `POST` of an **empty day** with `If-Match` (the server stores it as cleared; the row stays either way) | `DELETE` planned |
| Base revision of a change | the pending change's base, else the revision when the day form opened, else the copy's | `Day.baseRevision` (`"0"` for a day made on the phone) | "local revision compared with the acknowledgement" |
| Change queued by an app version that predates revisions | sent without `If-Match` (the clock rule applies) | the same, and a later server write wins ("superseded", the person is told) | n/a |
| `409 stale_write` | the change is dropped and the day downloaded again | the server's day replaces it (unless edited again meanwhile); the person is told | |
| Other `4xx` (e.g. `validation_failed`) | the change is dropped, the person is told why, the day is downloaded again | the day is **kept** and marked (`syncRefusal`), not sent again until edited | "retained" (quarantine in three categories) |
| New label | queued (`data_pending_descriptions`), shown at once | queued `PendingLabelOperation` | outbox |
| Rename, retype, delete a label | **online only**, direct call from the settings | queued, sent before the days | outbox |
| Label matching | by name | by server id, then by name (`SyncMerge.mergeLabels`) | by `serverId`, lower-cased name at bootstrap |
| Untyped label (`freeOther`, deprecated) | sent back as read | sent back as read; an untyped label the server does not know is moved into the comment of its days before sending | |

### Merging a pull

| | Web app | iOS | Android (target) |
|---|---|---|---|
| A returned day | replaces the copy's, unless the day waits in the queue, is in conflict, or was written during this sync | `SyncMerge.decide`: replace, unless there is an unsent change with a base (kept), or the two are the same day (settled) | three-way merge validated on the whole day |
| An empty returned day | the day is removed from the copy; its revision is kept apart (`data_revisions`) | the row stays, blank, with its revision | "a cleared day leaves the cycle" (AM-08) |
| Cycles | takes `cycles` whole (`merge_cycles`), but keeps its own unsent, just-sent or to-check changes and the cycles its unsent days make; `allCyclesFirstDay` is their `startDate`; recomputes places from the stored cycles (`recompute_cycles`, twin of the server) | takes `cycles` whole (`SyncMerge.mergeCycles`: by id, then a cycle made here by its first day), keeps its own unsent or to-check changes and the cycles its unsent days make; then sets the days' `cycleFirstDay` as given from the cycles, except on unsent days (`reconcileFirstDays`). Spans and places are still computed from the days' flags (`Cycles`). A missing `cycles` is logged and changes nothing | rebuilt from Room (SYNC-6) |
| Account | `GET /account` with `If-None-Match`; settings are written online with a local undo on refusal | `GET /account` with `If-None-Match`; per-field pending marks, sent as a partial `POST` | |
| iOS preferences | — | `customSettings` keys `ios.*`, compared against a baseline (no queue) | |
| An answer missing what the contract says it sends (a faulty server) | | logged as an error (`ContractCheck`): a missing account setting keeps the phone's value; a day without `revision` keeps the revision the phone holds (its next write still goes with `If-Match`). Nothing is hidden or turned off | |

### Conflicts

| | Web app | iOS | Android (target) |
|---|---|---|---|
| Where they are kept | `data_conflicts`, `data_cycle_conflicts` in `localStorage` (lost at session end) | on the day in the store (`conflictRevision`, `conflictCopy`), and on the cycle (`StoredCycle.conflictRevision`, `conflictCopy`), persistent | table `day_conflict` |
| `412` without `details.current` | reads `GET /day/{date}` | reads `GET /day/{date}` (a cycle: `GET /cycle/{id}`; a `404` drops the change) | |
| Automatic settlement | `same_day()` (`model/day.js`) | `SyncMerge.isSameDay`; cycles: `CycleDTO.hasSameContent` | merge of disjoint fields (see the findings) |
| Screen | `screens/conflicts/`: day by day or in bulk, keep mine / keep the server's; the cycles to check first, one card each (`same_cycle` settles two equal ones) | `ConflictReviewView`, from the sync header ("N days to check"); the cycles first, one card each (`CycleConflictComparison`; "N cycles to check" in the header once no day is left to check) | not designed |
| Newer server version while waiting | updates the server side of the conflict | the same (`TimelinePlan.conflictUpdates`) | |

### iOS only: another account on the same phone

A phone remembers the last account it synced with (`SyncState.accountUserId`). If a different account signs in, or a phone with
local data signs in for the first time, nothing is sent or merged until the person chooses: **merge** the local days into the
account (every change is sent with `If-Match: "0"`, so a day the account already has becomes a day to check, never an overwrite),
**replace** the local data with the account's, or **cancel**. The web app does not need this: it starts empty at every sign-in.

## Audit findings

The server, the web app and the iOS app follow the contract as written: same loop, same guards, same "never pick a side" rule,
the same automatic settlement. The points below are what is worth knowing or fixing, most important first.

1. **The database session's time zone is assumed to be UTC, but nothing sets it.** `syncTimestamp` and `lastWriteDb` are MariaDB
   `NOW()` / `TIMESTAMP` values read in the session's time zone (`SYSTEM` by default), to which the server appends a `Z`, while
   `last_write_client_UTC` is written as a UTC string. On a MariaDB server whose system zone is not UTC, the cursor still
   round-trips correctly (the client hands it back unchanged), but `lastWriteDb` is wrong by the offset and the `stale_write`
   comparison (`min(last_write_client_UTC, last_write_db)`) mixes two time zones. The dev database answers in UTC, so nothing shows
   locally. Suggested fix: `SET time_zone = '+00:00'` when the connection opens (`db_ops`), and state it in `docs/deployment.md`.
2. **A write transaction longer than 120 seconds can be missed by a sync.** `CURRENT_TIMESTAMP` is the time of the statement, but
   the row only becomes visible at commit. A sync that runs during a very long transaction (an NFP import of many years on a slow
   server) sets its cursor past rows that are stamped but not yet visible. Normal day writes are far below this limit. Possible
   fixes: stamp the import's rows in one last statement before commit, or have clients that just imported resync from scratch.
3. **Renaming or deleting a label creates conflicts on offline devices.** It moves the revision of every day that carries the
   label. A device with unsent changes to such days gets a `412` for each one, and because the label differs, the automatic
   settlement does not apply: the person has to check days they did not knowingly change. This follows the contract and is safe,
   but a client could settle these cases itself when the only difference is the renamed label.
4. **The web app loses unsent changes and conflicts when a session ends** (expiry, `401`, sign-out), because `clear_storage()`
   erases all of `localStorage`. The page warns before it is closed with changes waiting, but an expired session gives no such
   warning. iOS keeps them.
5. **The cycle a day belongs to ignores pauses in the API, but not in the charts.** `cycleStartDate` / `cycleDay` come only from
   cycle starts (`data_day()`), while the PDF charts end a cycle at a pause (`doc_days_without_paused()`), and the contract says a
   pause "ends the cycle". Clients that compute cycles themselves (iOS, Android) must pick one reading. The Android study raised
   this as BE-02.
6. **The Android study predates revisions.** It was written against `4cde8ac`, before `If-Match` / `412` (`0cc9f32`). Its proposed
   BE-09 ("conditional write") now exists, and its "three-way merge of disjoint fields" settles conflicts automatically in more
   cases than the contract allows ("never pick a side", the only exception being two identical days). Both should be reconciled
   with section 8 of the contract before implementation starts.
7. **Small things.** The web app's `CLAUDE.md` names `src/js/store.js` in its store test command; the file is now
   `src/js/model/store.js`. `data_delete_description()` does not take the account lock that other label writes take. It does not
   insert, so the one-writer rule does not strictly require it, but adding it would be consistent.

## Changing the sync

The sync is shared by three clients that are released independently. A change to it is a change to the contract:

1. **Contract first**, and only additive (a new field, an optional parameter, a new error `code`). A breaking change is
   `api/v4/`. Update `moncycle_app_open_api.yaml` section 8 and the endpoints' descriptions in the same change.
2. **Server tests**: `tests/api/test_sync.py`, `test_days.py`, `test_descriptions.py`. Run `tests/run.sh` and
   `tests/static_checks.sh`.
3. **Every client**: the web app (`src/js/model/store.js`, `test/store.test.mjs`), iOS (`Sync/`, `Data/ItemActor+Sync.swift`,
   `Tests/MoncycleTests/Sync*`, `ConflictTests`), and the Android study documents.
4. **This page.** Each client's `CLAUDE.md` points here, so this is the first page a developer reads when the way of syncing changes.

Invariants that any change must keep:

- the cursor is the server's clock, handed back unchanged; the client's clock never selects what is sent;
- every write of a day moves its `revision` and its `last_write_db`, and so does any change that alters what a day shows without
  touching its row;
- deletions travel as data (empty rows, full lists);
- a client never overwrites a version it has not seen, and never picks a side for the person, except for two identical days;
- the cursor is saved after the data it describes, never before.

## Where it lives in the code

| Part | Server (`www_data/`) | Web app (`MCA-web-APP/src/`) | iOS (`ios-app-moncycle/moncycle/`) |
|---|---|---|---|
| Pull | `api/v3/timeline_sync.php`, `data_sync()`, `data_sync_days()`, `data_cycle_tails()` (`lib/data.php`) | `pull()`, `merge()` (`js/model/store.js`) | `SyncEngine.steps()`, `SyncMerge.mergeTimeline()`, `ItemActor+Sync.applyTimeline()` |
| Write a day | `api/v3/day.php`, `data_save_day()`, `data_clear_day()`, `data_day_for_write()` | `queue_day()`, `flush_queue()`, `send()`, `sent()` | `SyncEngine.send(_:)`, `APIClient.writeDay()` |
| Revisions and `If-Match` | `input_if_match()` (`lib/input.php`), `http_etag()` (`lib/http.php`) | `base_of()`, `revision_answered()` | `Day.baseRevision`, `DayRevision` |
| Conflicts | `412` with `details.current` | `mismatch()`, `keep_mine()`, `keep_server()`, `screens/conflicts/` | `recordConflict`, `SyncController.resolveConflicts`, `ConflictReviewView` |
| Cycles | `api/v3/cycle.php` | `queue_cycle_*()`, `send_cycle()`, `cycle_sent()`, `cycle_mismatch()`, `release_cycle()`, `merge_cycles()` (`js/model/store.js`), `screens/timeline/cycle_actions.js` | `SyncEngine.send(cycles:)`, `SyncMerge.mergeCycles()`, `reconcileFirstDays()`, `ItemActor+Cycles` (the person's changes, the rows kept in step with the first days), `ItemActor+Sync` (`completeCycleOperation`, `recordCycleConflict`, `takeServerCycle`) |
| Labels | `api/v3/description.php`, `data_save_description()`, `data_delete_description()` | `queue_description()`, `screens/settings/panels/descriptions.js` | `SyncMerge.mergeLabels()`, `LabelStore` |
| Stamping | `db_querie_update_day_timeline()`, `db_querie_update_day_timeline_touch_day_description()` | | |
| Constants | `SYNC_OVERLAP_SECONDS`, `SYNC_FROM_START` (`constants.php`) | `poll_interval*`, `retry_delays`, `flush_concurrency` | `SyncEngine.Timing` |
| Tests | `tests/api/test_sync.py`, `test_days.py`, `test_descriptions.py` | `test/store.test.mjs` | `SyncEngineTests`, `SyncMergeTests`, `ConflictTests` |
