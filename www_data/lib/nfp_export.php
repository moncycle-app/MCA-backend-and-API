<?php
/* Laetitia
**
** Copyright (C) 2021-2026 Tech 4 Fertility, aka. T4F (https://tech4fertility.org)
** SPDX-License-Identifier: AGPL-3.0-or-later
**
** This program is free software: you can redistribute it and/or modify it under
** the terms of the GNU Affero General Public License as published by the Free
** Software Foundation, either version 3 of the License, or (at your option) any
** later version. It is distributed WITHOUT ANY WARRANTY; see the licence for details.
**
** https://get.laetitia.app
** https://github.com/moncycle-app/backend-api-web-app
*/

declare(strict_types=1);

// The NFP export: an account's days as an NFP file, to move to another app. The day is the JSON day of lib/day_format.php with the few
// fields the format names differently; the way back is lib/nfp_import.php, and a file this app exports must always import.

require_once __DIR__ . "/cycle.php";
require_once __DIR__ . "/data.php";
require_once __DIR__ . "/date.php";
require_once __DIR__ . "/day_format.php";
require_once __DIR__ . "/db_querie.php";
require_once __DIR__ . "/nfp_format.php";

// One JSON day as an NFP day, with only what the format defines and nothing empty ([] is a day with nothing, "{}" in the file). Every
// stored value is written whatever the cycle's method: dropping data from a portability file is worse than a field a receiving app
// does not expect, and the format allows custom values there.
function nfp_export_day(array $day): array {
	$nfp = [];

	// The descriptions with no type (freeOther) have no field in the format: they ride in "comments" after the day's own, joined with
	// ", ". The import joins the entries into the one comment of the day and refuses it past DAY_LIMIT_COMMENT_CHARS, so a name that does
	// not fit is left out.
	$comment = day_format_clean_text((string) ($day['comment'] ?? ''));
	$room = DAY_LIMIT_COMMENT_CHARS - ($comment !== '' ? mb_strlen($comment) + 1 : 0);
	$other = '';
	foreach ($day['freeOther'] ?? [] as $name) {
		$name = day_format_clean_text($name);
		$joined = $other === '' ? $name : $other . ', ' . $name;
		if ($name !== '' && mb_strlen($joined) <= $room) $other = $joined;
	}
	$comments = array_values(array_filter([$comment, $other], fn($entry) => $entry !== ''));
	if (!empty($comments)) $nfp['comments'] = $comments;

	if (!empty($day['dayNotObserved'])) $nfp['mucusNotObserved'] = true;
	if (day_format_filled($day, 'stampColor')) $nfp['stampColor'] = $day['stampColor'];
	if (!empty($day['stampBaby'])) $nfp['stampBaby'] = true;
	$notes = [
		'codifiedBleedingObservation' => nfp_format_bleeding_note($day),
		'codifiedMucusSensation' => nfp_format_join_codes($day['codifiedMucusSensation'] ?? []),
		'codifiedMucusObservation' => nfp_format_join_codes($day['codifiedMucusObservation'] ?? []),
		'codifiedNumberObservations' => nfp_format_join_codes($day['codifiedNumberObservations'] ?? []),
		'codifiedPainObservations' => nfp_format_join_codes($day['codifiedPainObservations'] ?? []),
		'codifiedArrow' => $day['codifiedArrow'] ?? null,
	];
	foreach ($notes as $field => $note) {
		if (day_format_filled($notes, $field)) $nfp[$field] = $note;
	}
	foreach (['freeMucusSensation', 'freeMucusObservation'] as $field) {
		if (!empty($day[$field]) && is_array($day[$field])) $nfp[$field] = array_values($day[$field]);
	}
	if (!empty($day['temperature'])) {   // 0 is "none recorded"
		$nfp['temperature'] = round(floatval($day['temperature']), 2);
		if (day_format_filled($day, 'temperatureTime')) $nfp['temperatureTime'] = $day['temperatureTime'];
	}
	if (!empty($day['isPeak'])) $nfp['isPeak'] = true;
	if (!empty($day['observationPaused'])) $nfp['codifiedEvents'] = [NFP_EVENT_OBSERVATION_PAUSED];
	if (!empty($day['sexUnion'])) $nfp['sexUnion'] = 'Union';   // the app records whether there was one, not which kind
	if (!empty($day['counterStart'])) $nfp['counterStart'] = intval($day['counterStart']);
	return $nfp;
}

// One cycle of the file. $cycle: its "method" (the format's name of its type: the temperature flag has no place in the format) and
// "comment" (null: none, left out). A pause of the observations among its days ends it, which the format says with its end-of-cycle reason.
function nfp_export_cycle(array $cycle, string $start_date, array $days, bool $paused): array {
	$file_cycle = ["method" => $cycle["method"], "cycleStartDate" => $start_date];
	if (!is_null($cycle["comment"])) $file_cycle["comment"] = $cycle["comment"];
	if ($paused) $file_cycle["endOfCycleFollowUp"] = NFP_END_OF_CYCLE_PAUSED;
	return $file_cycle + ["days" => $days];
}

// What nfp_export_cycle() writes of the cycle a row starts (its cycle_* columns).
function nfp_export_cycle_of_row(array $row): array {
	return ["method" => cycle_method_name(intval($row["cycle_nfp_method"])), "comment" => $row["cycle_comment"]];
}

// The cycles of a period, split at each cycle's first day, each with its own type and comment; the days before the account's first
// cycle are one cycle of its method (cycle_type_at()). The period is widened back to the first day of the cycle $start_date is in, so that
// no cycle is cut in half, and never runs past today. Four queries. $rows_read: the day rows read (a gap is none).
// $to_fill_not_observed: a day left to fill in, one the file would write as "{}" (no row, or a row that holds nothing), is written as a
// day not observed. Never after a pause: those days are in no cycle, nothing was to be entered on them.
function nfp_export_cycles($db, string $start_date, string $end_date, array $user_account, bool $to_fill_not_observed, ?int &$rows_read = null): array {
	$no_user_account = intval($user_account["no_user_account"]);
	$cycle = ["method" => cycle_method_name(cycle_type_at(db_querie_select_cycles($db, $no_user_account), $start_date)), "comment" => null];
	$cycle_start_date = db_querie_select_cycle_of_date($db, $start_date, $no_user_account)["start_date"] ?? null;

	$rows = db_querie_select_day_timelines_range($db, $cycle_start_date ?? $start_date, date_next_day($end_date), $no_user_account);
	// no cycle starts before the period: it begins at its first day, not at the date asked, or the file opens on a run of empty days
	if (is_null($cycle_start_date)) $cycle_start_date = $rows[0]["date_obs"] ?? $start_date;
	$descriptions = data_descriptions_by_day($db, $rows, $no_user_account);
	$rows = array_column($rows, null, 'date_obs');
	$rows_read = count($rows);

	$cycles = [];
	$current_start = $cycle_start_date;
	$current_days = [];
	$current_paused = false;
	$last_date = min($end_date, date('Y-m-d'));
	for ($date = $cycle_start_date; $date <= $last_date; $date = date_next_day($date)) {
		$row = $rows[$date] ?? null;
		if (!is_null($row["no_cycle"] ?? null)) {
			if ($date !== $current_start) {
				$cycles[] = nfp_export_cycle($cycle, $current_start, $current_days, $current_paused);
				[$current_start, $current_days, $current_paused] = [$date, [], false];
			}
			$cycle = nfp_export_cycle_of_row($row);
		}
		if (!empty($row["observation_paused"])) $current_paused = true;
		$nfp_day = is_null($row) ? [] : nfp_export_day(day_format_to_json(data_day($row, null, $descriptions[$row["no_day"]] ?? [])));
		if (empty($nfp_day) && $to_fill_not_observed && !$current_paused) $nfp_day = ['mucusNotObserved' => true];
		$current_days[] = empty($nfp_day) ? new stdClass() : $nfp_day;
	}
	$cycles[] = nfp_export_cycle($cycle, $current_start, $current_days, $current_paused);
	return $cycles;
}

// The whole file. $anonymous leaves out what identifies the account (to share with a practitioner); the data is the same.
// $to_fill_not_observed: nfp_export_cycles().
function nfp_export_file($db, string $start_date, string $end_date, array $user_account, bool $anonymous, bool $to_fill_not_observed, ?int &$rows_read = null): array {
	$file = [
		"schemaVersion" => NFP_SCHEMA_VERSION,
		"fileInformation" => ["sourceApp" => APP_NAME, "sourceAppVersion" => (string) APP_VERSION, "fileCreationTimestamp" => date('c')],
	];
	if (!$anonymous) {
		// no birthDate: the account holds a birth year, and the format wants a full date
		$user = ["identifier" => strval($user_account["no_user_account"])];
		if (!empty($user_account["name_user_account"])) $user["firstName"] = $user_account["name_user_account"];
		if (!empty($user_account["login_email"])) $user["email"] = $user_account["login_email"];
		$file["userInformation"] = $user;
	}
	// the method followed today: the one of today's cycle
	$cycles = db_querie_select_cycles($db, intval($user_account["no_user_account"]));
	$file["userMethodPreferences"] = ["preferredMethod" => cycle_method_name(cycle_type_at($cycles, date('Y-m-d')))];
	$file["cycles"] = nfp_export_cycles($db, $start_date, $end_date, $user_account, $to_fill_not_observed, $rows_read);
	return $file;
}

function nfp_export_json($db, string $start_date, string $end_date, array $user_account, bool $anonymous, bool $to_fill_not_observed, ?int &$rows_read = null): string {
	$file = nfp_export_file($db, $start_date, $end_date, $user_account, $anonymous, $to_fill_not_observed, $rows_read);
	return json_encode($file, NFP_JSON_FLAGS);
}
