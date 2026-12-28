# SPDX-License-Identifier: AGPL-3.0-or-later
"""/cycle: a cycle is a row of its own on its first day, with a type and a comment. The days start and stop cycles with
cycleFirstDay; a cycle with content is protected from that. The type is each cycle's: a new one takes the one its first day had."""
from moncycle import *


def if_match(value):
    return {"headers": {"If-Match": value}}


def cycle_on(a, date):
    """The cycle of the account that starts on `date`, as GET /cycle lists it."""
    found = [c for c in a.get("cycle").data if c["startDate"] == date]
    return found[0] if found else None


def types(a):
    """[(first day, method, temperature)] of the cycles of the account, oldest first."""
    return [(c["startDate"], c["method"], c["temperatureTracking"]) for c in reversed(a.get("cycle").data)]


class FromTheDays(ApiTest):
    def test_the_first_day_of_all_makes_a_cervical_mucus_cycle_without_temperature_in_get_cycle_and_the_sync(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True})
        cycles = a.get("cycle").data
        self.assertEqual([(c["startDate"], c["method"], c["temperatureTracking"], c["comment"], c["finished"]) for c in cycles],
                         [("2026-09-20", "cervicalMucus", False, None, False)])
        self.assertEqual(a.get("timeline_sync").data["cycles"], cycles)

    def test_writing_a_first_day_again_keeps_its_cycle(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True})
        before = cycle_on(a, "2026-09-20")
        a.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red"})
        self.assertEqual(cycle_on(a, "2026-09-20"), before)

    def test_writing_the_day_with_false_deletes_a_cycle_without_content(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True})
        self.assertStatus(a.post("day/2026-09-20", {"cycleFirstDay": False, "stampColor": "Red"}), 200)
        self.assertEqual(a.get("cycle").data, [])

    def test_clearing_the_day_deletes_a_cycle_without_content(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True})
        self.assertStatus(a.delete("day/2026-09-20"), 204)
        self.assertEqual(a.get("cycle").data, [])
        self.assertEqual(a.get("timeline_sync").data["allCyclesFirstDay"], [])

    def test_a_day_write_that_would_drop_a_cycle_with_a_comment_is_409_and_writes_nothing(self):
        a = Account()
        day = a.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red"}).data
        cycle = a.post("cycle/%d" % cycle_on(a, "2026-09-20")["id"], {"comment": "holidays"}).data
        r = a.post("day/2026-09-20", {"stampColor": "Green"})   # cycleFirstDay left out is false: the whole day is sent
        self.assertError(r, 409, "cycle_has_content")
        self.assertEqual(r.error["details"]["cycle"], cycle)
        self.assertEqual(a.get("day/2026-09-20").data, day)

    def test_clearing_a_day_that_starts_a_cycle_with_a_comment_is_409_and_clears_nothing(self):
        a = Account()
        day = a.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red"}).data
        a.post("cycle/%d" % cycle_on(a, "2026-09-20")["id"], {"comment": "a long trip"})
        self.assertError(a.delete("day/2026-09-20"), 409, "cycle_has_content")
        self.assertEqual(a.get("day/2026-09-20").data, day)
        self.assertEqual(cycle_on(a, "2026-09-20")["comment"], "a long trip")


class Writing(ApiTest):
    def test_post_cycle_makes_it_with_the_type_asked_and_the_empty_day_it_starts_on(self):
        a = Account()
        r = a.post("cycle", {"startDate": "2026-09-20", "comment": "slept badly", **TYPES[1]})
        self.assertStatus(r, 201)
        self.assertTrue(r.headers["Location"].endswith("/cycle/%d" % r.data["id"]))
        self.assertEqual(r.headers["ETag"], '"1"')
        self.assertEqual((r.data["startDate"], r.data["method"], r.data["temperatureTracking"], r.data["comment"], r.data["revision"]),
                         ("2026-09-20", "cervicalMucus", True, "slept badly", 1))
        day = a.get("day/2026-09-20").data
        self.assertEqual((day["cycleFirstDay"], day["cycleDay"], day["stampColor"], day["revision"]), (True, 1, None, 1))

    def test_post_cycle_on_a_day_that_exists_starts_it_there_and_moves_its_revision(self):
        a = Account()
        a.post("day/2026-09-20", {"stampColor": "Red"})
        a.post("cycle", {"startDate": "2026-09-20"})
        day = a.get("day/2026-09-20").data
        self.assertEqual((day["cycleFirstDay"], day["stampColor"], day["revision"]), (True, "Red", 2))

    def test_post_cycle_on_a_date_that_starts_one_is_409_cycle_exists_with_its_id(self):
        a = Account()
        first = a.post("cycle", {"startDate": "2026-09-20"}).data
        r = a.post("cycle", {"startDate": "2026-09-20", "comment": "again"})
        self.assertError(r, 409, "cycle_exists")
        self.assertEqual(r.error["details"]["id"], first["id"])

    def test_a_move_keeps_the_id_comment_and_type_and_the_sync_sends_the_days_after_it(self):
        a = Account()
        a.post("cycle", {"startDate": "2026-09-10", **TYPES[3]})
        for date in ("2026-09-20", "2026-09-21", "2026-09-22"):
            a.post("day/" + date, {"stampColor": "Green"})
        cycle = a.post("cycle", {"startDate": "2026-09-20", "comment": "c"}).data
        # written an hour ago, past the overlap of the sync: only what the move stamps comes back
        sql("UPDATE day_timeline SET last_write_db = NOW() - INTERVAL 1 HOUR WHERE no_user_account = ?", a.id)
        since = a.get("timeline_sync").data["syncTimestamp"]

        moved = a.post("cycle/%d" % cycle["id"], {"startDate": "2026-09-21"}).data
        self.assertEqual((moved["id"], moved["comment"], moved["method"], moved["startDate"], moved["revision"]),
                         (cycle["id"], "c", "fertilityCare", "2026-09-21", 2))
        days = {d["date"]: d for d in a.get("timeline_sync?since=" + since).data["days"]}
        self.assertEqual({date: (d["cycleStartDate"], d["cycleDay"], d["cycleFirstDay"]) for date, d in days.items()}, {
            "2026-09-20": ("2026-09-10", 11, False),
            "2026-09-21": ("2026-09-21", 1, True),
            "2026-09-22": ("2026-09-21", 2, False),
        })

    def test_a_move_onto_the_start_of_another_cycle_is_409_cycle_exists(self):
        a = Account()
        a.post("cycle", {"startDate": "2026-09-01"})
        later = a.post("cycle", {"startDate": "2026-09-29"}).data
        self.assertError(a.post("cycle/%d" % later["id"], {"startDate": "2026-09-01"}), 409, "cycle_exists")
        self.assertEqual(cycle_on(a, "2026-09-29")["revision"], 1)

    def test_every_write_moves_the_revision_given_as_etag(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        r = a.post("cycle/%d" % cycle["id"], {"comment": "x"})
        self.assertEqual((r.data["revision"], r.headers["ETag"]), (2, '"2"'))
        self.assertEqual(a.get("cycle/%d" % cycle["id"]).headers["ETag"], '"2"')

    def test_an_empty_comment_empties_it_and_null_leaves_it(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20", "comment": "c"}).data
        self.assertEqual(a.post("cycle/%d" % cycle["id"], {"comment": None, "startDate": "2026-09-21"}).data["comment"], "c")
        self.assertEqual(a.post("cycle/%d" % cycle["id"], {"comment": "  \r\n "}).data["comment"], None)

    def test_the_comment_is_cleaned_and_limited(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20", "comment": " x\x07\r\ny "}).data
        self.assertEqual(cycle["comment"], "x\ny")
        self.assertEqual(a.post("cycle/%d" % cycle["id"], {"comment": "é" * 1024}).status, 200)
        r = a.post("cycle/%d" % cycle["id"], {"comment": "c" * 1025})
        self.assertIssues(r, "comment")
        self.assertEqual({i["code"] for i in r.error["details"]["issues"]}, {"too_long"})

    def test_a_cycle_has_no_title(self):
        a = Account()
        self.assertIssues(a.post("cycle", {"startDate": "2026-09-20", "title": "x"}), "title")
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        self.assertNotIn("title", cycle)
        self.assertIssues(a.post("cycle/%d" % cycle["id"], {"title": "x"}), "title")

    def test_a_cycle_needs_a_real_start_date_and_a_change_something_to_change(self):
        a = Account()
        self.assertIssues(a.post("cycle", {"comment": "x"}), "startDate")
        self.assertIssues(a.post("cycle", {"startDate": "2026-02-30"}), "startDate")
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        self.assertIssues(a.post("cycle/%d" % cycle["id"], {"lastWriteClientUtc": "2026-09-20T10:00:00Z"}), "body")

    def test_the_fields_the_server_writes_are_refused(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        r = a.post("cycle/%d" % cycle["id"], {"comment": "x", "id": 3, "finished": False, "revision": 1, "lastWriteDb": "2026-09-20T10:00:00Z"})
        self.assertIssues(r, "id", "finished", "revision", "lastWriteDb")

    def test_a_wrong_type_is_refused_at_creation_and_on_a_change(self):
        a = Account()
        wrong = {"method": "symptomatic", "temperatureTracking": "yes"}
        self.assertIssues(a.post("cycle", {"startDate": "2026-09-20", **wrong}), "method", "temperatureTracking")
        self.assertEqual(a.get("cycle").data, [])
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        self.assertIssues(a.post("cycle/%d" % cycle["id"], wrong), "method", "temperatureTracking")

    def test_deleting_a_cycle_removes_it_whatever_it_holds_and_its_day_stays(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red"})
        cycle = a.post("cycle/%d" % cycle_on(a, "2026-09-20")["id"], {"comment": "c"}).data
        self.assertStatus(a.delete("cycle/%d" % cycle["id"]), 204)
        self.assertError(a.get("cycle/%d" % cycle["id"]), 404, "not_found")
        day = a.get("day/2026-09-20").data
        self.assertEqual((day["cycleFirstDay"], day["stampColor"], day["cycleStartDate"]), (False, "Red", None))

    def test_another_accounts_cycle_is_not_found(self):
        a, b = Account(), Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        path = "cycle/%d" % cycle["id"]
        self.assertError(b.get(path), 404, "not_found")
        self.assertError(b.post(path, {"comment": "mine"}), 404, "not_found")
        self.assertError(b.delete(path), 404, "not_found")
        self.assertEqual(a.get(path).data, cycle)


class Conditions(ApiTest):
    def test_an_if_match_on_another_revision_is_412_with_the_cycle_as_it_is(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        current = a.post("cycle/%d" % cycle["id"], {"comment": "phone"}).data
        r = a.post("cycle/%d" % cycle["id"], {"comment": "laptop"}, **if_match('"1"'))
        self.assertError(r, 412, "revision_mismatch")
        self.assertEqual(r.error["details"]["current"], current)
        self.assertError(a.delete("cycle/%d" % cycle["id"], **if_match('"1"')), 412, "revision_mismatch")
        self.assertEqual(a.post("cycle/%d" % cycle["id"], {"comment": "laptop"}, **if_match('"2"')).data["revision"], 3)

    def test_without_if_match_a_change_older_than_the_cycle_is_409_stale_write(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20", "lastWriteClientUtc": "2026-09-20T10:00:00Z"}).data
        path = "cycle/%d" % cycle["id"]
        self.assertError(a.post(path, {"comment": "old", "lastWriteClientUtc": "2026-09-20T09:00:00Z"}), 409, "stale_write")
        self.assertError(a.delete(path + "?lastWriteClientUtc=2026-09-20T09:00:00Z"), 409, "stale_write")
        self.assertStatus(a.post(path, {"comment": "same moment", "lastWriteClientUtc": "2026-09-20T10:00:00Z"}), 200)
        self.assertStatus(a.post(path, {"comment": "late clock"}, **if_match('"2"')), 200)

    def test_a_malformed_if_match_is_a_400_naming_the_header(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20"}).data
        self.assertIssues(a.post("cycle/%d" % cycle["id"], {"comment": "x"}, **if_match("1")), "If-Match")


class Type(ApiTest):
    def test_a_new_cycle_takes_the_type_of_the_one_before_it_however_it_is_made(self):
        a = Account()
        a.post("cycle", {"startDate": "2026-08-01", **TYPES[4]})
        a.post("cycle", {"startDate": "2026-08-29"})
        a.post("day/2026-09-26", {"cycleFirstDay": True})
        self.assertEqual(types(a), [("2026-08-01", "fertilityCare", True), ("2026-08-29", "fertilityCare", True), ("2026-09-26", "fertilityCare", True)])

    def test_a_cycle_split_in_two_keeps_its_type_on_both_sides(self):
        a = Account()
        a.post("cycle", {"startDate": "2026-08-01", **TYPES[3]})
        a.post("cycle", {"startDate": "2026-09-01", **TYPES[1]})
        a.post("day/2026-08-15", {"cycleFirstDay": True})
        self.assertEqual(types(a), [("2026-08-01", "fertilityCare", False), ("2026-08-15", "fertilityCare", False), ("2026-09-01", "cervicalMucus", True)])

    def test_a_cycle_before_the_first_one_takes_its_type(self):
        a = Account()
        a.post("cycle", {"startDate": "2026-09-01", **TYPES[3]})
        a.post("day/2026-08-01", {"cycleFirstDay": True})
        self.assertEqual(types(a)[0], ("2026-08-01", "fertilityCare", False))

    def test_the_part_of_the_type_not_asked_at_creation_is_the_one_the_date_had(self):
        a = Account()
        a.post("cycle", {"startDate": "2026-08-01", **TYPES[1]})
        made = a.post("cycle", {"startDate": "2026-09-01", "method": "fertilityCare"}).data
        self.assertEqual((made["method"], made["temperatureTracking"]), ("fertilityCare", True))

    def test_the_type_of_the_current_cycle_changes_and_the_other_part_is_kept(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-20", **TYPES[1]}).data
        changed = a.post("cycle/%d" % cycle["id"], {"method": "fertilityCare"}).data
        self.assertEqual((changed["method"], changed["temperatureTracking"]), ("fertilityCare", True))

    def test_the_type_of_a_finished_cycle_changes_alone(self):
        a = Account()
        first = a.post("cycle", {"startDate": "2026-09-01"}).data
        a.post("cycle", {"startDate": "2026-09-29"})
        self.assertTrue(cycle_on(a, "2026-09-01")["finished"])
        r = a.post("cycle/%d" % first["id"], {"method": "fertilityCare", "temperatureTracking": True})
        self.assertStatus(r, 200)
        self.assertEqual(r.data["revision"], 2)
        self.assertEqual(types(a), [("2026-09-01", "fertilityCare", True), ("2026-09-29", "cervicalMucus", False)])

    def test_the_type_of_a_paused_cycle_changes(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-01"}).data
        a.post("day/2026-09-15", {"observationPaused": True})
        self.assertTrue(a.get("cycle/%d" % cycle["id"]).data["finished"])
        self.assertEqual(a.post("cycle/%d" % cycle["id"], {"method": "fertilityCare"}).data["method"], "fertilityCare")

    def test_a_change_of_type_leaves_the_days_as_they_are(self):
        a = Account()
        cycle = a.post("cycle", {"startDate": "2026-09-01"}).data
        a.post("day/2026-09-02", {"stampColor": "Red", "temperature": 36.5})
        before = a.get("day/2026-09-02").data
        a.post("cycle/%d" % cycle["id"], TYPES[3])
        self.assertEqual(a.get("day/2026-09-02").data, before)
