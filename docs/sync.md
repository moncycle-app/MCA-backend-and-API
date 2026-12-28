# Sync

How a day written on one device reaches the others, and why a day is never lost or silently overwritten on the way. For anyone
who works on the server or on a client (the web app, the iOS app, the Android app), or who wants to know what happens between a tap
on a phone and the same day appearing in a browser.

The rules come from the contract, [`laetitia_open_api.yaml`](../www_data/api/laetitia_open_api.yaml) (section 8, "Keeping a
local copy in sync"), which is authoritative. This page explains it, says how each client applies it, and lists what an audit of
the four code bases found (December 2026). The Android columns describe `moncycle-android-app` at commit `88ca5d1` (23 December
2026).

- [In one minute](#in-one-minute)
- [What is synced](#what-is-synced)
- [The server side](#the-server-side)
- [The loop a client runs](#the-loop-a-client-runs)
- [Two devices, one day](#two-devices-one-day)
- [The clients](#the-clients)
- [Audit findings](#audit-findings)
- [Changing the sync](#changing-the-sync)
- [Where it lives in the code](#where-it-lives-in-the-code)

## In one minute

- **The server is the meeting point, not the master of the device.** Each client keeps its own copy (localStorage on the web,
  SwiftData on iOS, Room on Android) and works on it offline. A sync sends local changes and pulls what other devices wrote.
- **One endpoint pulls everything:** `GET /api/v3/timeline_sync?since=<cursor>`. The cursor is a moment **of the server's clock**,
  which the client hands back unchanged. A device's own clock never decides what it receives.
- **A day is written whole:** `POST /api/v3/day/{date}`, or cleared with `DELETE /api/v3/day/{date}`. The date is the day's
  identity: no client ids to reconcile.
- **Every day and every cycle has a `revision`**, which the server moves by one at each write. A client says which revision its
  change was based on (`If-Match`). If someone else wrote in the meantime, the server refuses (`412`) and sends its version, and
  **the person chooses which one to keep**.
- **Deletions travel as data.** A cleared day stays as an empty row and comes back in the next sync; a deleted label or cycle is
  simply missing from the full lists every sync carries.

## What is synced

| What | How it travels | Notes |
|---|---|---|
| **Days** | Only those changed since the cursor, plus the rest of their cycle (below) | Sent whole, read whole. |
| **Labels** (`descriptions`: the words a person uses for sensations and observations) | **The whole list** at every sync, with `useCount` | Few of them; the full list is how a deletion arrives. |
| **Cycles** (`cycles`: id, first day, type, comment, `finished`, `revision`) | **The whole list** at every sync, newest first | Written with `/api/v3/cycle`, or by `cycleFirstDay` on a day write. |
| **Cycle starts** (`allCyclesFirstDay`) and **pauses** (`allObservationPausedDates`) | **The whole list** at every sync | Each day also carries its own `cycleFirstDay` / `observationPaused`. |
| **Account and settings** | **Not in the sync**: `GET /api/v3/account`, with an `ETag` (`304` when unchanged) | Written with `POST /api/v3/account` (only the fields sent change). |

`cycleStartDate`, `cycleDay`, `lastWriteDb` and `revision` are computed by the server. It accepts them on a write only so that a day
read can be sent back as it is.

## The server side

**The cursor.** Every write of a day goes through one SQL statement, `db_querie_update_day_timeline()`, which sets
`last_write_db = CURRENT_TIMESTAMP` and `revision = revision + 1`. The sync selects on that column alone:

```
days returned  =  last_write_db >= since - 120 seconds      (SYNC_OVERLAP_SECONDS)
```

`data_sync()` reads `NOW()` **first** and answers it as `syncTimestamp`: whatever is written while the answer is built comes in the
next sync. The 120-second overlap catches writes stamped just before the cursor but committed just after it, so **a client gets some
days twice** and its merge must tolerate that (replacing the stored day is enough). The client's clock (`lastWriteClientUtc`) is
stored and returned but never selects anything (`test_the_clock_of_the_client_does_not_decide_what_is_sent`).

**Nothing new.** With `since`, the server first asks whether anything behind the answer was written since `since - 120 seconds`
(`data_sync_changed()`: a day, a label, a cycle, or the account row), and answers **`304`** with no body when nothing was. The
client keeps its copy and its cursor. A deleted label that no day carries leaves no row behind, so every label deletion stamps the
account row; a sign-in or a setting writes that row too, which costs one `200` with nothing new. A call without `since` is always
`200`. **Every client must read `304` as "nothing changed"** before a server answering it is deployed. The web and iOS apps
do; **Android does not yet** ([finding 1](#audit-findings)).

**The rest of the cycle.** Setting or clearing a first day changes `cycleStartDate` / `cycleDay` of every following day without
writing their rows. So `data_sync_days()` returns, for each written date, **every day up to the next cycle start**
(`data_cycle_tails()` folds them into a few ranges). A client never has to compute a cycle to show what the server says. The first
sync (no `since`) returns the whole timeline, unpaged: fifteen years of daily observations are a few megabytes.

**Deletions without tombstones.**

- A **cleared day** (`DELETE`, or a `POST` of an empty day) keeps its row, empty, with a new stamp and revision. It comes back as an
  empty day, read as "forget this day", and the next write of that date can still name its revision.
- A **deleted, renamed or retyped label** first stamps every day that carries it
  (`db_querie_update_day_timeline_touch_day_description()`), so those days come back with the change.
- A **cycle made, moved or deleted** stamps its first day(s) (`db_querie_update_day_timeline_touch()`), which brings back the days
  after them. A change of a cycle's comment or type moves no day.
- An **NFP import** overwrites without condition but moves the revisions, so every client picks the days up and an unsent change
  made on top of the old version will get a `412`.

**One writer per account, two guards.** A day write (`data_save_day()`, `data_clear_day()`) is one transaction that starts by
locking the account row, so two requests for one account queue instead of racing. Under that lock, `data_day_for_write()` applies
**one** guard (a cycle write does the same in `cycle_for_write()`):

| The request carries | The server compares | Refused with | Meaning |
|---|---|---|---|
| `If-Match: "7"` (`"0"`: "no row yet"; `*`: "only if a row exists") | the stored revision with 7 | **`412 revision_mismatch`**, `details.current` = the day as it is now | Someone wrote after you read. Nothing was written. |
| no `If-Match` | the stored write moment with `lastWriteClientUtc` | **`409 stale_write`** | A later write exists: yours is an old change being replayed. |

The **same** moment passes, so a retry after a lost answer is harmless; the stored moment counts as at most `last_write_db`, so a
device whose clock runs ahead cannot lock the others out; and a matching `If-Match` skips the clocks altogether. A successful write
answers the day **in its stored form** (cleaned texts, lower-case labels, new `revision`) with an `ETag`: the client keeps both and
can write again without reading first.

## The loop a client runs

The contract gives this loop. Each step makes the next one safe:

```
1. SEND    unsent labels, cycles, then days, each with If-Match = the revision the change was based on
             200/201/204  -> keep the answer (stored form + new revision)
             412          -> keep your change, put it aside for the person, carry on
             409          -> stale_write (only without If-Match): drop yours
                             cycle_has_content (the write would delete a cycle with a comment): ask the person
2. ACCOUNT GET /account with If-None-Match        (304 when nothing changed)
3. PULL    GET /timeline_sync?since=<lastSync>    (first time: no parameter)
             304  -> nothing changed: keep lastSync, stop here
4. MERGE   returned days replace yours (an empty day = forget it); labels, cycles, starts and pauses replace yours;
           EXCEPT what you changed after step 1 or put aside in step 1: keep yours and its base revision
5. SAVE    syncTimestamp as lastSync, only once step 4 is stored
```

Sending first gets a device's changes onto the server before it receives everything else, its own days included. Saving the cursor
last means a crash repeats the pull instead of skipping it: **a cursor is never ahead of the data it describes.** The contract
describes the steps; it does not forbid another order, and the clients do differ (see below).

## Two devices, one day

The scenario revisions exist for:

> Device B reads 12 March at 9:00 (revision 4). At 10:00 device A changes 12 March: revision 5. At 11:00 B, which was offline,
> sends its own change of 12 March, based on what it saw at 9:00.

Without revisions, B's later write would win and A's change would vanish unnoticed. With them:

1. B sends `If-Match: "4"`. The server holds 5: **`412`**, nothing written, `details.current` holds A's version.
2. B sets its change aside in a **list of days to check**, keeps both versions, and goes on with its other days.
3. The person sees both and chooses: **keep mine** (B sends again with `If-Match: "5"`; another `412` means a third device wrote,
   and the new version is shown) or **keep the server's** (B drops its change).

**One automatic settlement:** if both versions are the same day once the computed fields and `lastWriteClientUtc` are set aside
(labels compared as sets, texts in their stored form), there is nothing to choose and the client takes the server's day. This is
common: the same observation typed on a phone and in a browser. While a day waits, a sync that brings a newer server version updates
that side of the comparison, so the person always chooses against the latest version.

**Android settles one more case** (since 15 December 2026, replacing a field-by-field merge). When the two versions differ, it
compares the instants at which they were *edited* and keeps the later one **whole**, never a field of each:

- the server's version is dated by its `lastWriteClientUtc`, the instant its writer declared (to the second), taken as an interval
  of ±2 s because the API does not say how sure the writer was;
- its own edit is dated by the phone's monotonic clock at the tap, placed on the server's clock with the `Date` header of a
  server answer received since the phone started. The phone's wall clock and time zone play no part, and neither does the moment
  of sending: an edit made offline is compared with the other edit, not with the reconnection;
- the later version wins only if the two intervals do not overlap. Its own is then written again with the `If-Match` of the
  revision it has just seen (at most 3 times per change in one sync), or the server's is adopted whole and the replaced local
  version is counted;
- otherwise (overlap, equal instants, an instant missing, unreadable or in the future, an edit made before the phone had read the
  server's clock) **no order is shown: the usual conflict**, nothing is overwritten. A cleared day is a version like any other;
- account settings have no instant in the API and keep their own rule.

`If-Match` and `412` stay: nothing is ever written unconditionally. The order is only as good as the instants the server keeps
(see [finding 4](#audit-findings)).

## The clients

All three speak the same contract. The table below says what kind of client each is; the following ones compare them step by step.
Where they differ, the difference is deliberate unless the [findings](#audit-findings) say otherwise.

| | Web app | iOS | Android |
|---|---|---|---|
| Repository | `MCA-web-APP` | `ios-app-moncycle` | `moncycle-android-app` |
| Model | online app with an offline queue | local-first, sync opt-in | local-first, one database per account |
| Sync state | in use | in use | **debug build:** full, automatic sync with `dev.moncycle.app`, **which stops sending once the server answers `304` to the pull** ([finding 1](#audit-findings)). **Release build:** pull only (`readOnly` token), and production served no v3 on 23 December, so it cannot sign in |
| Languages of the sync code | JS (`js/model/store.js`) | Swift (`Sync/`) | Kotlin (`sync/`, `net/`), Java for Room and the rules (`repository/SyncLocalStore`, `tools/`) |

### Local copy and offline work

| | Web app | iOS | Android |
|---|---|---|---|
| Local store | `localStorage`, in the API's own JSON (`data_day_YYYY-MM-DD`, `data_account`...); memory only on a public device | SwiftData, file protection `Complete` (no sync while the phone is locked; a run stops if the phone locks during a request) | Room: **one database per account** (a "data space"; `cycle_database` is the local, no-account space), with `day_sync_meta`, `sync_state`, `sync_outbox`, `day_conflict` |
| Works with no account | No | **Yes** | **Yes** (the local space) |
| Where unsent changes wait | `data_pending` (days), `data_pending_descriptions`, `data_pending_cycles` | on the day (`hasUnsentChanges`, `baseRevision`), `PendingLabelOperation`, `StoredCycle.pending` | `sync_outbox`: intentions (day write, clear, **move**; cycle comment, move, delete; a setting), the attempt recorded **before** the call |
| Cursor | `data_last_sync`, after the merge; kept on a `304`. A change refused or undone here sets `data_full_pull`: the server did not change, so the next pull omits `since` until such an answer is merged | `SyncState.cursor`, **in the merge's transaction**; kept on a `304`. A dropped cycle or label operation first sets a flag in `UserDefaults`: the next pull omits `since` until such an answer is merged | `sync_state`, **in the merge's transaction**; a `304` is **read as a failure** ([finding 1](#audit-findings)) |
| End of session | `localStorage` erased, **unsent changes and conflicts included** (a warning only when the page is closed with changes waiting) | token, cursor, ETag go; **data and queue stay** unless the person erases them | the token lives **in memory only** and is bound to its account's database: every app restart ends the session. Sign-out returns to the local space and **removes the account's database when everything in it is on the server**; with changes still unsent, the person chooses (try again, log out and keep them, cancel), and kept changes stay in that account's own database until it signs in again |

### When a sync runs

| | Web app | iOS | Android |
|---|---|---|---|
| Triggers | page load, return to the page, `online`, after each write, retries | launch, foreground, 2 s after an edit, pull to refresh, network back, retries, `BGAppRefreshTask`, leaving the app after an edit | right after sign-in, 2 s after a local change (edits in a row make one run), network back, app back in the foreground, a retry that falls due, and the *Sync now* button. It needs a session: after an app restart nothing is sent until the person signs in again |
| Periodic polling | every 15 s with focus, 60 s visible without, ±20 % jitter; paused when hidden or offline | no | no |
| Throttle on return | none within 20 s of a good sync, if nothing waits | the same | none within 60 s of a run, if nothing waits |
| Retry back-off | 5 s, 15 s, 60 s, 5 min | 5 s, 15 s, 60 s, 5 min (a longer `Retry-After` wins, max 1 h) | per change: 1 min doubling, max 6 h (`429`: at least 15 min); a run starts when it ends, or 5 min after an offline or failed run. No retry when the person has to act (`401`, server blocked, no session) |
| Writes in flight | 3 at a time | 3 at a time | 1 at a time, and one sync at a time whatever starts it |

### Order of the loop

| Step | Web app | iOS | Android |
|---|---|---|---|
| 0 | `GET /server_info` once per page load (outside the supported range: nothing sent) | the same, once (`unsupportedServer`) | `GET /server_info` **at every run** (maintenance, no v3, or a redirect: stop) |
| 1 | send labels, cycles (in the order made), days | `GET /account` **first**: another `userId` stops the run | `GET /account` (ETag): `inscriptionDate` changed = the account was re-created (below) |
| 2 | re-read the days the server refused | send label operations, cycles, days | `POST /account`: settings changed on the phone |
| 3 | `GET /account` (ETag) | `POST /account`: fields changed on the phone | **pull and merge first** |
| 4 | pull and merge | pull and merge | send days and cycles, in the order made; if a day just created a cycle whose comment waits, pull and send once more |

Why the differences:

- **iOS reads the account first**: a phone signed in to another account must not send its days to this one. It sends label
  operations before days, because a rename sent after the days carrying the new name would be refused (`duplicate_name`).
- **Web and iOS send a cycle before the days**: a cycle with a comment must be "released" (comment emptied) before the day write that
  unticks its first day, or that write gets `409 cycle_has_content`.
- **Android pulls before it sends**, so that a changed day is compared with the server's version before it leaves (last write
  wins at the object, see [finding 3](#audit-findings)).

### Writing days, cycles and labels

| | Web app | iOS | Android |
|---|---|---|---|
| Write a day | `POST /day/{date}`, `If-Match` = base revision | the same | the same; a date it never had a base for is **read first** (`GET /day`): empty, it is written with that revision; not empty, it is a conflict. The FertilityCare parts go as lists of codes, and a note the fields cannot carry whole is **held** on the phone (`FC_NOT_REPRESENTABLE`), never cut down to one code |
| Clear a day | `DELETE` with `If-Match` | `POST` of an **empty day** with `If-Match` | `DELETE` with `If-Match` |
| Move a day to another date | no | no | write the new date, then clear the old one (`DAY_MOVE`) |
| Base revision | the pending change's, else the revision when the form opened | `Day.baseRevision` (`"0"` for a day made on the phone) | `day_sync_meta`: the last version the server confirmed |
| Make a cycle | `POST /cycle` (the answer's id replaces the local one) | `POST /cycle`, or the day write when the day is being edited | **never `POST /cycle`**: the write of the first day (`cycleFirstDay`) makes it; a comment waits until the next pull gives the cycle its id |
| Change, move, delete a cycle | `POST` / `DELETE /cycle/{id}` with `If-Match`; a **release** first when a cycle with a comment is deleted through its first day | the same | `POST` / `DELETE /cycle/{id}` with `If-Match`, then re-reads the first day(s) it touched |
| `409 cycle_has_content` | the form asks before such a write; otherwise the change is dropped, the cycle restored, the person told | the same; listed under "Cycles" in "Days to check" | a conflict for the person: keep the server's cycle, or delete it |
| `409 cycle_exists` / `cycle_finished` | change dropped, cycles read again (and a full pull next, in case that read fails), person told | change dropped, person told | change **held** for the person |
| `409 stale_write` | change dropped, day downloaded again | the server's day replaces it, person told | never sent without `If-Match` against a v3 server |
| Other `4xx` (`validation_failed`...) | change dropped, person told, day downloaded again | day **kept** and marked (`syncRefusal`), not sent until edited | change kept, marked as a permanent error, not retried (a firewall's `422` too). A redirect (`3xx`) is **not** permanent: never followed, the change is kept and retried |
| Answer lost (timeout, app killed) | stays queued, sent again | stays queued, sent again | the next run **reads** the day: revision unchanged = replay; moved = its own write (acknowledged) or someone else's (merge or conflict) |
| New label | queued, `POST /description` | queued, sent before the days | **no call**: the label's name goes inside the day write, and the server creates it |
| Rename, retype, delete a label | online only, from the settings | queued, sent before the days | not offered |
| Label matching on pull | by name | by server id, then by name | by server id, then by name |

### Merging a pull

| | Web app | iOS | Android |
|---|---|---|---|
| A returned day | replaces the copy's, unless the day is queued, in conflict, or written during this sync | replaces it, unless it has an unsent change (kept) or the two are the same day (settled) | not changed here: taken. Changed here: **last write wins at the object**: the version edited later wins **whole**, no field-by-field merge; when no order can be shown it is a conflict (see [Two devices, one day](#two-devices-one-day)) |
| An empty returned day | removed from the copy; its revision kept apart | the row stays, blank, with its revision | the row stays, blank, with its revision |
| Cycles | `cycles` taken whole, except its own unsent or to-check changes | the same (`SyncMerge.mergeCycles`) | the same, **only if the whole list is readable** (a partial list would unbind the cycles it misses) |
| A batch it cannot read | — | logged (`ContractCheck`); the phone's value is kept | the whole batch is refused and **quarantined**; nothing is applied, the cursor does not move |
| Account settings | `GET /account` with ETag; written online, undone locally on refusal | per-field pending marks, partial `POST`. **Never merged on sign-in**: the account's settings are taken, nothing the phone held is sent | per setting: one side changed, it wins; both changed, the person is asked. The account's **method** sets this phone's display only at the first read, and is never sent from the settings |

### Conflicts

| | Web app | iOS | Android |
|---|---|---|---|
| Kept in | `localStorage` (**lost at session end**) | the store, on the day and the cycle (persistent) | `day_conflict` (persistent) |
| What the screens show meanwhile | the person's version | the person's version | **the server's version**; the person's is kept aside |
| `412` without `details.current` | `GET /day/{date}` | `GET /day` or `GET /cycle` (`404`: the change is dropped) | `GET /day/{date}` |
| Automatic settlement | the same day (`same_day()`) | the same day (`SyncMerge.isSameDay`, `CycleDTO.hasSameContent`) | the same day, **and** last write wins when an order can be shown (above) |
| Where the person chooses | `screens/conflicts/`: day by day or in bulk; cycles first | `ConflictReviewView`, from the sync sheet of the account's button (marked "!"); cycles first | the Synchronisation screen: *Keep server* / *Re-apply mine* |

### Another account on the same device

| | Web app | iOS | Android |
|---|---|---|---|
| A different account signs in | nothing to do: the copy starts empty at every sign-in | nothing is sent until the person chooses: **merge** (the chart only, never the settings; every local day sent with `If-Match: "0"`, so a day the account has becomes a day to check), **replace**, or **cancel** | nothing to choose: each account has its own database, and the local space stays apart. A session token belongs to one database: signing in to another account first signs the active one out, and a sync of one account never sends with another's token |
| Erasing the data | at every sign-out | on request; it also forgets the account, so the next one is a first one | at sign-out, **only if nothing in the account is unsent** (the copies of changes set aside stay); otherwise the database stays until that account signs in again |
| Demo accounts (reset every hour) | — | when the remembered account is a demo one, the next account replaces its data without a question | a changed `inscriptionDate` means the account was re-created, demo or not: unsent changes are quarantined, the space is emptied and read again, and the Synchronisation screen says how many were set aside |
| First sync of an account | — | the buttons that start a cycle wait until it ends (a cycle made meanwhile could collide) | a full pull; local days and server days on the same date with different content become conflicts, never a silent winner |

## Audit findings

The server, the web app and the iOS app follow the contract as written. Android keeps its guards (`If-Match` always, a `412` is
never bypassed, nothing is lost) but does not read the `304` of the pull, and decides more on its own. Most important first:

1. **Android stops sending once the pull answers `304`.** `timelineSync()` accepts only a `2xx`, so a `304` comes out as a
   failure that `ApiErrorMapper` classes as `SUCCESS`, a case `SyncEngine.pull()` has no branch for: the run ends `FAILED`
   (`pull 304`). Android pulls **before** it sends, so no day or cycle leaves the phone. The cursor does not move either, so each
   retry gets the same `304` until something is written for the account: by another device, by a new sign-in, or by a setting
   changed on this phone (sent before the pull). It starts as soon as the cursor is more than 120 seconds newer than the
   account's last write, the ordinary idle state, and *Sync now* with nothing new fails too. Nothing is lost (the changes wait in
   the outbox), but the other devices do not get them. **A server that answers this `304` must not be deployed before an Android
   build reads it:** in `pull()`, a `304` is a successful pull that changes nothing, keeps the cursor and goes on to send.
   `dev` ran `a8bbfb8`, which has no such `304`, on 23 December. Android's mock server never answers it either, so no Android
   test shows this. Found by reading the code, not by running it.
2. **The database session's time zone was assumed to be UTC, but nothing set it. Fixed in v16.** `syncTimestamp` and `lastWriteDb`
   were MariaDB values read in the session's zone (`SYSTEM` by default) to which the server appends `Z`, while `last_write_client_UTC`
   is written as UTC. On a server whose system zone was not UTC the cursor still round-tripped, but `lastWriteDb` was off by the
   offset and the `stale_write` comparison mixed two zones. Every connection now does `SET time_zone = '+00:00'` when it opens
   (`db_ops_connect()`) and `syncTimestamp` is `UTC_TIMESTAMP()`; the migration to v16 says what the zone of the server was
   ([upgrading](upgrading.md#from-v15-to-v16)). Android's audit of the answers of `dev` read the same thing (`lastWriteDb` was
   local Paris time with a `Z` appended), so it never uses it as an instant. The fix also changed how `dev` renders the stored
   timestamps, `inscriptionDate` included, and Android compares that one exactly (the contract gives no other sign that an
   account was re-created): by Android's assessment, each account space synced on `dev` before 18 December is taken once for a
   re-created account, its unsent changes set aside and its data read again.
3. **Android settles conflicts the contract leaves to the person.** Until 15 December 2026 it combined two versions of a day that
   changed different fields; since then it keeps the one edited later, whole (see [Two devices, one day](#two-devices-one-day)).
   The contract allows one automatic settlement, two identical days, and the invariants below say a client never picks a side for
   the person otherwise: here it does, by comparing instants that the writers declare. The guards are kept (`If-Match` always, a
   `412` is never bypassed, no order shown means a conflict, nothing is written unconditionally), but a person who changed the
   temperature on one device and the labels on another never sees both changes meet: the later one wins and the other is only
   counted. While a conflict waits, Android also shows the server's version where the contract says to keep the local change.
   Either the contract gains a rule for "the later edit wins" together with the time contract it needs (finding 4), or Android
   drops it.
4. **A "later edit wins" rule needs more from the server than it keeps.** It is only as reliable as the instants it reads, and
   this server stores `lastWriteClientUtc` as a `timestamp` (**whole seconds**), exactly as declared (**no limit on a value in the
   future**: the server's own `stale_write` check counts it as at most `last_write_db`, but a client that compares the stored value
   lets a writer whose clock runs ahead win), with **no margin of error**, and has **no
   receipt time in UTC** (finding 2) and **no idempotency key**: a write repeated after a lost answer is told from a new one only
   by reading the day again. Android therefore widens every remote instant by ±2 s and refuses to conclude when in doubt.
   According to Android's notes, a backend branch (`lww-time-contract`) adds all of this without leaving `/api/v3/`: a `writeClock`
   on days and cycles (declared instant to the millisecond, its precision and declared margin, the server's receipt and
   persistence times in UTC), a refusal of a declared instant in the future (`in_the_future`), an `Idempotency-Key` header, dated
   tombstones for cleared days, all announced in `server_info.limits`. Since 17 December 2026 Android reads and uses them only
   when the server announces them; a server without them gets the requests it always got. **None of it is in this checkout**: the
   contract file, `lib/` and the tests have no `writeClock`, `Idempotency-Key` or `in_the_future`, so everything above still
   describes this server. If that branch ships, ship the Android app (commit `a9d8c8e` or later) before or with it: an older
   build holds every day carrying the new fields.
5. **Android syncs on its own, but not after a restart.** Since 15 December 2026 it runs after a local change, when the network
   returns, when the app comes to the foreground and when a retry falls due; *Sync now* stays as a manual refresh. Its token lives
   in memory (Keystore storage, "BLOC-2", is open), so after every restart the person must sign in again before anything is
   sent, and a background job (WorkManager) would not help: it would have no token. Unsent changes and conflicts wait on the
   phone meanwhile, safe but invisible to the other devices.
6. **A write transaction longer than 120 seconds can be missed by a sync.** A row is stamped at the statement but visible only at
   commit: a sync during a very long transaction (a big NFP import on a slow server) sets its cursor past rows not yet visible.
   Fixes: stamp the import's rows in one last statement before commit, or have the importing client resync from scratch.
7. **Renaming or deleting a label creates conflicts on offline devices.** It moves the revision of every day carrying the label, so
   a device with unsent changes to those days gets a `412` each, and the settlement does not apply (the labels differ). Safe, but
   the person checks days they did not knowingly change. A client could settle the case when the only difference is that label.
8. **The web app loses unsent changes and conflicts when a session ends** (expiry, `401`, sign-out): `clear_storage()` erases all
   of `localStorage`. The page warns before it is closed with changes waiting; an expired session gives no warning.
9. **A pause ends a cycle in the charts but not in `cycleStartDate` / `cycleDay`.** The PDF charts end a cycle at a pause
   (`doc_days_without_paused()`), `cycles` marks it `finished`, but a day's place in its cycle comes from cycle starts only
   (`data_day()`). Clients that compute cycles themselves must pick one reading.
10. **Small things.** The web app's `CLAUDE.md` names `src/js/store.js` in its store test command; the file is
    `src/js/model/store.js`. Android's architecture document
    (`docs/ARCHITECTURE_CIBLE_SYNCHRONISATION_V3.md`) predates revisions, last write wins and the write clock; since 16 December
    2026 it carries a warning at its head that points to `DECISIONS_ARCHITECTURE_SYNC_V3.md` §§ 24-25, and its code is the reference.

## Changing the sync

The sync is shared by three clients released independently, so a change to it is a change to the contract:

1. **Contract first**, additive only (a field, an optional parameter, an error `code`); a breaking change is `api/v4/`. Update
   section 8 and the endpoints of `laetitia_open_api.yaml` in the same change. "Additive" is safe for the web and iOS apps,
   which ignore a field they do not know; **Android holds a day that carries an unknown field with a value** (not sent, nothing
   lost, `UNKNOWN_REMOTE_FIELD`) until its build knows the field, so a new field on a day goes out with the Android change.
2. **Server tests**: `tests/api/test_sync.py`, `test_days.py`, `test_descriptions.py`, `test_cycles.py`; then `tests/run.sh` and
   `tests/static_checks.sh`.
3. **Every client**: web (`src/js/model/store.js`, `test/store.test.mjs`), iOS (`Sync/`, `Data/ItemActor+Sync.swift`, the `Sync*`
   and `ConflictTests`), Android (`sync/SyncEngine.kt`, `repository/SyncLocalStore.java`, `tools/LastWriteWins.java` when an
   instant changes, `net/MoncycleApi.kt` and `net/ApiErrorMapper.kt` when a status or an error code changes,
   `net/mock/MockMoncycleServer.kt`, which imitates the server and must follow it).
4. **This page**: each client's `CLAUDE.md` or `AGENTS.md` points here.

Invariants any change must keep:

- the cursor is the server's clock, handed back unchanged; a client's clock never selects what is sent;
- every write of a day moves its `revision` and its `last_write_db`, and so does any change that alters what a day shows;
- deletions travel as data (empty rows, full lists);
- a client never overwrites a version it has not seen, and never picks a side for the person, except for two identical days;
- the cursor is saved after the data it describes.

## Where it lives in the code

| Part | Server (`www_data/`) | Web app (`src/`) | iOS (`moncycle/`) | Android (`app/src/main/java/.../mycycle/`) |
|---|---|---|---|---|
| Pull | `api/v3/timeline_sync.php`, `data_sync()`, `data_sync_days()`, `data_cycle_tails()` | `pull()`, `merge()`, `need_full_pull()` (`js/model/store.js`) | `SyncEngine.steps()`, `drop()`, `SyncMerge.mergeTimeline()`, `ItemActor+Sync.applyTimeline()` | `SyncEngine.pull()`, `SyncLocalStore.applyRemoteBatch()` |
| Write a day | `api/v3/day.php`, `data_save_day()`, `data_clear_day()`, `data_day_for_write()` | `queue_day()`, `flush_queue()`, `send()` | `SyncEngine.send(_:)`, `APIClient.writeDay()` | `SyncEngine.pushDay()`, `upsertConditional()`, `SyncLocalStore.preparePush()` |
| Revisions | `input_if_match()`, `http_etag()` | `base_of()`, `revision_answered()` | `Day.baseRevision`, `DayRevision` | `db/sync/DaySyncMetaEntity` |
| Conflicts | `412` with `details.current` | `mismatch()`, `keep_mine()`, `keep_server()`, `screens/conflicts/` | `recordConflict`, `SyncController.resolveConflicts`, `ConflictReviewView` | `tools/LastWriteWins`, `tools/EditClock`, `SyncLocalStore.applyStaleWrite()`, `resolveKeepRemote()`, `ui/sync/` |
| Cycles | `api/v3/cycle.php`, `lib/cycle.php` | `queue_cycle_*()`, `send_cycle()`, `release_cycle()`, `merge_cycles()` | `SyncEngine.send(cycles:)`, `SyncMerge.mergeCycles()`, `ItemActor+Cycles` | `SyncEngine.pushCycle()`, `net/CycleCodec`, `tools/CycleSyncRules` |
| Labels | `api/v3/description.php`, `data_save_description()`, `data_delete_description()` | `queue_description()`, `screens/settings/panels/descriptions.js` | `SyncMerge.mergeLabels()`, `LabelStore` | `SyncLocalStore.reconcileCatalogue()`, `net/DayCodec` |
| Timing | `SYNC_OVERLAP_SECONDS` (`constants.php`) | `poll_interval*`, `retry_delays`, `flush_concurrency` | `SyncEngine.Timing` | `sync/AutoSync.kt` (`AutoSyncPolicy`), `ApiErrorMapper.backoffMillis()` |
| Tests | `tests/api/test_sync.py`, `test_days.py`, `test_descriptions.py` | `test/store.test.mjs` | `SyncEngineTests`, `SyncMergeTests`, `ConflictTests` | `app/src/test/` (JVM, `MockTransport`), instrumented suites on the mock server |
