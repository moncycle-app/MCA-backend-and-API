# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET /timeline_sync: what changed since the last sync. The server's clock decides, never the client's."""
import datetime

from moncycle import *


def quiet_cursor(a):
    """A cursor of now, everything the account holds having been written a day before: nothing to tell since."""
    for table in ("user_account", "day_timeline", "day_description", "cycle"):
        sql("UPDATE %s SET last_write_db = last_write_db - INTERVAL 1 DAY WHERE no_user_account = ?" % table, a.id)
    return a.get("timeline_sync").data["syncTimestamp"]


class Sync(ApiTest):
    def test_the_cursor_is_the_real_moment_in_utc(self):
        # a server whose database ran in another zone told its local time with a "Z": at least half an hour off, never a few minutes
        stamp = Account().get("timeline_sync").data["syncTimestamp"]
        moment = datetime.datetime.fromisoformat(stamp)
        self.assertLess(abs((datetime.datetime.now(datetime.timezone.utc) - moment).total_seconds()), 600, stamp)

    def test_the_first_sync_has_every_day_the_labels_and_the_cycles(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True, "freeMucusObservation": ["creamy"]})
        a.post("day/2026-09-25", {"stampColor": "Red"})
        d = a.get("timeline_sync").data
        self.assertEqual(sorted(d), ["allCyclesFirstDay", "allObservationPausedDates", "cycles", "days", "descriptions", "syncTimestamp"])
        self.assertEqual([x["date"] for x in d["days"]], ["2026-09-20", "2026-09-25"])
        self.assertEqual(d["allCyclesFirstDay"], ["2026-09-20"])
        self.assertEqual([(c["startDate"], c["finished"]) for c in d["cycles"]], [("2026-09-20", False)])
        self.assertEqual([x["name"] for x in d["descriptions"]], ["creamy"])

    def test_since_selects_on_the_server_clock_with_an_overlap(self):
        a = Account()
        a.post("day/2026-09-20", {"stampColor": "Red"})
        self.assertStatus(a.get("timeline_sync?since=2099-01-01T00:00:00Z"), 304)
        self.assertEqual(len(a.get("timeline_sync?since=2000-01-01T00:00:00Z").data["days"]), 1)
        # a day written a moment before `since` is sent again: SYNC_OVERLAP_SECONDS (120) covers a write that was still in flight
        stamp = a.get("timeline_sync").data["syncTimestamp"]
        self.assertEqual(len(a.get("timeline_sync?since=" + stamp).data["days"]), 1)

    def test_the_clock_of_the_client_does_not_decide_what_is_sent(self):
        a = Account()
        a.post("day/2026-09-20", {"stampColor": "Red", "lastWriteClientUtc": "2001-01-01T00:00:00Z"})
        self.assertEqual(len(a.get("timeline_sync?since=2026-01-01T00:00:00Z").data["days"]), 1)

    def test_the_labels_come_whole_in_every_sync_so_that_a_deletion_reaches_a_client(self):
        a = Account()
        a.post("description", {"name": "one", "type": "sensation"})
        stamp = "2000-01-01T00:00:00Z"
        did = a.get("description").data[0]["id"]
        a.delete("description/%d" % did)
        self.assertEqual(a.get("timeline_sync?since=" + stamp).data["descriptions"], [])

    def test_a_cleared_day_comes_back_empty(self):
        a = Account()
        a.post("day/2026-09-20", {"stampColor": "Red"})
        stamp = "2000-01-01T00:00:00Z"
        a.delete("day/2026-09-20")
        days = a.get("timeline_sync?since=" + stamp).data["days"]
        self.assertEqual([(d["date"], d["stampColor"]) for d in days], [("2026-09-20", None)])

    def test_renaming_a_label_makes_its_days_change(self):
        a = Account()
        a.post("day/2026-09-20", {"freeMucusObservation": ["creamy"]})
        sql("UPDATE day_timeline SET last_write_db = last_write_db - INTERVAL 1 DAY WHERE no_user_account = ?", a.id)   # the day is "old"
        stamp = a.get("timeline_sync").data["syncTimestamp"]
        self.assertEqual(a.get("timeline_sync?since=" + stamp).data["days"], [])
        a.post("description/%d" % a.get("description").data[0]["id"], {"name": "milky"})
        days = a.get("timeline_sync?since=" + stamp).data["days"]
        self.assertEqual([d["freeMucusObservation"] for d in days], [["milky"]])

    def test_each_day_carries_its_revision_a_cleared_one_included(self):
        a = Account()
        a.post("day/2026-09-20", {"stampColor": "Red"})
        a.post("day/2026-09-20", {"stampColor": "Green"})
        a.post("day/2026-09-21", {"stampColor": "Red"})
        a.delete("day/2026-09-21")
        days = a.get("timeline_sync").data["days"]
        self.assertEqual([(d["date"], d["revision"]) for d in days], [("2026-09-20", 2), ("2026-09-21", 2)])

    def test_observation_paused_dates_are_listed(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True})
        a.post("day/2026-09-27", {"observationPaused": True})
        self.assertEqual(a.get("timeline_sync").data["allObservationPausedDates"], ["2026-09-27"])

    def test_nothing_written_since_the_cursor_is_a_304_with_no_body(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True, "freeMucusObservation": ["creamy"]})
        stamp = quiet_cursor(a)
        r = a.get("timeline_sync?since=" + stamp)
        self.assertEqual((r.status, r.body), (304, b""), r)

    def test_a_sync_from_the_start_is_never_a_304(self):
        a = Account()
        quiet_cursor(a)
        for path in ("timeline_sync", "timeline_sync?since="):
            with self.subTest(path=path):
                self.assertStatus(a.get(path), 200)

    def test_any_change_of_what_a_sync_carries_ends_the_304(self):
        def label(a):
            return a.get("description").data[0]["id"]

        def cycle(a):
            return a.get("cycle").data[0]["id"]

        changes = {
            "a day written": lambda a: a.post("day/2026-09-22", {"stampColor": "Red"}),
            "a day cleared": lambda a: a.delete("day/2026-09-21"),
            "a label made": lambda a: a.post("description", {"name": "new", "type": "sensation"}),
            "a label no day carries renamed": lambda a: a.post("description/%d" % label(a), {"name": "other"}),
            # no row left and no day stamped: the account's row is what tells it
            "a label no day carries deleted": lambda a: a.delete("description/%d" % label(a)),
            "a cycle made": lambda a: a.post("cycle", {"startDate": "2026-09-21"}),
            "a comment of a cycle": lambda a: a.post("cycle/%d" % cycle(a), {"comment": "c"}),
            "a cycle deleted": lambda a: a.delete("cycle/%d" % cycle(a)),
        }
        for name, change in changes.items():
            with self.subTest(name):
                a = Account()
                a.post("description", {"name": "unused", "type": "sensation"})
                a.post("day/2026-09-20", {"cycleFirstDay": True})
                a.post("day/2026-09-21", {"stampColor": "Green"})
                stamp = quiet_cursor(a)
                self.assertStatus(a.get("timeline_sync?since=" + stamp), 304)
                self.assertLess(change(a).status, 300)
                self.assertStatus(a.get("timeline_sync?since=" + stamp), 200)

    def test_a_write_of_another_account_leaves_the_304(self):
        a = Account()
        stamp = quiet_cursor(a)
        Account().post("day/2026-09-20", {"stampColor": "Red"})
        self.assertStatus(a.get("timeline_sync?since=" + stamp), 304)

    def test_a_bad_since(self):
        self.assertIssues(Account().get("timeline_sync?since=yesterday"), "query.since")
