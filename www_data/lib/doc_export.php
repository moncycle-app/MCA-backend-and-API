<?php
/* moncycle.app
**
** Copyright (C) 2021-2026 Tech 4 Fertility, aka. T4F (https://tech4fertility.org)
** SPDX-License-Identifier: AGPL-3.0-or-later
**
** This program is free software: you can redistribute it and/or modify it under
** the terms of the GNU Affero General Public License as published by the Free
** Software Foundation, either version 3 of the License, or (at your option) any
** later version. It is distributed WITHOUT ANY WARRANTY; see the licence for details.
**
** https://www.moncycle.app
** https://github.com/moncycle-app/backend-api-web-app
*/

declare(strict_types=1);

// The front door of the period exports (api/v3/export.php, script/cron.php): the days of a period, and the charts of their cycles, each on the
// chart of its own type.

require_once __DIR__ . "/data.php";
require_once __DIR__ . "/date.php";
require_once __DIR__ . "/day_format.php";
require_once __DIR__ . "/db_querie.php";
require_once __DIR__ . "/doc.php";
require_once __DIR__ . "/doc_mucus.php";
require_once __DIR__ . "/doc_fc.php";
require_once __DIR__ . "/doc_pdf.php";
require_once __DIR__ . "/nfp_format.php";
require_once __DIR__ . "/res.php";
require_once __DIR__ . "/user_account.php";

// The days of [$start_date, $end_date], oldest first, each day_format_to_json()'s with the NFP names and shapes of some fields
// (mucusNotObserved; comments and the five codified* lists of codes: one string each, the codes one after the other), isGap false, and of its cycle:
// cycleNfpMethod (the type, an nfp_method id, on every day), cycleComment (on its first day; null elsewhere). A date with no
// row between two recorded days is a gap: the same keys, empty, isGap true; gaps, and the days after the last row, never run past today. The
// period is exactly the one asked for (not widened to a cycle start, unlike the NFP export): cycleDay counts from the latest cycleFirstDay
// inside it, and is null before the first one; those days have the type of the cycle they are in, or the account's before any cycle. Three
// queries, whatever the length.
function doc_export_days($db, string $start_date, string $end_date, array $user_account): array {
	$no_user_account = intval($user_account["no_user_account"]);
	$rows = db_querie_select_day_timelines_range($db, $start_date, date_next_day($end_date), $no_user_account);
	$descriptions = data_descriptions_by_day($db, $rows, $no_user_account);
	$cycle = ["nfp_method" => intval(db_querie_select_cycle_of_date($db, $start_date, $no_user_account)["nfp_method"] ?? $user_account["nfp_method"]), "start" => null];

	$today = date('Y-m-d');
	$previous_date = null;
	$days = [];
	foreach ($rows as $row) {
		$date = $row["date_obs"];
		for ($gap = is_null($previous_date) ? $date : date_next_day($previous_date); $gap < $date && $gap <= $today; $gap = date_next_day($gap)) {
			$days[] = doc_export_gap($gap, $cycle);
		}
		if (!is_null($row["no_cycle"])) $cycle = ["nfp_method" => intval($row["cycle_nfp_method"]), "start" => $date];
		$days[] = doc_export_day(data_day($row, $cycle["start"], $descriptions[$row["no_day"]] ?? []), $cycle["nfp_method"], $row);
		$previous_date = $date;
	}
	// the days after the last one recorded, up to the end of the period or today: still to fill in
	if (!is_null($previous_date)) {
		for ($gap = date_next_day($previous_date); $gap <= $end_date && $gap <= $today; $gap = date_next_day($gap)) {
			$days[] = doc_export_gap($gap, $cycle);
		}
	}
	return $days;
}

// A date with no row, in the cycle $cycle (["nfp_method", "start"]).
function doc_export_gap(string $date, array $cycle): array {
	return array_merge(doc_export_day(data_day(["date_obs" => $date], $cycle["start"]), $cycle["nfp_method"]), ["isGap" => true]);
}

// The rows an export read (its gaps are none), for its log.
function doc_export_rows_read(array $days): int {
	return count(array_filter($days, fn($day) => empty($day["isGap"])));
}

// $nfp_method: the type of its cycle. $row: the day's row, whose cycle_comment is the comment of the cycle it starts.
function doc_export_day(array $day, int $nfp_method, array $row = []): array {
	$day = day_format_to_json($day);
	$day["cycleNfpMethod"] = $nfp_method;
	$day["cycleComment"] = $row["cycle_comment"] ?? null;
	$day["mucusNotObserved"] = $day["dayNotObserved"];
	$day["comments"] = $day["comment"];
	$day["codifiedBleedingObservation"] = nfp_format_bleeding_note($day) ?: null;
	foreach (["codifiedMucusSensation", "codifiedMucusObservation", "codifiedNumberObservations", "codifiedPainObservations"] as $field) {
		$codes = nfp_format_join_codes($day[$field]);
		$day[$field] = $codes !== '' ? $codes : null;   // "0" (dry) is a code, not an empty value
	}
	unset($day["dayNotObserved"], $day["comment"], $day["codifiedBleedingBrown"], $day["lastWriteClientUtc"], $day["lastWriteDb"], $day["revision"]);   // sync metadata, not content
	$day["isGap"] = false;
	return $day;
}

// The PDF of doc_export_days(): each run of consecutive cycles of one type is drawn on the chart of that type, in its pages (the cervical
// mucus chart, A4 portrait; the FertilityCare grid, A3 landscape), one run after the other in one file. An export of one type is the chart of
// that type alone. $language: the account's, the words of the charts. $display: user_setting_display() of the account, the order of day and
// month, the temperature unit and the thermal average line it chose. The mucus chart gets the days in Celsius, as the line is computed in
// Celsius.
function doc_export_pdf(array $days, string $name, string $language, array $display, bool $anonymous = false): DocPdf {
	if ($anonymous) $name = doc_get_initials($name) . " " . res_t("pdf", $language, "anonymous");
	$title = res_t("pdf", $language, "title", ["date" => date_compact(new DateTime($days[0]["date"]), res_words("pdf", $language), $display["date_order"], false)]);

	$pdf = null;
	foreach (doc_export_runs($days) as [$nfp_method, $run]) {
		$fertility_care = user_account_method_name($nfp_method) === NFP_METHOD_FERTILITY_CARE;
		[$orientation, $size] = $fertility_care ? DOC_FC_PAGE : DOC_MUCUS_PAGE;
		if (is_null($pdf)) $pdf = new DocPdf($orientation, $size, $title, $name);
		else $pdf->UseFormat($orientation, $size);

		if ($fertility_care) doc_fc_pages($pdf, doc_temperature_unit($run, $display["temperature_unit"]), $nfp_method, $name, $language, $anonymous, $display["date_order"]);
		else doc_mucus_pages($pdf, $run, $nfp_method, $name, $language, $anonymous, $display["date_order"], $display["temperature_unit"], $display["thermal_average"]);
	}
	return $pdf;
}

// The days cut into runs of consecutive days of one type (cycleNfpMethod): [[nfp_method, days], ...]. A run starts at a cycle's first day (or
// the first day of the export): a type changes with its cycle only.
function doc_export_runs(array $days): array {
	$runs = [];
	foreach ($days as $day) {
		$last = count($runs) - 1;
		if ($last >= 0 && $runs[$last][0] === $day["cycleNfpMethod"]) $runs[$last][1][] = $day;
		else $runs[] = [$day["cycleNfpMethod"], [$day]];
	}
	return $runs;
}

