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

require_once __DIR__ . "/../../config.php";
require_once __DIR__ . "/../../lib/api.php";
require_once __DIR__ . "/../../lib/cycle.php";
require_once __DIR__ . "/../../lib/data.php";
require_once __DIR__ . "/../../lib/date.php";
require_once __DIR__ . "/../../lib/day_format.php";
require_once __DIR__ . "/../../lib/input.php";
require_once __DIR__ . "/../../lib/user_account.php";

[$db, $user_account] = api_start();
$no_user_account = intval($user_account["no_user_account"]);

// /cycle lists and creates; /cycle/{id} is one cycle: read, changed (partial), deleted
$path = input_path();
input_exit_unless_path_fits($path, 1);
$method = http_method();
$allowed = $path === [] ? ["GET", "POST"] : ["GET", "POST", "DELETE"];
if (!in_array($method, $allowed, true)) http_exit_method_not_allowed($allowed);

$issues = [];
$id = $path === [] ? null : input_path_id($path[0], $issues);
if (!is_null($id)) log_context(["cyc" => $id]);

// LISTING ALL CYCLES, the latest first
if ($method === "GET" && $path === []) {
	input_exit_unless_none($issues);

	$cycles = cycle_list($db, $no_user_account);
	log_note(["n" => count($cycles)]);
	http_data(200, $cycles);
}

// READING ONE CYCLE
elseif ($method === "GET") {
	input_exit_unless_none($issues);

	$cycle = cycle_get($db, $no_user_account, $id);
	if (is_null($cycle)) http_error(404, "not_found", "No cycle of this account has this id.");
	log_note(["n" => 1]);
	http_etag($cycle["revision"]);
	http_data(200, $cycle);
}

// DELETION OF A CYCLE: its first day stays, and no longer starts a cycle
elseif ($method === "DELETE") {
	$query = input_query(["lastWriteClientUtc"], $issues);
	input_check_no_body($issues);
	$last_write_client_UTC = input_last_write($query, $issues, "query.");
	$if_match = input_if_match($issues, "GET /cycle/{id}");
	input_exit_if_issues($issues);

	data_reactivate_account($db, $user_account);

	$deleted = cycle_delete($db, $no_user_account, $id, $last_write_client_UTC, $if_match);
	if ($deleted["outcome"] === "not_found") http_error(404, "not_found", "No cycle of this account has this id.");
	if ($deleted["outcome"] === "revision_mismatch") {
		http_error(412, "revision_mismatch", "This cycle is no longer the version named by If-Match: it was not deleted. details.current is the cycle as it is now.", ["current" => $deleted["current"]]);
	}
	if ($deleted["outcome"] === "stale_write") http_error(409, "stale_write", "This cycle was written more recently than this deletion: it was not deleted.");

	http_no_content();
}

// CREATION (POST /cycle) OR CHANGE (POST /cycle/{id}, partial: what is not sent is kept; null is not sent, "" empties a text)
else {
	input_query([], $issues);
	$creates = $path === [];
	$known = $creates ? ["startDate", "title", "comment", "lastWriteClientUtc"] : ["startDate", "title", "comment", "method", "temperatureTracking", "lastWriteClientUtc"];
	$body = input_body($known, $issues, [], ["id", "finished", "revision", "lastWriteDb"]);

	$changes = [];
	if ($creates) input_require($body, "startDate", $issues);
	if (array_key_exists("startDate", $body)) {
		$start_date = is_string($body["startDate"]) ? date_parse_ymd($body["startDate"]) : null;
		if (is_null($start_date)) $issues[] = input_issue("startDate", "invalid_date", "'startDate' must be a real date in YYYY-MM-DD format.");
		else $changes["start_date"] = $start_date;
	}
	foreach (["title" => CYCLE_LIMIT_TITLE_CHARS, "comment" => CYCLE_LIMIT_COMMENT_CHARS] as $field => $max_chars) {
		$text = day_format_body_text($body, $field, $max_chars, $issues);
		if (!is_null($text)) $changes[$field] = $text === "" ? null : $text;
	}
	// the same values and issues as POST /account; the part of the type not sent is the cycle's own
	if ((array_key_exists("method", $body) || array_key_exists("temperatureTracking", $body)) && !is_null(user_account_method_id_from_json($body, $issues))) {
		if (array_key_exists("method", $body)) $changes["method"] = $body["method"];
		if (array_key_exists("temperatureTracking", $body)) $changes["temperature"] = $body["temperatureTracking"];
	}
	if (!$creates && empty(array_diff(array_keys($body), ["lastWriteClientUtc"]))) {
		$issues[] = input_issue("body", "missing_field", "Send what to change: 'startDate', 'title', 'comment', 'method' or 'temperatureTracking'.");
	}

	$last_write_client_UTC = input_last_write($body, $issues);
	$if_match = $creates ? null : input_if_match($issues, "GET /cycle/{id}");
	input_exit_if_issues($issues);

	data_reactivate_account($db, $user_account);

	$saved = cycle_save($db, $no_user_account, $id, $changes, $last_write_client_UTC, $if_match);
	if ($saved["outcome"] === "not_found") http_error(404, "not_found", "No cycle of this account has this id.");
	if ($saved["outcome"] === "revision_mismatch") {
		http_error(412, "revision_mismatch", "This cycle is no longer the version named by If-Match: it was not saved. details.current is the cycle as it is now.", ["current" => $saved["current"]]);
	}
	if ($saved["outcome"] === "stale_write") http_error(409, "stale_write", "This cycle was written more recently than this change: it was not saved.");
	if ($saved["outcome"] === "cycle_exists") {
		http_error(409, "cycle_exists", "Another cycle of this account starts on this date: nothing was saved. details.id is its id.", ["id" => $saved["id"]]);
	}
	if ($saved["outcome"] === "cycle_finished") {
		http_error(409, "cycle_finished", "The type of a finished cycle (followed by another one, or paused) cannot change: nothing was saved. Its title, comment and start can.");
	}

	$cycle = cycle_get($db, $no_user_account, $saved["id"]);
	if ($creates) http_location("cycle/" . $cycle["id"]);
	http_etag($cycle["revision"]);
	http_data($creates ? 201 : 200, $cycle);
}
