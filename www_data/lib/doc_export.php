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

// The front door of the period exports (api/v3/export.php, script/cron.php): the days of a period, and the chart of a method.

require_once __DIR__ . "/data.php";
require_once __DIR__ . "/date.php";
require_once __DIR__ . "/day_format.php";
require_once __DIR__ . "/db_querie.php";
require_once __DIR__ . "/doc.php";
require_once __DIR__ . "/doc_mucus.php";
require_once __DIR__ . "/doc_fc.php";
require_once __DIR__ . "/nfp_format.php";
require_once __DIR__ . "/user_account.php";

// The days of [$start_date, $end_date], oldest first, each day_format_to_json()'s with the NFP names and shapes of four fields
// (mucusNotObserved; comments, codifiedBleedingObservation and codifiedMucusObservation: one string each) and isGap false. A date with no row between two recorded days is a gap: the same keys, empty, isGap true;
// gaps, and the days after the last row, never run past today. The period is exactly the one asked for (not widened to a cycle start, unlike the NFP export): cycleDay
// counts from the latest cycleFirstDay inside it, and is null before the first one. Two queries, whatever the length.
function doc_export_days($db, string $start_date, string $end_date, array $user_account): array {
	$no_user_account = intval($user_account["no_user_account"]);
	$rows = db_querie_select_day_timelines_range($db, $start_date, date_next_day($end_date), $no_user_account);
	$descriptions = data_descriptions_by_day($db, $rows, $no_user_account);

	$today = date('Y-m-d');
	$cycle_start = null;
	$previous_date = null;
	$days = [];
	foreach ($rows as $row) {
		$date = $row["date_obs"];
		for ($gap = is_null($previous_date) ? $date : date_next_day($previous_date); $gap < $date && $gap <= $today; $gap = date_next_day($gap)) {
			$days[] = array_merge(doc_export_day(data_day(["date_obs" => $gap], $cycle_start)), ["isGap" => true]);
		}
		if (!empty($row["cycle_1st_day"])) $cycle_start = $date;
		$days[] = doc_export_day(data_day($row, $cycle_start, $descriptions[$row["no_day"]] ?? []));
		$previous_date = $date;
	}
	// the days after the last one recorded, up to the end of the period or today: still to fill in
	if (!is_null($previous_date)) {
		for ($gap = date_next_day($previous_date); $gap <= $end_date && $gap <= $today; $gap = date_next_day($gap)) {
			$days[] = array_merge(doc_export_day(data_day(["date_obs" => $gap], $cycle_start)), ["isGap" => true]);
		}
	}
	return $days;
}

// The rows an export read (its gaps are none), for its log.
function doc_export_rows_read(array $days): int {
	return count(array_filter($days, fn($day) => empty($day["isGap"])));
}

function doc_export_day(array $day): array {
	$day = day_format_to_json($day);
	$day["mucusNotObserved"] = $day["dayNotObserved"];
	$day["comments"] = $day["comment"];
	$day["codifiedBleedingObservation"] = nfp_format_bleeding_note($day) ?: null;
	$day["codifiedMucusObservation"] = implode('', $day["codifiedMucusObservation"]) ?: null;
	unset($day["dayNotObserved"], $day["comment"], $day["codifiedBleedingBrown"], $day["lastWriteClientUtc"], $day["lastWriteDb"], $day["revision"]);   // sync metadata, not content
	$day["isGap"] = false;
	return $day;
}

// $language: the account's, the words of the chart. $display: user_setting_display() of the account, the order of day and month, the
// temperature unit and the thermal average line it chose. The mucus chart gets the days in Celsius, as the line is computed in Celsius.
function doc_export_pdf(array $days, int $nfp_method, string $name, string $language, array $display, bool $anonymous = false): DocPdf {
	if (user_account_method_name($nfp_method) === NFP_METHOD_FERTILITY_CARE) {
		return doc_fc_pdf(doc_temperature_unit($days, $display["temperature_unit"]), $nfp_method, $name, $language, $anonymous, $display["date_order"]);
	}
	return doc_mucus_pdf($days, $nfp_method, $name, $language, $anonymous, $display["date_order"], $display["temperature_unit"], $display["thermal_average"]);
}

