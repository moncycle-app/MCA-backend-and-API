# SPDX-License-Identifier: AGPL-3.0-or-later
"""The thermal average line (the contract, "The thermal average line"): its rule, and the mucus PDF that draws it when the account's
`thermalAverage` setting is on."""
import re

from moncycle import *

SEPTEMBER = "?from=2026-09-01&to=2026-09-30"


def line(temperatures, peak=None, unit="C"):
    """The rule alone: {"celsius": the height not rounded, "shown": in `unit`, rounded as written}, both None when there is no line."""
    return fixture("thermal_average", temperatures=temperatures, peak=peak, unit=unit)


def chart(a, query=SEPTEMBER):
    """What the mucus PDF of the account is drawn from: {"display", "scale": [low, high, step], "lines": {cycle group: height}}."""
    period = dict(re.findall(r"(from|to)=([0-9-]+)", query))
    return fixture("mucus_chart", userId=a.id, **{"from": period["from"], "to": period["to"]})


def pdf(a, query=SEPTEMBER):
    r = a.get("export/pdf" + query)
    assert r.status == 200, r
    return re.sub(rb"/CreationDate \([^)]*\)", b"", r.body)   # the only part that changes from one second to the next


def record(a, days):
    """days: {"2026-09-01": temperature or a day body}"""
    for date, day in days.items():
        r = a.post("day/" + date, day if isinstance(day, dict) else {"temperature": day})
        assert r.status in (200, 201), r


class TheRule(ApiTest):
    def test_without_a_peak_the_line_is_the_mean_of_the_last_three_days_in_a_row_plus_0_3(self):
        r = line({"2026-09-01": 36.5, "2026-09-02": 36.6, "2026-09-03": 36.7, "2026-09-04": 36.4})
        self.assertAlmostEqual(r["celsius"], (36.6 + 36.7 + 36.4) / 3 + 0.3, places=9)
        self.assertEqual(r["shown"], 36.87)

    def test_without_a_peak_a_last_run_shorter_than_three_days_gives_no_line_even_after_a_long_one(self):
        r = line({"2026-09-01": 36.5, "2026-09-02": 36.6, "2026-09-03": 36.7, "2026-09-04": 36.4, "2026-09-06": 36.8, "2026-09-07": 36.9})
        self.assertIsNone(r["celsius"])
        self.assertIsNone(r["shown"])

    def test_a_missing_date_ends_a_run(self):
        self.assertIsNone(line({"2026-09-01": 36.5, "2026-09-02": 36.6, "2026-09-04": 36.7, "2026-09-05": 36.4})["celsius"])

    def test_a_date_without_a_temperature_ends_a_run(self):
        self.assertIsNone(line({"2026-09-01": 36.5, "2026-09-02": 36.6, "2026-09-03": None, "2026-09-04": 36.7, "2026-09-05": 36.4})["celsius"])

    def test_with_a_peak_the_mean_is_of_the_three_days_before_it_and_nothing_after_counts(self):
        before = {"2026-09-10": 36.4, "2026-09-11": 36.5, "2026-09-12": 36.6}
        expected = (36.4 + 36.5 + 36.6) / 3 + 0.3
        self.assertAlmostEqual(line(before, "2026-09-13")["celsius"], expected, places=9)
        after = dict(before, **{"2026-09-08": 35.0, "2026-09-09": 35.0, "2026-09-13": 37.5, "2026-09-14": 37.6, "2026-09-15": 37.7})
        self.assertAlmostEqual(line(after, "2026-09-13")["celsius"], expected, places=9)

    def test_with_a_peak_two_days_before_it_are_not_enough(self):
        self.assertIsNone(line({"2026-09-11": 36.5, "2026-09-12": 36.6, "2026-09-13": 37.0, "2026-09-14": 37.1}, "2026-09-13")["celsius"])

    def test_with_a_peak_the_day_just_before_it_is_needed(self):
        days = {"2026-09-07": 36.3, "2026-09-08": 36.4, "2026-09-09": 36.4, "2026-09-10": 36.5, "2026-09-11": 36.6, "2026-09-13": 37.0}
        self.assertIsNone(line(days, "2026-09-13")["celsius"])

    def test_days_follow_each_other_across_a_month_a_year_and_a_change_of_clock(self):
        for dates in (("2026-01-30", "2026-01-31", "2026-02-01"), ("2025-12-31", "2026-01-01", "2026-01-02"),
                      ("2026-03-28", "2026-03-29", "2026-03-30"), ("2026-10-24", "2026-10-25", "2026-10-26"),
                      ("2026-03-07", "2026-03-08", "2026-03-09"), ("2028-02-28", "2028-02-29", "2028-03-01")):
            self.assertEqual(line(dict(zip(dates, (36.4, 36.5, 36.6))))["shown"], 36.80, dates)
        self.assertEqual(line({"2026-02-26": 36.4, "2026-02-27": 36.5, "2026-02-28": 36.6}, "2026-03-01")["shown"], 36.80)
        self.assertEqual(line({"2026-03-27": 36.4, "2026-03-28": 36.5, "2026-03-29": 36.6}, "2026-03-30")["shown"], 36.80)

    def test_in_fahrenheit_the_line_itself_is_converted_to_one_decimal_0_54_above_the_converted_mean(self):
        temperatures = {"2026-09-01": 36.47, "2026-09-02": 36.58, "2026-09-03": 36.61}
        mean = (36.47 + 36.58 + 36.61) / 3
        r = line(temperatures, unit="F")
        self.assertEqual(r["shown"], round((mean + 0.3) * 9 / 5 + 32, 1))
        self.assertAlmostEqual(r["shown"] - (mean * 9 / 5 + 32), 0.54, delta=0.05)   # the rounding to 1 decimal, nothing more

    def test_in_celsius_the_line_is_rounded_to_two_decimals(self):
        r = line({"2026-09-01": 36.47, "2026-09-02": 36.58, "2026-09-03": 36.62})
        self.assertAlmostEqual(r["celsius"], 36.856666666, places=6)
        self.assertEqual(r["shown"], 36.86)


class ThePdf(ApiTest):
    def test_off_by_default_the_pdf_has_no_line_and_is_the_same_as_with_the_setting_false(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.2, "2026-09-03": 36.2})
        unset = pdf(a)
        self.assertEqual(chart(a)["lines"], {})
        a.post("account", {"thermalAverage": False})
        self.assertEqual(pdf(a), unset)
        self.assertEqual(chart(a)["lines"], {})

    def test_on_a_line_above_every_reading_raises_the_scale_of_the_whole_export(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.2, "2026-09-03": 36.2,
                   "2026-09-10": {"cycleFirstDay": True, "temperature": 36.1}})
        off = chart(a)
        off_pdf = pdf(a)
        a.post("account", {"thermalAverage": True})
        on = chart(a)
        self.assertEqual(on["display"]["thermal_average"], True)
        self.assertEqual(on["lines"], {"0": 36.5})
        self.assertGreater(on["scale"][1], off["scale"][1])
        self.assertGreaterEqual(on["scale"][1], 36.5)
        self.assertEqual(on["scale"][0], off["scale"][0])
        self.assertNotEqual(pdf(a), off_pdf)

    def test_on_a_line_within_the_readings_leaves_the_scale_as_it_was(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.2, "2026-09-03": 36.2, "2026-09-04": 37.0})
        off = chart(a)["scale"]
        a.post("account", {"thermalAverage": True})
        on = chart(a)
        self.assertEqual(on["lines"], {"0": 36.77})
        self.assertEqual(on["scale"], off)

    def test_the_earliest_peak_of_a_cycle_sets_its_line(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.3, "2026-09-03": 36.4,
                   "2026-09-04": {"isPeak": True, "temperature": 36.5}, "2026-09-05": 36.6, "2026-09-06": 36.7,
                   "2026-09-07": {"isPeak": True, "temperature": 36.8}})
        a.post("account", {"thermalAverage": True})
        self.assertEqual(chart(a)["lines"], {"0": 36.6})

    def test_the_days_a_pause_hides_do_not_count(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.3, "2026-09-03": 36.4,
                   "2026-09-04": {"observationPaused": True, "temperature": 36.5},
                   "2026-09-05": 37.5, "2026-09-06": 37.5, "2026-09-07": 37.5})
        a.post("account", {"thermalAverage": True})
        self.assertEqual(chart(a)["lines"], {"0": 36.7})

    def test_a_cycle_begun_before_the_export_gets_no_line_and_the_next_one_does(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.3, "2026-09-03": 36.4,
                   "2026-09-04": 36.5, "2026-09-05": 36.6,
                   "2026-09-10": {"cycleFirstDay": True, "temperature": 36.1}, "2026-09-11": 36.2, "2026-09-12": 36.3})
        a.post("account", {"thermalAverage": True})
        self.assertEqual(chart(a)["lines"], {"0": 36.8, "1": 36.5})
        self.assertEqual(chart(a, "?from=2026-09-02&to=2026-09-30")["lines"], {"1": 36.5})

    def test_in_fahrenheit_the_line_and_the_scale_are_in_fahrenheit(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.2, "2026-09-03": 36.2})
        a.post("account", {"thermalAverage": True, "temperatureUnit": "F"})
        c = chart(a)
        self.assertEqual(c["lines"], {"0": 97.7})   # (36.2 + 0.3) x 9/5 + 32 = 97.7
        self.assertGreaterEqual(c["scale"][1], 97.7)

    def test_the_pdf_with_a_line_is_made_in_every_language(self):
        a = account_of_type(1, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.3, "2026-09-03": 36.4})
        a.post("account", {"thermalAverage": True})
        for language in ("EN", "FR", "ES", "DE", "IT", "PL", "PT"):
            self.assertStatus(a.post("account", {"language": language}), 200)
            self.assertTrue(pdf(a).startswith(b"%PDF"), language)

    def test_the_fertilitycare_pdf_does_not_change(self):
        a = account_of_type(4, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "temperature": 36.2}, "2026-09-02": 36.3, "2026-09-03": 36.4, "2026-09-04": 36.5})
        off = pdf(a)
        a.post("account", {"thermalAverage": True})
        self.assertEqual(pdf(a), off)

    def test_a_method_without_temperature_has_no_curve_and_no_line(self):
        a = account_of_type(2, "2026-09-01")
        record(a, {"2026-09-01": {"cycleFirstDay": True, "stampColor": "Red"}, "2026-09-02": {"stampColor": "Green"}})
        off = pdf(a)
        a.post("account", {"thermalAverage": True})
        self.assertIsNone(chart(a)["scale"])
        self.assertEqual(pdf(a), off)
