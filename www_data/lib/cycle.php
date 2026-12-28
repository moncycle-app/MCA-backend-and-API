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

// The cycles: a row of `cycle` on the day_timeline row of its first day, with a type (an nfp_method id, NFP_METHOD_BY_ID) and a comment.
// A cycle runs to the day before the next one; it is finished when a later one exists or one of its days is paused, and the current one
// otherwise (at most one: the latest, unpaused). The type is the cycle's alone, the account has none: a new cycle takes the one its first
// day had (cycle_type_at()) unless another is asked, and the type of any cycle can be changed. Every write of a cycle takes the account's
// lock first, as a day's, and a cycle made, moved or deleted stamps its first day(s), whose cycleFirstDay changed (lib/data.php sends the
// days after them with the sync). The days (lib/data.php) call the functions of the last section when a day starts or stops starting a cycle.

require_once __DIR__ . "/date.php";
require_once __DIR__ . "/db_ops.php";
require_once __DIR__ . "/db_querie.php";
require_once __DIR__ . "/http.php";
require_once __DIR__ . "/input.php";
require_once __DIR__ . "/log.php";

// nfp_method: one 1-4 int in the DB, a method name and a temperature flag everywhere else (NFP_METHOD_BY_ID).

function cycle_method_name(int $nfp_method): string {
	return NFP_METHOD_BY_ID[$nfp_method][0] ?? NFP_METHOD_CERVICAL_MUCUS;
}

function cycle_tracks_temperature(int $nfp_method): bool {
	return NFP_METHOD_BY_ID[$nfp_method][1] ?? false;
}

// The type (an nfp_method id) of $date among $cycles (db_querie_select_cycles(), latest first): its cycle's; before the first cycle, the
// first one's; with no cycle, CYCLE_DEFAULT_NFP_METHOD. So a cycle made on $date takes the one of the cycle it splits or follows.
function cycle_type_at(array $cycles, string $date): int {
	foreach ($cycles as $cycle) {
		if ($cycle["start_date"] <= $date) return intval($cycle["nfp_method"]);
	}
	return empty($cycles) ? CYCLE_DEFAULT_NFP_METHOD : intval($cycles[count($cycles) - 1]["nfp_method"]);
}

// The "method" and "temperatureTracking" of a body of /cycle as cycle_save() takes them ("method", "temperature"); one not sent is not
// set. A value this app does not record is an issue.
function cycle_type_from_body(array $body, array &$issues): array {
	$changes = [];
	if (array_key_exists("method", $body)) {
		if (!is_string($body["method"])) input_wrong_type($issues, "method", $body["method"], "a string (" . implode(" or ", NFP_METHODS_NATIVE) . ")");
		elseif (!in_array($body["method"], NFP_METHODS_NATIVE, true)) $issues[] = input_issue("method", "invalid_value", "'method' must be " . implode(" or ", NFP_METHODS_NATIVE) . ".");
		else $changes["method"] = $body["method"];
	}
	$temperature = input_bool_field($body, "temperatureTracking", $issues);
	if (!is_null($temperature)) $changes["temperature"] = $temperature;
	return $changes;
}

// A cycle (a row of db_querie_select_cycles()) as the API shows it. An empty comment is stored null, and shown so.
function cycle_to_json(array $row, bool $finished): array {
	[$method, $temperature_tracking] = NFP_METHOD_BY_ID[intval($row["nfp_method"])] ?? [NFP_METHOD_CERVICAL_MUCUS, false];
	return [
		"id" => intval($row["no_cycle"]),
		"startDate" => $row["start_date"],
		"comment" => $row["comment"] ?? null,
		"method" => $method,
		"temperatureTracking" => $temperature_tracking,
		"finished" => $finished,
		"revision" => intval($row["revision"]),
		"lastWriteClientUtc" => http_iso8601($row["last_write_client_UTC"] ?? null),
		"lastWriteDb" => http_iso8601($row["last_write_db"] ?? null),
	];
}

// Which cycles are finished, no_cycle => bool. $cycles: db_querie_select_cycles(), latest first; $paused_dates: the account's paused days.
// A cycle is finished when a later one exists, or when one of its days (from its first to the day before the next) is paused.
function cycle_finished_ids(array $cycles, array $paused_dates): array {
	$finished = [];
	$next_start = null;
	foreach ($cycles as $cycle) {
		$start = $cycle["start_date"];
		$paused = !empty(array_filter($paused_dates, fn($date) => $date >= $start && (is_null($next_start) || $date < $next_start)));
		$finished[intval($cycle["no_cycle"])] = !is_null($next_start) || $paused;
		$next_start = $start;
	}
	return $finished;
}

// The cycles as the API lists them (GET /api/v3/cycle, the sync), latest first, from rows already read.
function cycle_list_json(array $cycles, array $paused_dates): array {
	$finished = cycle_finished_ids($cycles, $paused_dates);
	return array_map(fn($cycle) => cycle_to_json($cycle, $finished[intval($cycle["no_cycle"])]), $cycles);
}

function cycle_list($db, int $no_user_account): array {
	return cycle_list_json(db_querie_select_cycles($db, $no_user_account), db_querie_select_observation_paused_dates($db, $no_user_account));
}

// One cycle as GET /api/v3/cycle/{id} shows it, null when the account has none of this id. Whether it is finished depends on the cycles after
// it: they are read with it (a handful a year).
function cycle_get($db, int $no_user_account, int $no_cycle): ?array {
	foreach (cycle_list($db, $no_user_account) as $cycle) {
		if ($cycle["id"] === $no_cycle) return $cycle;
	}
	return null;
}

// Inside a write's transaction: the account held, then the cycle ("cycle", null when the account has none of this id) and whether the write is
// refused ("refused": null, "not_found", "stale_write" or "revision_mismatch"), as data_day_for_write() for a day:
// - with $if_match (input_if_match()), the revision decides: another one is a revision_mismatch, answered with the cycle as it is ("current",
//   read under the lock); a match skips the clocks;
// - without it, the clocks (date_write_is_stale()): a write made before the cycle's last one is stale.
function cycle_for_write($db, int $no_user_account, int $no_cycle, string $last_write_client_UTC, int|string|null $if_match): array {
	db_querie_select_user_account_for_update($db, $no_user_account);
	$cycle = db_querie_select_cycle_by_id($db, $no_cycle, $no_user_account);
	if (is_null($cycle)) return ["cycle" => null, "refused" => "not_found"];

	if (!is_null($if_match)) {
		$revision = intval($cycle["revision"]);
		if (input_if_match_holds($if_match, $revision)) return ["cycle" => $cycle, "refused" => null];
		log_event("data.cycle_revision_mismatch", ["ifm" => $if_match, "crv" => $revision]);
		return ["cycle" => $cycle, "refused" => "revision_mismatch", "current" => cycle_get($db, $no_user_account, $no_cycle)];
	}
	return ["cycle" => $cycle, "refused" => date_write_is_stale($cycle["last_write_client_UTC"], $cycle["last_write_db"], $last_write_client_UTC) ? "stale_write" : null];
}

// The no_day of the row a cycle starts on, at $date ($day: its row, or null when the date has none). A date with no row gets an empty day,
// written as a POST /api/v3/day of an empty day would; a row is stamped. Either way its cycleFirstDay changes. Under the account's lock.
function cycle_first_day_row($db, int $no_user_account, string $date, ?array $day, string $last_write_client_UTC): int {
	if (!is_null($day)) {
		db_querie_update_day_timeline_touch($db, $no_user_account, intval($day["no_day"]));
		return intval($day["no_day"]);
	}
	$no_day = intval(db_querie_insert_day_timeline($db, $date, $no_user_account));
	db_querie_update_day_timeline($db, $date, $no_user_account, $last_write_client_UTC);
	return $no_day;
}

// Creates a cycle ($no_cycle null; on $changes["start_date"]) or changes one (partial: only what $changes holds). $changes: "start_date"
// (a move keeps the id, the comment and the type), "comment" (cleaned; null empties it), "method" and / or "temperature" (the type asked;
// the part not sent is the cycle's, or for a new one what its first day had, cycle_type_at()).
// On the condition of $if_match, as a day. Every check is made before anything is written. Answers ["outcome" => "created" | "updated" |
// "not_found" | "stale_write" | "revision_mismatch" | "cycle_exists", "id" => the cycle (for cycle_exists: the one that starts on that
// date), "current" => the cycle as it is, for a revision_mismatch].
function cycle_save($db, int $no_user_account, ?int $no_cycle, array $changes, string $last_write_client_UTC, int|string|null $if_match = null): array {
	if (!is_null($no_cycle)) log_context(["cyc" => $no_cycle]);
	$saved = db_ops_transaction($db, function () use ($db, $no_user_account, $no_cycle, $changes, $last_write_client_UTC, $if_match) {
		if (is_null($no_cycle)) {
			db_querie_select_user_account_for_update($db, $no_user_account);
			$cycle = null;
		}
		else {
			$for_write = cycle_for_write($db, $no_user_account, $no_cycle, $last_write_client_UTC, $if_match);
			if (!is_null($for_write["refused"])) return ["outcome" => $for_write["refused"], "current" => $for_write["current"] ?? null];
			$cycle = $for_write["cycle"];
		}

		// the day it starts on: it must start no other cycle
		$start_date = $changes["start_date"] ?? $cycle["start_date"];
		$moves = !is_null($cycle) && $start_date !== $cycle["start_date"];
		$day = null;
		if (is_null($cycle) || $moves) {
			$day = db_querie_select_day_timeline($db, $start_date, $no_user_account);
			if (!is_null($day["no_cycle"] ?? null)) return ["outcome" => "cycle_exists", "id" => intval($day["no_cycle"])];
		}

		// the type: the cycle's, or for a new one the one its first day had; what is asked replaces it, finished cycle or not
		$nfp_method = is_null($cycle) ? cycle_type_at(db_querie_select_cycles($db, $no_user_account), $start_date) : intval($cycle["nfp_method"]);
		if (isset($changes["method"]) || isset($changes["temperature"])) {
			$asked = array_search([$changes["method"] ?? cycle_method_name($nfp_method), $changes["temperature"] ?? cycle_tracks_temperature($nfp_method)], NFP_METHOD_BY_ID, true);
			if ($asked !== false) $nfp_method = $asked;
		}

		$comment = array_key_exists("comment", $changes) ? $changes["comment"] : ($cycle["comment"] ?? null);

		if (is_null($cycle)) {
			$no_day = cycle_first_day_row($db, $no_user_account, $start_date, $day, $last_write_client_UTC);
			$no_cycle = db_querie_insert_cycle($db, $no_user_account, $no_day, $nfp_method, $comment, $last_write_client_UTC);
			log_context(["cyc" => $no_cycle, "day" => $no_day]);
			return ["outcome" => "created", "id" => $no_cycle, "nfp" => $nfp_method];
		}

		$no_day = intval($cycle["no_day"]);
		if ($moves) {
			db_querie_update_day_timeline_touch($db, $no_user_account, $no_day);   // the day it no longer starts on
			$no_day = cycle_first_day_row($db, $no_user_account, $start_date, $day, $last_write_client_UTC);
		}
		log_context(["day" => $no_day]);
		db_querie_update_cycle($db, $no_user_account, $no_cycle, $no_day, $nfp_method, $comment, $last_write_client_UTC);
		return ["outcome" => "updated", "id" => $no_cycle, "moved" => $moves, "nfp" => $nfp_method !== intval($cycle["nfp_method"]) ? $nfp_method : null];
	});

	if (in_array($saved["outcome"], ["created", "updated"], true)) {
		log_event("data.cycle_saved", ["new" => $saved["outcome"] === "created", "mov" => ($saved["moved"] ?? false) ?: null, "nfp" => $saved["nfp"]]);
	}
	return $saved;
}

// Deletes a cycle (not its day: the day is stamped, it no longer starts a cycle), whatever it holds. On the condition of $if_match, as a day.
// Answers ["outcome" => "deleted" | "not_found" | "stale_write" | "revision_mismatch", "current" => for a revision_mismatch].
function cycle_delete($db, int $no_user_account, int $no_cycle, string $last_write_client_UTC, int|string|null $if_match = null): array {
	log_context(["cyc" => $no_cycle]);
	$deleted = db_ops_transaction($db, function () use ($db, $no_user_account, $no_cycle, $last_write_client_UTC, $if_match) {
		$for_write = cycle_for_write($db, $no_user_account, $no_cycle, $last_write_client_UTC, $if_match);
		if (!is_null($for_write["refused"])) return ["outcome" => $for_write["refused"], "current" => $for_write["current"] ?? null];

		$no_day = intval($for_write["cycle"]["no_day"]);
		log_context(["day" => $no_day]);
		db_querie_update_day_timeline_touch($db, $no_user_account, $no_day);
		db_querie_delete_cycle($db, $no_user_account, $no_cycle);
		return ["outcome" => "deleted"];
	});

	if ($deleted["outcome"] === "deleted") log_event("data.cycle_deleted");
	return $deleted;
}

// A cycle as a day, the NFP import and the account see it: inside their transactions, under the account's lock.

// A write of a day that would stop it starting a cycle that holds a comment is refused ($day: the stored row, with no_cycle, or
// null; $first_day: does the day still start one after the write). Answers null, or ["outcome" => "cycle_has_content", "current" => the
// cycle as GET /api/v3/cycle/{id} shows it]: such a cycle is deleted by DELETE /api/v3/cycle/{id} only.
function cycle_day_refusal($db, int $no_user_account, ?array $day, bool $first_day): ?array {
	$no_cycle = $day["no_cycle"] ?? null;
	if ($first_day || is_null($no_cycle)) return null;
	$cycle = db_querie_select_cycle_by_id($db, intval($no_cycle), $no_user_account);
	if (is_null($cycle) || is_null($cycle["comment"])) return null;

	log_context(["cyc" => intval($no_cycle)]);
	log_event("data.cycle_has_content");
	return ["outcome" => "cycle_has_content", "current" => cycle_get($db, $no_user_account, intval($no_cycle))];
}

// The cycle the day $no_day, dated $date, starts once it is written ($no_cycle: the one it started before, null for none). $wanted null:
// none, so one is deleted, whatever it holds (the caller refused a write of a day that would delete one with content, when it must:
// cycle_day_refusal()). Otherwise the day starts one: made with $wanted's "nfp_method" (the type the date had when it has none,
// cycle_type_at()) and "comment", or kept as it is, or with $overwrite (the NFP import) given these. Answers what changed, for
// cycle_log(): ["event" => null | "saved" | "deleted", "id", "new", "nfp"].
function cycle_follow_day($db, int $no_user_account, int $no_day, string $date, ?int $no_cycle, ?array $wanted, bool $overwrite, string $last_write_client_UTC): array {
	if (is_null($wanted)) {
		if (is_null($no_cycle)) return ["event" => null];
		db_querie_delete_cycle($db, $no_user_account, $no_cycle);
		return ["event" => "deleted", "id" => $no_cycle];
	}

	if (is_null($no_cycle)) {
		$nfp_method = $wanted["nfp_method"] ?? cycle_type_at(db_querie_select_cycles($db, $no_user_account), $date);
		// $no_day: the day the caller has just written, of this account, in this transaction
		$id = db_querie_insert_cycle($db, $no_user_account, $no_day, $nfp_method, $wanted["comment"] ?? null, $last_write_client_UTC);
		return ["event" => "saved", "id" => $id, "new" => true, "nfp" => $nfp_method];
	}
	if (!$overwrite) return ["event" => null];

	$cycle = db_querie_select_cycle_by_id($db, $no_cycle, $no_user_account);
	$nfp_method = $wanted["nfp_method"] ?? intval($cycle["nfp_method"]);
	db_querie_update_cycle($db, $no_user_account, $no_cycle, $no_day, $nfp_method, $wanted["comment"] ?? null, $last_write_client_UTC);
	return ["event" => "saved", "id" => $no_cycle, "new" => false, "nfp" => $nfp_method !== intval($cycle["nfp_method"]) ? $nfp_method : null];
}

// The log line of what cycle_follow_day() did, once its transaction has committed.
function cycle_log(array $change): void {
	if (is_null($change["event"])) return;
	log_context(["cyc" => $change["id"]]);
	if ($change["event"] === "deleted") log_event("data.cycle_deleted");
	else log_event("data.cycle_saved", ["new" => $change["new"], "nfp" => $change["nfp"]]);
}

