# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET/POST/DELETE /day: writing a day replaces it whole, reading it back, what is refused, which write wins."""
import datetime
import json

from moncycle import *

D = "2026-09-20"


class WriteAndRead(ApiTest):
    @classmethod
    def setUpClass(cls):
        cls.a = Account(method=2)

    def test_a_new_day_is_201_with_its_address_then_a_replacement_is_200(self):
        a = Account()
        r = a.post("day/" + D, {"stampColor": "Red", "comment": "cramps"})
        self.assertStatus(r, 201)
        self.assertEqual(r.headers["Location"], "/api/v3/day/" + D)
        self.assertEqual((r.data["date"], r.data["stampColor"], r.data["comment"]), (D, "Red", "cramps"))
        self.assertStatus(a.post("day/" + D, {"stampColor": "Green"}), 200)

    def test_a_write_replaces_the_whole_day(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "comment": "x", "sexUnion": True, "temperature": 36.5, "freeMucusObservation": ["creamy"]})
        a.post("day/" + D, {"stampColor": "Green"})
        d = a.get("day/" + D).data
        self.assertEqual(d["stampColor"], "Green")
        self.assertEqual((d["comment"], d["sexUnion"], d["temperature"], d["freeMucusObservation"]), ("", False, None, []))

    def test_a_day_comes_back_as_it_was_written(self):
        a = Account()
        sent = {"stampColor": "White", "stampBaby": True, "sexUnion": True, "counterStart": 3, "temperature": 36.55, "temperatureTime": "07:30:00",
                "freeMucusSensation": ["wet"], "freeMucusObservation": ["clear", "stretchy"], "comment": "ok"}
        a.post("day/" + D, sent)
        got = a.get("day/" + D).data
        for key, value in sent.items():
            self.assertEqual(got[key], value, key)

    def test_a_comment_holds_512_characters_and_not_513(self):
        a = Account()
        self.assertStatus(a.post("day/" + D, {"comment": "é" * 512}), 201)
        self.assertEqual(a.get("day/" + D).data["comment"], "é" * 512)
        self.assertStatus(a.post("day/" + D, {"comment": "é" * 513}), 400)

    def test_a_day_nothing_is_stored_for_is_empty_not_404(self):
        d = Account().get("day/2026-01-01").data
        self.assertEqual((d["date"], d["stampColor"], d["comment"], d["lastWriteDb"]), ("2026-01-01", None, "", None))

    def test_the_first_day_of_a_cycle_gives_the_cycle_day_of_the_following_days(self):
        a = Account()
        a.post("day/2026-09-20", {"cycleFirstDay": True})
        a.post("day/2026-09-23", {"stampColor": "Green"})
        d = a.get("day/2026-09-23").data
        self.assertEqual((d["cycleStartDate"], d["cycleDay"]), ("2026-09-20", 4))

    def test_the_fields_the_server_computes_are_accepted_and_dropped(self):
        a = Account()
        r = a.post("day/" + D, {"date": D, "cycleDay": 99, "cycleStartDate": "2000-01-01", "lastWriteDb": "2000-01-01T00:00:00Z", "stampColor": "Red"})
        self.assertStatus(r, 201)
        self.assertNotEqual(r.data["cycleDay"], 99)

    def test_fertilitycare_codes(self):
        b = Account(method=3)
        b.post("day/" + D, {"stampColor": "Green", "codifiedMucusObservation": ["C", "K"], "codifiedArrow": "Up"})
        d = b.get("day/" + D).data
        self.assertEqual((d["codifiedMucusObservation"], d["codifiedArrow"]), (["C", "K"], "Up"))

    def test_each_part_of_a_fertilitycare_note_comes_back_in_its_own_field(self):
        b = Account(method=3)
        note = {"codifiedBleedingObservation": ["VL"], "codifiedBleedingBrown": True, "codifiedMucusSensation": ["10WL"],
                "codifiedMucusObservation": ["K", "L"], "codifiedNumberObservations": ["AD"], "codifiedPainObservations": ["RAP"]}
        self.assertStatus(b.post("day/" + D, note), 201)
        d = b.get("day/" + D).data
        self.assertEqual({k: d[k] for k in note}, note)

    def test_a_fertilitycare_day_read_can_be_sent_back_and_a_day_without_a_note_says_so(self):
        b = Account(method=3)
        b.post("day/" + D, {"stampColor": "Green"})
        d = b.get("day/" + D).data
        self.assertEqual((d["codifiedBleedingObservation"], d["codifiedBleedingBrown"], d["codifiedMucusObservation"]), ([], False, []))
        self.assertStatus(b.post("day/" + D, d), 200)

    def test_zero_is_a_fertilitycare_code_not_an_empty_one(self):
        b = Account(method=3)
        b.post("day/" + D, {"codifiedMucusSensation": ["0"]})
        self.assertEqual(b.get("day/" + D).data["codifiedMucusSensation"], ["0"])

    def test_the_mucus_letters_are_answered_in_one_order_each_once_and_any_case_is_read(self):
        b = Account(method=3)
        b.post("day/" + D, {"codifiedMucusObservation": ["l", "K", "r", "B", "K"], "codifiedNumberObservations": ["x1"]})
        d = b.get("day/" + D).data
        self.assertEqual((d["codifiedMucusObservation"], d["codifiedNumberObservations"]), (["B", "K", "R", "L"], ["X1"]))

    def test_every_part_of_a_fertilitycare_note_takes_several_codes_even_where_the_notation_wants_one(self):
        b = Account(method=3)
        note = {"codifiedBleedingObservation": ["m", "VH", "H"], "codifiedMucusSensation": ["10DL", "0", "2W"], "codifiedNumberObservations": ["AD", "X1", "X3"],
                "codifiedPainObservations": ["LAP", "AP", "RAP"], "codifiedBleedingBrown": True}
        self.assertStatus(b.post("day/" + D, note), 201)
        d = b.get("day/" + D).data
        self.assertEqual((d["codifiedBleedingObservation"], d["codifiedMucusSensation"], d["codifiedNumberObservations"], d["codifiedPainObservations"]),
                         (["VH", "H", "M"], ["0", "2W", "10DL"], ["X1", "X3", "AD"], ["AP", "RAP", "LAP"]))
        self.assertStatus(b.post("day/" + D, {"codifiedBleedingObservation": None}), 200)
        self.assertEqual(b.get("day/" + D).data["codifiedBleedingObservation"], [])

    def test_a_fertilitycare_note_must_be_given_in_its_parts(self):
        b = Account(method=3)
        for field, value in (("codifiedBleedingObservation", "VLB"), ("codifiedBleedingObservation", ["B"]), ("codifiedBleedingObservation", ["HM"]),
                             ("codifiedMucusSensation", ["10KL"]), ("codifiedMucusSensation", ["24"]), ("codifiedNumberObservations", "X1"),
                             ("codifiedPainObservations", "AP"), ("codifiedPainObservations", ["AP", "ZAP"]), ("codifiedMucusObservation", "CK"),
                             ("codifiedMucusObservation", ["CK"]), ("codifiedMucusObservation", [1]), ("codifiedBleedingBrown", "B")):
            with self.subTest(field=field, value=value):
                r = b.post("day/" + D, {field: value})
                self.assertError(r, 400, "validation_failed")
                self.assertEqual(r.error["details"]["issues"][0]["field"], field)

    def test_clearing_a_day(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "comment": "x"})
        self.assertStatus(a.delete("day/" + D), 204)
        d = a.get("day/" + D).data
        self.assertEqual((d["stampColor"], d["comment"]), (None, ""))

    def test_accounts_do_not_see_each_others_days(self):
        a, b = Account(), Account()
        a.post("day/" + D, {"stampColor": "Red"})
        self.assertIsNone(b.get("day/" + D).data["stampColor"])


class Reading(ApiTest):
    @classmethod
    def setUpClass(cls):
        cls.a = Account()
        for day, color in [("2026-09-20", "Red"), ("2026-09-21", "Green"), ("2026-09-25", "White")]:
            cls.a.post("day/" + day, {"stampColor": color})

    def test_a_range_lists_the_days_that_exist_oldest_first(self):
        days = self.a.get("day?from=2026-09-20&to=2026-09-30").data
        self.assertEqual([d["date"] for d in days], ["2026-09-20", "2026-09-21", "2026-09-25"])

    def test_a_list_of_dates_answers_every_date_asked(self):
        days = self.a.get("day?dates=2026-09-20,2026-09-22").data
        self.assertEqual([(d["date"], d["stampColor"]) for d in days], [("2026-09-20", "Red"), ("2026-09-22", None)])

    def test_at_most_100_days_at_a_time(self):
        self.assertStatus(self.a.get("day?from=2026-01-01&to=2026-04-10"), 200)    # 100 days
        self.assertIssues(self.a.get("day?from=2026-01-01&to=2026-04-11"), "query.to")   # 101

    def test_dates_and_a_range_do_not_mix(self):
        self.assertIssues(self.a.get("day?dates=2026-09-20&from=2026-09-20&to=2026-09-21"), "query.dates")


class Refusals(ApiTest):
    @classmethod
    def setUpClass(cls):
        cls.a = Account()

    def test_every_problem_is_listed_not_just_the_first(self):
        r = self.a.post("day/" + D, {"stampColor": "Pink", "temperature": "hot", "comment": "x" * 5000, "stampColour": "Red"})
        self.assertIssues(r, "stampColor", "temperature", "comment", "stampColour")
        codes = {i["field"]: i["code"] for i in r.error["details"]["issues"]}
        self.assertEqual(codes, {"stampColor": "invalid_value", "temperature": "wrong_type", "comment": "too_long", "stampColour": "unknown_field"})

    def test_a_number_out_of_range(self):
        self.assertIssues(self.a.post("day/" + D, {"temperature": 100}), "temperature")
        self.assertIssues(self.a.post("day/" + D, {"counterStart": 300}), "counterStart")

    def test_a_list_an_object_or_a_number_where_a_string_is_expected_is_a_400_never_a_500(self):
        for field, value in [("stampColor", ["Red"]), ("stampColor", {"a": 1}), ("stampColor", 5), ("comment", ["x"]), ("freeMucusObservation", "creamy"),
                             ("codifiedArrow", ["Up"]), ("temperatureTime", 12), ("sexUnion", "yes")]:
            with self.subTest(field=field, value=value):
                self.assertStatus(self.a.post("day/" + D, {field: value}), 400)

    def test_a_date_that_is_not_in_the_calendar(self):
        for date in ("2026-02-30", "hello", "2026-13-01", "26-09-20"):
            with self.subTest(date=date):
                self.assertIssues(self.a.get("day/" + date), "path.date")
                self.assertIssues(self.a.post("day/" + date, {}), "path.date")

    def test_the_date_of_the_body_must_be_the_one_of_the_address(self):
        self.assertIssues(self.a.post("day/2026-09-23", {"date": "2026-09-22"}), "date")

    def test_there_is_no_put(self):
        self.assertError(self.a.call("PUT", "day/" + D, {}), 405, "method_not_allowed")

    def test_a_delete_takes_no_body(self):
        self.assertStatus(self.a.call("DELETE", "day/" + D, {"x": 1}), 400)


class LateWrites(ApiTest):
    """The write made last wins, by the client's own clock (lastWriteClientUtc)."""

    def test_an_older_write_is_refused_with_409(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "lastWriteClientUtc": "2026-10-01T10:00:00Z"})
        r = a.post("day/" + D, {"stampColor": "Green", "lastWriteClientUtc": "2026-10-01T09:59:59Z"})
        self.assertError(r, 409, "stale_write")
        self.assertEqual(a.get("day/" + D).data["stampColor"], "Red")

    def test_the_same_moment_goes_through_so_a_write_sent_twice_is_harmless(self):
        a = Account()
        body = {"stampColor": "Red", "lastWriteClientUtc": "2026-10-01T10:00:00Z"}
        self.assertStatus(a.post("day/" + D, body), 201)
        self.assertStatus(a.post("day/" + D, body), 200)

    def test_a_newer_write_wins(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "lastWriteClientUtc": "2026-10-01T10:00:00Z"})
        self.assertStatus(a.post("day/" + D, {"stampColor": "Green", "lastWriteClientUtc": "2026-10-01T10:00:01Z"}), 200)
        self.assertEqual(a.get("day/" + D).data["stampColor"], "Green")

    def test_a_clear_is_a_write_too(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "lastWriteClientUtc": "2026-10-01T10:00:00Z"})
        self.assertError(a.delete("day/%s?lastWriteClientUtc=2026-10-01T09:00:00Z" % D), 409, "stale_write")
        self.assertStatus(a.delete("day/%s?lastWriteClientUtc=2026-10-01T11:00:00Z" % D), 204)

    def test_a_clock_far_in_the_future_does_not_shut_the_other_devices_out(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "lastWriteClientUtc": "2099-01-01T00:00:00Z"})
        # another device with a right clock: its moment is now, which is later than the DB clock of the first write
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertStatus(a.post("day/" + D, {"stampColor": "Green", "lastWriteClientUtc": now}), 200)


def if_match(value):
    return {"headers": {"If-Match": value}}


class Revisions(ApiTest):
    """Each write of a day moves its revision by one; If-Match makes a write conditional on the revision the client saw."""

    def test_a_day_is_revision_1_when_made_and_grows_by_one_at_each_write_and_clear(self):
        a = Account()
        self.assertEqual(a.post("day/" + D, {"stampColor": "Red"}).data["revision"], 1)
        self.assertEqual(a.post("day/" + D, {"stampColor": "Red"}).data["revision"], 2)   # the same content is a write too
        self.assertEqual(a.delete("day/" + D).headers["ETag"], '"3"')
        r = a.get("day/" + D)
        self.assertEqual((r.data["revision"], r.headers["ETag"]), (3, '"3"'))
        self.assertEqual([d["revision"] for d in a.get("timeline_sync").data["days"]], [3])
        self.assertEqual([d["revision"] for d in a.get("day?dates=" + D).data], [3])

    def test_a_date_never_written_is_revision_0(self):
        a = Account()
        r = a.get("day/2026-01-01")
        self.assertEqual((r.data["revision"], r.headers["ETag"]), (0, '"0"'))
        self.assertEqual(a.delete("day/2026-01-01").headers["ETag"], '"0"')   # nothing to clear, still no row

    def test_a_write_on_the_revision_it_saw_goes_through_and_answers_the_new_one(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red"})
        r = a.post("day/" + D, {"stampColor": "Green"}, **if_match('"1"'))
        self.assertStatus(r, 200)
        self.assertEqual((r.data["revision"], r.headers["ETag"]), (2, '"2"'))
        self.assertStatus(a.post("day/" + D, {"stampColor": "Yellow"}, **if_match(r.headers["ETag"])), 200)   # chained, no read between

    def test_a_write_on_an_older_revision_is_412_with_the_day_as_it_is_and_nothing_is_written(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "freeMucusObservation": ["creamy"], "comment": "theirs"})
        a.post("day/" + D, {"stampColor": "Red", "freeMucusObservation": ["creamy"], "comment": "theirs again"})
        r = a.post("day/" + D, {"stampColor": "Green", "comment": "mine"}, **if_match('"1"'))
        self.assertError(r, 412, "revision_mismatch")
        current = r.error["details"]["current"]
        self.assertEqual(current, a.get("day/" + D).data)   # the shape of GET /day/{date}
        self.assertEqual((current["revision"], current["comment"], current["freeMucusObservation"]), (2, "theirs again", ["creamy"]))

    def test_a_clear_on_an_older_revision_is_412_and_on_the_right_one_goes_through(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red"})
        a.post("day/" + D, {"stampColor": "Green"})
        r = a.delete("day/" + D, **if_match('"1"'))
        self.assertError(r, 412, "revision_mismatch")
        self.assertEqual((r.error["details"]["current"]["stampColor"], a.get("day/" + D).data["stampColor"]), ("Green", "Green"))
        r = a.delete("day/" + D, **if_match('"2"'))
        self.assertStatus(r, 204)
        self.assertEqual(r.headers["ETag"], '"3"')
        self.assertEqual(a.get("day/" + D).data["stampColor"], None)

    def test_if_match_0_is_only_if_the_day_has_no_row(self):
        a = Account()
        r = a.post("day/" + D, {"stampColor": "Red"}, **if_match('"0"'))
        self.assertStatus(r, 201)
        r = a.post("day/" + D, {"stampColor": "Green"}, **if_match('"0"'))
        self.assertError(r, 412, "revision_mismatch")
        self.assertEqual(r.error["details"]["current"]["stampColor"], "Red")

    def test_if_match_star_is_only_if_the_day_has_a_row(self):
        a = Account()
        r = a.post("day/" + D, {"stampColor": "Red"}, **if_match("*"))
        self.assertError(r, 412, "revision_mismatch")
        current = r.error["details"]["current"]
        self.assertEqual((current["date"], current["revision"], current["stampColor"], current["comment"]), (D, 0, None, ""))
        self.assertEqual(a.get("day/" + D).data["revision"], 0)   # nothing was written
        self.assertError(a.delete("day/" + D, **if_match("*")), 412, "revision_mismatch")
        a.post("day/" + D, {"stampColor": "Red"})
        self.assertStatus(a.post("day/" + D, {"stampColor": "Green"}, **if_match("*")), 200)

    def test_a_malformed_if_match_is_a_400_naming_the_header(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red"})
        for value in ('1', '"x"', '"-1"', 'W/"1"', '"1", "2"', '""', '"01"', '"99999999999"'):
            with self.subTest(value=value):
                self.assertIssues(a.post("day/" + D, {"stampColor": "Green"}, **if_match(value)), "If-Match")
                self.assertIssues(a.delete("day/" + D, **if_match(value)), "If-Match")
        self.assertEqual(a.get("day/" + D).data["revision"], 1)

    def test_a_right_if_match_skips_the_clocks(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "lastWriteClientUtc": "2026-10-01T10:00:00Z"})
        late = {"stampColor": "Green", "lastWriteClientUtc": "2026-10-01T09:00:00Z"}
        self.assertError(a.post("day/" + D, late), 409, "stale_write")   # without If-Match: as before
        self.assertStatus(a.post("day/" + D, late, **if_match('"1"')), 200)
        self.assertError(a.delete("day/%s?lastWriteClientUtc=2026-10-01T08:00:00Z" % D), 409, "stale_write")
        self.assertStatus(a.delete("day/%s?lastWriteClientUtc=2026-10-01T08:00:00Z" % D, **if_match('"2"')), 204)

    def test_a_day_read_with_its_revision_can_be_sent_back_and_the_revision_is_ignored(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red"})
        a.post("day/" + D, {"stampColor": "Red"})
        d = a.get("day/" + D).data
        d["revision"] = 99
        r = a.post("day/" + D, d)
        self.assertStatus(r, 200)
        self.assertEqual(r.data["revision"], 3)

    def test_an_nfp_import_moves_the_revisions(self):
        src = Account()
        src.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red"})
        f = src.get("export/nfp?from=2026-09-01&to=2026-09-30").json
        self.assertNotIn("revision", json.dumps(f))   # the NFP format is fixed
        dst = Account()
        dst.post("day/2026-09-20", {"stampColor": "Green"})
        self.assertStatus(dst.post("import?override=true", f), 200)
        self.assertEqual(dst.get("day/2026-09-20").data["revision"], 2)


class Labels(ApiTest):
    def test_a_new_name_in_free_other_is_a_400_and_the_day_is_unchanged(self):
        a = Account()
        a.post("day/" + D, {"stampColor": "Red", "freeMucusSensation": ["wet"]})
        r = a.post("day/" + D, {"stampColor": "Green", "freeOther": ["brand new"]})
        self.assertIssues(r, "freeOther")
        d = a.get("day/" + D).data
        self.assertEqual((d["stampColor"], d["freeMucusSensation"], d["freeOther"], d["revision"]), ("Red", ["wet"], [], 1))


# A family emoji (two people joined by U+200D ZERO WIDTH JOINER), a RIGHT-TO-LEFT MARK, a SOFT HYPHEN and a private-use character: all text.
KEPT = "\U0001F469‍\U0001F467 ‏مرحبا cer­vix "


class Texts(ApiTest):
    """What the server does to a text: line endings as \\n, control characters out, trimmed; nothing else."""

    def test_a_comment_keeps_joiners_marks_and_soft_hyphens_byte_for_byte(self):
        a = Account()
        self.assertEqual(a.post("day/" + D, {"comment": KEPT}).data["comment"], KEPT)
        self.assertEqual(a.get("day/" + D).data["comment"].encode("utf-8"), KEPT.encode("utf-8"))

    def test_a_comment_has_its_line_endings_made_lf_its_controls_removed_and_is_trimmed(self):
        a = Account()
        sent = " \n\t one\r\ntwo\rthree\x00\x07\x1b\tfour \r\n "
        self.assertEqual(a.post("day/" + D, {"comment": sent}).data["comment"], "one\ntwo\nthree\tfour")

    def test_the_limit_counts_the_cleaned_text(self):
        a = Account()
        r = a.post("day/" + D, {"comment": "  " + "é" * 256 + "\x00\x07" + "é" * 256 + "\r\n"})
        self.assertStatus(r, 201)
        self.assertEqual(r.data["comment"], "é" * 512)

    def test_a_label_name_is_cleaned_the_same_way_then_lower_cased(self):
        a = Account()
        r = a.post("day/" + D, {"freeMucusObservation": ["  Cer­vix \U0001F469‍\U0001F467\x07 "]})
        self.assertEqual(r.data["freeMucusObservation"], ["cer­vix \U0001F469‍\U0001F467"])
        self.assertEqual([d["name"] for d in a.get("description").data], ["cer­vix \U0001F469‍\U0001F467"])
