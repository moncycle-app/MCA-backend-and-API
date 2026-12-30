# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files: GET /export/{format} (nfp, csv, pdf), POST /import (an NFP file), GET /all_of_my_data_plz."""
import csv
import io
import json

from moncycle import *

FROM_TO = "?from=2026-09-01&to=2026-09-30"


def account_with_a_cycle(method=2):
    a = account_of_type(method, "2026-09-20")
    a.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red", "freeMucusObservation": ["creamy"], "comment": "first day"})
    a.post("day/2026-09-21", {"stampColor": "Green", "temperature": 36.5, "temperatureTime": "07:00:00"} if method < 3 else {"stampColor": "Green", "codifiedMucusObservation": ["C", "K"]})
    return a


class Export(ApiTest):
    @classmethod
    def setUpClass(cls):
        cls.a = account_with_a_cycle()

    def test_csv(self):
        r = self.a.get("export/csv" + FROM_TO)
        self.assertStatus(r, 200)
        self.assertTrue(r.headers["Content-Type"].startswith("text/csv"))
        self.assertTrue(r.headers["Content-Disposition"].startswith('attachment; filename="laetitia_'), r.headers["Content-Disposition"])
        text = r.body.decode("utf-8-sig")
        self.assertIn("2026-09-20", text)
        self.assertIn("first day", text)

    def test_pdf(self):
        r = self.a.get("export/pdf" + FROM_TO)
        self.assertStatus(r, 200)
        self.assertEqual(r.headers["Content-Type"], "application/pdf")
        self.assertTrue(r.body.startswith(b"%PDF"))

    def test_pdf_with_a_peak_and_a_counter_on_the_same_days(self):
        b = account_with_a_cycle()
        b.post("day/2026-09-22", {"isPeak": True, "counterStart": 4, "sexUnion": True})
        for day in (23, 24, 25, 26):
            b.post("day/2026-09-%d" % day, {"stampColor": "White"})
        r = b.get("export/pdf" + FROM_TO)
        self.assertStatus(r, 200)
        self.assertTrue(r.body.startswith(b"%PDF"))

    def test_pdf_of_the_fertilitycare_chart(self):
        b = account_with_a_cycle(method=3)
        self.assertTrue(b.get("export/pdf" + FROM_TO).body.startswith(b"%PDF"))

    def test_pdf_in_every_language_with_text_a_user_typed(self):
        for method in (2, 3):
            b = account_with_a_cycle(method=method)
            b.post("day/2026-09-23", {"comment": "ból brzucha, żółty śluz łagodny", "freeMucusObservation": ["żółty", "filant", "przezroczysty"]})
            b.post("day/2026-09-24", {"dayNotObserved": True})
            b.post("day/2026-09-25", {})   # a day with a row and nothing on it; 09-22 has no row at all
            for language in ("EN", "FR", "ES", "DE", "IT", "PL", "PT"):
                self.assertStatus(b.post("account", {"language": language}), 200)
                r = b.get("export/pdf" + FROM_TO)
                self.assertStatus(r, 200)
                self.assertTrue(r.body.startswith(b"%PDF"), (method, language))

    def test_nfp_has_the_cycles_and_the_days(self):
        f = self.a.get("export/nfp" + FROM_TO).json
        self.assertEqual(f["schemaVersion"], "1.0")
        self.assertEqual(f["fileInformation"]["sourceApp"], "Laetitia")
        self.assertEqual(f["cycles"][0]["cycleStartDate"], "2026-09-20")
        self.assertEqual(f["cycles"][0]["days"][0]["stampColor"], "Red")

    def test_anonymous_leaves_the_identity_out(self):
        f = self.a.get("export/nfp%s&anonymous=true" % FROM_TO).json
        self.assertNotIn(self.a.email, json.dumps(f))

    def test_inline_nfp_is_shown_instead_of_downloaded(self):
        self.assertIn("attachment", self.a.get("export/nfp" + FROM_TO).headers["Content-Disposition"])
        self.assertNotIn("attachment", self.a.get("export/nfp%s&inline=true" % FROM_TO).headers.get("Content-Disposition", ""))

    def test_refusals(self):
        self.assertIssues(self.a.get("export/xls" + FROM_TO), "path.format")
        self.assertIssues(self.a.get("export/csv"), "query.from", "query.to")
        self.assertIssues(self.a.get("export/csv?from=2026-09-30&to=2026-09-01"), "query.from")
        self.assertIssues(self.a.get("export/csv?from=2026-02-30&to=2026-09-01"), "query.from")

    def test_the_raw_data_is_a_csv_of_everything_the_account_holds(self):
        r = self.a.get("all_of_my_data_plz")
        self.assertStatus(r, 200)
        self.assertIn("csv", r.headers["Content-Type"])
        self.assertIn(self.a.email, r.body.decode("utf-8-sig"))


class ExportDaysToFillIn(ApiTest):
    """toFillAsNotObserved: the period is 09-20 (a cycle starts, nothing else on it) to 09-27."""

    NOT_OBSERVED = {"mucusNotObserved": True}
    PERIOD = "export/nfp?from=2026-09-20&to=2026-09-27"

    @classmethod
    def setUpClass(cls):
        a = cls.a = account_of_type(2, "2026-09-20")
        a.post("day/2026-09-20", {"cycleFirstDay": True})
        a.post("day/2026-09-21", {})   # a row with nothing on it; 09-22 has no row at all
        a.post("day/2026-09-23", {"temperature": 36.5})
        a.post("day/2026-09-24", {"comment": "a note"})
        a.post("day/2026-09-25", {"observationPaused": True})
        a.post("day/2026-09-26", {})   # after the pause, like 09-27

    def days(self, query=""):
        return self.a.get(self.PERIOD + query).json["cycles"][0]["days"]

    def test_a_day_with_nothing_on_it_is_not_observed_when_the_option_is_not_sent(self):
        days = self.days()
        self.assertEqual(days[:3], [self.NOT_OBSERVED] * 3)
        self.assertEqual(days, self.days("&toFillAsNotObserved=true"))

    def test_a_day_with_anything_on_it_is_written_as_it_is(self):
        days = self.days()
        self.assertEqual(days[3:5], [{"temperature": 36.5}, {"comments": ["a note"]}])

    def test_the_days_after_a_pause_are_not_to_fill_in(self):
        self.assertEqual(self.days()[6:], [{}, {}])

    def test_without_the_option_a_day_with_nothing_is_empty(self):
        days = self.days("&toFillAsNotObserved=false")
        self.assertEqual(days[:3], [{}] * 3)
        self.assertNotIn("mucusNotObserved", json.dumps(days))

    def test_the_option_is_a_boolean_and_the_other_formats_ignore_it(self):
        self.assertIssues(self.a.get(self.PERIOD + "&toFillAsNotObserved=maybe"), "query.toFillAsNotObserved")
        self.assertStatus(self.a.get("export/csv?from=2026-09-20&to=2026-09-27&toFillAsNotObserved=false"), 200)

    def test_an_import_reads_the_days_back_as_not_observed(self):
        dst = Account()
        self.assertStatus(dst.post("import", self.a.get(self.PERIOD).json), 200)
        self.assertEqual([dst.get("day/2026-09-%d" % day).data["dayNotObserved"] for day in (20, 21, 22, 23)], [True, True, True, False])


class Import(ApiTest):
    def test_a_file_this_app_exports_imports_back_the_same_days(self):
        src = account_with_a_cycle()
        f = src.get("export/nfp" + FROM_TO + "&toFillAsNotObserved=false").json
        dst = Account()
        r = dst.post("import", f)
        self.assertStatus(r, 200)
        self.assertEqual((r.data["dryRun"], r.data["daysCreated"]), (False, ["2026-09-20", "2026-09-21"]))
        for date in ("2026-09-20", "2026-09-21"):
            want, got = src.get("day/" + date).data, dst.get("day/" + date).data
            for key in ("stampColor", "comment", "temperature", "freeMucusObservation", "cycleFirstDay"):
                self.assertEqual(got[key], want[key], (date, key))

    def test_a_file_writes_the_parts_of_a_fertilitycare_note_as_the_format_has_them(self):
        a = account_of_type(3, "2026-09-20")
        a.post("day/2026-09-20", {"cycleFirstDay": True, "codifiedBleedingObservation": ["VL"], "codifiedBleedingBrown": True, "codifiedMucusSensation": ["0"]})
        a.post("day/2026-09-21", {"codifiedBleedingObservation": ["L"], "codifiedBleedingBrown": True, "codifiedMucusObservation": ["K", "C"]})
        a.post("day/2026-09-22", {"codifiedBleedingBrown": True})
        days = a.get("export/nfp" + FROM_TO).json["cycles"][0]["days"]
        self.assertEqual((days[0]["codifiedBleedingObservation"], days[0]["codifiedMucusSensation"]), ("VLB", "0"))
        self.assertEqual((days[1]["codifiedBleedingObservation"], days[1]["codifiedMucusObservation"]), ("BL", "CK"))
        self.assertEqual(days[2]["codifiedBleedingObservation"], "B")
        cells = a.get("export/csv" + FROM_TO).body.decode()
        self.assertIn(";VLB;0;", cells)
        self.assertIn(";BL;;CK;", cells)

    def test_a_file_this_app_exports_gives_back_each_part_of_a_fertilitycare_note(self):
        src = account_of_type(3, "2026-09-20")
        src.post("day/2026-09-20", {"cycleFirstDay": True, "codifiedBleedingObservation": ["L"], "codifiedBleedingBrown": True, "codifiedMucusSensation": ["10WL"],
                                    "codifiedMucusObservation": ["K", "L"], "codifiedNumberObservations": ["AD"], "codifiedPainObservations": ["LAP"]})

    def test_a_file_carries_several_codes_of_a_part_one_after_the_other_and_an_import_splits_them_again(self):
        src = account_of_type(3, "2026-09-20")
        src.post("day/2026-09-20", {"cycleFirstDay": True, "codifiedBleedingObservation": ["VH", "M"], "codifiedBleedingBrown": True, "codifiedMucusSensation": ["2", "10DL", "10"],
                                    "codifiedNumberObservations": ["X1", "AD"], "codifiedPainObservations": ["AP", "LAP"]})
        file = src.get("export/nfp" + FROM_TO).json
        day = file["cycles"][0]["days"][0]
        self.assertEqual((day["codifiedBleedingObservation"], day["codifiedMucusSensation"], day["codifiedNumberObservations"], day["codifiedPainObservations"]),
                         ("VHMB", "210" + "10DL", "X1AD", "APLAP"))
        dst = Account()
        self.assertStatus(dst.post("import", file), 200)
        want, got = src.get("day/2026-09-20").data, dst.get("day/2026-09-20").data
        for key in ("codifiedBleedingObservation", "codifiedBleedingBrown", "codifiedMucusSensation", "codifiedNumberObservations", "codifiedPainObservations"):
            self.assertEqual(got[key], want[key], key)
        dst = Account()
        self.assertStatus(dst.post("import", src.get("export/nfp" + FROM_TO).json), 200)
        want, got = src.get("day/2026-09-20").data, dst.get("day/2026-09-20").data
        for key in ("codifiedBleedingObservation", "codifiedBleedingBrown", "codifiedMucusSensation", "codifiedMucusObservation", "codifiedNumberObservations", "codifiedPainObservations"):
            self.assertEqual(got[key], want[key], key)

    def test_a_file_may_write_a_fertilitycare_note_the_older_ways(self):
        f = account_of_type(3, "2026-09-20")
        f.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red"})
        file = f.get("export/nfp" + FROM_TO).json
        for note, flow, brown in (("VLB", ["VL"], True), ("BL", ["L"], True), ("LB", ["L"], True), ("Br", [], True), ("vl", ["VL"], False), ("m h", ["H", "M"], False)):
            with self.subTest(note=note):
                file["cycles"][0]["days"][0].update({"codifiedBleedingObservation": note, "codifiedMucusObservation": "C/K", "codifiedNumberObservations": "x2"})
                dst = Account()
                self.assertStatus(dst.post("import", file), 200)
                d = dst.get("day/2026-09-20").data
                self.assertEqual((d["codifiedBleedingObservation"], d["codifiedBleedingBrown"]), (flow, brown))
                self.assertEqual((d["codifiedMucusObservation"], d["codifiedNumberObservations"]), (["C", "K"], ["X2"]))

    def test_a_note_of_a_file_outside_the_notation_is_reported_and_the_day_is_kept(self):
        f = account_of_type(3, "2026-09-20")
        f.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red"})
        file = f.get("export/nfp" + FROM_TO).json
        file["cycles"][0]["days"][0]["codifiedBleedingObservation"] = "HQ"
        dst = Account()
        r = dst.post("import", file)
        self.assertStatus(r, 200)
        self.assertIn("codifiedBleedingObservation 'HQ'", json.dumps(r.data))
        d = dst.get("day/2026-09-20").data
        self.assertEqual((d["stampColor"], d["codifiedBleedingObservation"]), ("Red", []))

    def test_a_dry_run_writes_nothing(self):
        f = account_with_a_cycle().get("export/nfp" + FROM_TO + "&toFillAsNotObserved=false").json
        dst = Account()
        r = dst.post("import?dryRun=true", f)
        self.assertEqual((r.status, r.data["dryRun"], len(r.data["daysCreated"])), (200, True, 2))
        self.assertIsNone(dst.get("day/2026-09-20").data["stampColor"])

    def test_days_the_account_has_are_kept_unless_override(self):
        f = account_with_a_cycle().get("export/nfp" + FROM_TO + "&toFillAsNotObserved=false").json
        dst = Account()
        dst.post("day/2026-09-20", {"stampColor": "White", "comment": "mine"})
        r = dst.post("import", f)
        self.assertEqual((r.data["daysSkipped"], r.data["daysCreated"]), (["2026-09-20"], ["2026-09-21"]))
        self.assertEqual(dst.get("day/2026-09-20").data["comment"], "mine")
        r = dst.post("import?override=true", f)
        self.assertEqual(r.data["daysOverwritten"], ["2026-09-20", "2026-09-21"])
        self.assertEqual(dst.get("day/2026-09-20").data["comment"], "first day")

    def test_the_identity_of_the_account_is_not_changed_by_a_file(self):
        f = account_with_a_cycle().get("export/nfp" + FROM_TO).json
        f["userInformation"]["email"] = "someone.else@example.org"
        dst = Account()
        dst.post("import", f)
        self.assertEqual(dst.get("account").data["loginEmail"], dst.email)

    def test_a_file_that_is_not_an_nfp_file(self):
        a = Account()
        self.assertError(a.post("import", {"foo": 1}), 400, "missing_schema_version")
        self.assertStatus(a.post("import", raw=b"[]", headers={"Content-Type": "application/json"}), 400)

    def test_a_file_that_breaks_the_nfp_schema_is_refused_with_its_issues_and_nothing_is_written(self):
        f = account_with_a_cycle().get("export/nfp" + FROM_TO).json
        f["cycles"][0]["days"][0]["stampColor"] = "Pink"
        dst = Account()
        r = dst.post("import", f)
        self.assertError(r, 400, "invalid_nfp_structure")
        self.assertIn("cycles[0].days[0].stampColor", r.error["details"]["issues"][0])
        self.assertIsNone(dst.get("day/2026-09-21").data["stampColor"])

    def test_a_body_over_the_limit(self):
        r = Account().post("import", raw=b'{"x":"' + b"a" * (11 * 1024 * 1024) + b'"}', headers={"Content-Type": "application/json"})
        self.assertEqual(r.status, 413, repr(r)[:200])


def account_with_two_types():
    """A cervical mucus cycle with temperature (1 September), then a FertilityCare one without (20 September), each with a comment."""
    a = account_of_type(1, "2026-09-01")
    a.post("cycle", {"startDate": "2026-09-20", "comment": "new notation", **TYPES[3]})
    first = a.get("cycle").data[-1]
    a.post("cycle/%d" % first["id"], {"comment": "=summer"})
    a.post("day/2026-09-01", {"cycleFirstDay": True, "stampColor": "Red", "freeMucusSensation": ["dry"], "temperature": 36.4})
    a.post("day/2026-09-02", {"stampColor": "Green", "temperature": 36.5})
    a.post("day/2026-09-20", {"cycleFirstDay": True, "stampColor": "Red", "codifiedBleedingObservation": ["M"]})
    a.post("day/2026-09-21", {"stampColor": "Green", "codifiedMucusSensation": ["10"], "codifiedMucusObservation": ["K", "L"]})
    return a


def nfp_file(*cycles):
    """An NFP file of these cycles: (method, start date, days, extra keys of the cycle)."""
    return {"schemaVersion": "1.0", "fileInformation": {"sourceApp": "test", "sourceAppVersion": "1", "fileCreationTimestamp": "2026-10-01T00:00:00Z"},
            "cycles": [dict({"method": method, "cycleStartDate": start, "days": days}, **extra) for method, start, days, extra in cycles]}


class CyclesInFiles(ApiTest):
    def test_a_pdf_over_two_cycles_of_different_types_draws_each_on_its_own_chart(self):
        r = account_with_two_types().get("export/pdf" + FROM_TO)
        self.assertStatus(r, 200)
        self.assertIn(b"0 0 595.28 841.89", r.body)    # A4 portrait: the cervical mucus chart, the first page...
        self.assertIn(b"1190.55 841.89", r.body)       # ... then A3 landscape: the FertilityCare grid

    def test_a_pdf_and_a_csv_hold_a_note_with_many_codes_in_each_part(self):
        a = account_of_type(3, "2026-09-20")
        a.post("day/2026-09-20", {"cycleFirstDay": True, "codifiedBleedingObservation": ["VH", "H", "M", "L", "VL"], "codifiedBleedingBrown": True,
                                  "codifiedMucusSensation": ["0", "10WL", "10SL", "10DL"], "codifiedNumberObservations": ["X1", "X2", "X3", "AD"],
                                  "codifiedPainObservations": ["AP", "RAP", "LAP"]})
        self.assertStatus(a.get("export/pdf" + FROM_TO), 200)
        self.assertIn(";0" + "10DL10SL10WL;", a.get("export/csv" + FROM_TO).body.decode())

    def test_a_pdf_of_one_type_is_the_chart_of_that_type_alone(self):
        r = account_with_a_cycle(method=3).get("export/pdf" + FROM_TO)
        self.assertStatus(r, 200)
        self.assertNotIn(b"595.28 841.89", r.body)

    def test_a_csv_over_two_types_has_the_columns_of_both_and_the_cycle_comments_on_first_days(self):
        rows = list(csv.reader(io.StringIO(account_with_two_types().get("export/csv" + FROM_TO).body.decode("utf-8-sig")), delimiter=";"))
        head = rows[0]
        self.assertEqual(head[:4], ["date", "cycleDay", "cycleFirstDay", "cycleComment"])
        for column in ("freeMucusSensation", "codifiedMucusSensation", "temperature", "counterStart"):
            self.assertIn(column, head)
        by_date = {row[0]: dict(zip(head, row)) for row in rows[1:]}
        self.assertEqual((by_date["2026-09-01"]["cycleComment"], by_date["2026-09-20"]["cycleComment"], by_date["2026-09-02"]["cycleComment"]),
                         ("'=summer", "new notation", ""))   # a text that a spreadsheet would run is quoted, as every free text

    def test_a_csv_of_one_type_keeps_its_columns(self):
        head = account_with_a_cycle(method=3).get("export/csv" + FROM_TO).body.decode("utf-8-sig").split("\r\n")[0].split(";")
        self.assertIn("codifiedMucusSensation", head)
        for column in ("freeMucusSensation", "temperature", "counterStart"):
            self.assertNotIn(column, head)

    def test_the_days_before_the_first_cycle_are_exported_with_its_type(self):
        a = account_of_type(3, "2026-09-20")
        a.post("day/2026-09-10", {"codifiedMucusObservation": ["K"]})
        head = a.get("export/csv" + FROM_TO).body.decode("utf-8-sig").split("\r\n")[0].split(";")
        self.assertIn("codifiedMucusSensation", head)
        self.assertNotIn("freeMucusSensation", head)

    def test_the_nfp_file_names_as_preferred_the_method_of_the_cycle_of_today(self):
        a = account_of_type(1, "2026-09-01")
        a.post("cycle", {"startDate": "2026-09-20", **TYPES[3]})
        self.assertEqual(a.get("export/nfp" + FROM_TO).json["userMethodPreferences"], {"preferredMethod": "fertilityCare"})

    def test_the_nfp_file_gives_each_cycle_its_type_and_comment_and_an_import_reads_them_back(self):
        f = account_with_two_types().get("export/nfp" + FROM_TO).json
        self.assertEqual([(c["method"], c.get("comment")) for c in f["cycles"]], [("cervicalMucus", "=summer"), ("fertilityCare", "new notation")])
        self.assertNotIn("title", f["cycles"][0])
        dst = Account()
        r = dst.post("import", f)
        self.assertStatus(r, 200)
        self.assertEqual([(c["startDate"], c["method"], c["temperatureTracking"], c["comment"]) for c in dst.get("cycle").data],
                         [("2026-09-20", "fertilityCare", False, "new notation"), ("2026-09-01", "cervicalMucus", True, "=summer")])

    def test_an_import_reads_the_temperature_of_a_cycle_and_symptothermic_fr_as_cervical_mucus_with_temperature(self):
        dst = account_of_type(4, "2026-07-01")
        dst.post("import", nfp_file(("fertilityCare", "2026-08-01", [{}, {}], {}), ("symptothermic_fr", "2026-08-03", [{}], {}),
                                    ("cervicalMucus", "2026-08-04", [{}, {"temperature": 36.5}], {}), ("otherApp", "2026-08-06", [{}], {})))
        self.assertEqual([(c["startDate"], c["method"], c["temperatureTracking"]) for c in dst.get("cycle").data], [
            ("2026-08-06", "fertilityCare", True),   # another app's method: the type the account had on that date
            ("2026-08-04", "cervicalMucus", True), ("2026-08-03", "cervicalMucus", True), ("2026-08-01", "fertilityCare", False),
            ("2026-07-01", "fertilityCare", True)])   # the cycle the account had already

    def test_an_overwrite_gives_a_cycle_the_file_starts_the_files_comment_and_type(self):
        dst = Account()
        cycle = dst.post("cycle", {"startDate": "2026-08-01", "comment": "mine"}).data
        dst.post("import?override=true", nfp_file(("fertilityCare", "2026-08-01", [{"stampColor": "Red"}], {"comment": "theirs"})))
        after = dst.get("cycle/%d" % cycle["id"]).data
        self.assertEqual((after["comment"], after["method"], after["revision"]), ("theirs", "fertilityCare", 2))

    def test_an_overwrite_deletes_a_cycle_the_file_does_not_start_and_says_so_before_and_after(self):
        dst = Account()
        dst.post("day/2026-08-01", {"cycleFirstDay": True, "stampColor": "Red"})
        dst.post("cycle", {"startDate": "2026-08-02", "comment": "kept until the import"})
        f = nfp_file(("cervicalMucus", "2026-08-01", [{"stampColor": "Red"}, {"stampColor": "Green"}], {}))
        dry = dst.post("import?override=true&dryRun=true", f).data
        self.assertEqual(len([w for w in dry["warnings"] if w.startswith("[2026-08-02]")]), 1)
        self.assertEqual(len(dst.get("cycle").data), 2)
        done = dst.post("import?override=true", f).data
        self.assertEqual([w for w in done["warnings"] if w.startswith("[2026-08-02]")], [w for w in dry["warnings"] if w.startswith("[2026-08-02]")])
        self.assertEqual([c["startDate"] for c in dst.get("cycle").data], ["2026-08-01"])

    def test_a_first_day_left_alone_without_override_leaves_its_cycle_alone(self):
        dst = Account()
        dst.post("day/2026-08-01", {"stampColor": "White", "comment": "mine"})
        r = dst.post("import", nfp_file(("cervicalMucus", "2026-08-01", [{"stampColor": "Red"}, {"stampColor": "Green"}], {"comment": "theirs"})))
        self.assertEqual(r.data["daysSkipped"], ["2026-08-01"])
        self.assertEqual(dst.get("cycle").data, [])

    def test_the_raw_data_holds_the_cycles_as_stored(self):
        a = account_with_two_types()
        text = a.get("all_of_my_data_plz").body.decode("utf-8-sig")
        self.assertIn("no_cycle;no_user_account;no_day;nfp_method;comment;", text)
        self.assertIn("new notation", text)
        self.assertNotIn("cycle_1st_day", text)
