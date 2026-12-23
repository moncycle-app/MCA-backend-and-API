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

require_once __DIR__ . "/db_ops.php";
require_once __DIR__ . "/db_querie.php";

// The schema version the code is written for: the digits APP_VERSION starts with ("15dev" and "15.2" are 15). A version that does not start
// with a digit is a mistake of constants.php, not something to serve with.
function upgrade_schema_version(): int {
	if (preg_match('/^\d+/', APP_VERSION, $match) !== 1) throw new RuntimeException("APP_VERSION \"" . APP_VERSION . "\" does not start with the schema version number");
	return intval($match[0]);
}

// The version the database is at: the row schema_version of key_value, or UPGRADE_UNVERSIONED_VERSION for a v14 database (no row, the table
// still called cle_valeur). null: no version and not a v14 database, which no migration knows.
function upgrade_database_version($db): ?int {
	if (db_querie_select_table_exists($db, "key_value")) {
		$value = db_querie_select_key_value($db, SCHEMA_VERSION_KEY);
		if ($value !== false && !is_null($value)) return intval($value);
	}
	return db_querie_select_table_exists($db, "cle_valeur") ? UPGRADE_UNVERSIONED_VERSION : null;
}

// A migration runner in a scope of its own: it sets variables ($db) that must not reach the caller's.
function upgrade_include_runner(string $file): void {
	require $file;
}

// Brings the database from its version to the schema version of APP_VERSION, one migration (script/migration/vN-1_to_vN.php, else .sql) at a time, and checks that
// each one set the version it leads to. Says what it does on the standard output. One instance at a time (a server lock): another waits,
// then finds the work done. false: nothing more was done, and the reason is printed; a migration that throws leaves the exception to the caller.
function upgrade_run($db): bool {
	if (!db_querie_get_lock($db, UPGRADE_LOCK_NAME, UPGRADE_LOCK_WAIT_SECONDS)) {
		echo "auto_upgrade: another instance has been upgrading the database for more than " . UPGRADE_LOCK_WAIT_SECONDS . " seconds, giving up." . PHP_EOL;
		return false;
	}
	try {
		$from = upgrade_database_version($db);
		if ($from === null) {
			echo "auto_upgrade: the database has no schema version and is not a v" . UPGRADE_UNVERSIONED_VERSION . " one: nothing here can upgrade it." . PHP_EOL;
			return false;
		}
		$target = upgrade_schema_version();
		echo "auto_upgrade: the code is at version " . APP_VERSION . " (schema " . $target . "), the database at version " . $from . "." . PHP_EOL;
		if ($from === $target) {
			echo "auto_upgrade: nothing to upgrade." . PHP_EOL;
			return true;
		}
		if ($from > $target) {
			echo "auto_upgrade: the database is newer than this code (a newer release made it): update the code, a migration never goes back." . PHP_EOL;
			return false;
		}
		for ($to = $from + 1; $to <= $target; $to++) {
			$base = __DIR__ . "/../script/migration/v" . ($to - 1) . "_to_v" . $to;
			echo "auto_upgrade: migrating to version " . $to . " ..." . PHP_EOL;
			if (is_file($base . ".php")) {
				upgrade_include_runner($base . ".php");
			}
			elseif (is_file($base . ".sql")) {
				$sql = file_get_contents($base . ".sql");
				if ($sql === false) throw new RuntimeException("cannot read " . basename($base) . ".sql: nothing has been changed");
				db_ops_exec_script($db, $sql);
			}
			else {
				echo "auto_upgrade: no migration file " . basename($base) . ".php or .sql: stopped at version " . ($to - 1) . "." . PHP_EOL;
				return false;
			}
			$now = upgrade_database_version($db);
			if ($now !== $to) {
				echo "auto_upgrade: the migration to version " . $to . " ran but the database says version " . ($now ?? "none") . ": stopped, restore the dump taken before (docs/upgrading.md)." . PHP_EOL;
				return false;
			}
			echo "auto_upgrade: the database is at version " . $to . "." . PHP_EOL;
		}
		return true;
	}
	finally {
		db_querie_release_lock($db, UPGRADE_LOCK_NAME);
	}
}

// What a migration prints, one short line per step ("[+1.2s] text": the seconds since the line before, so that a log says where the time went),
// and what a failure reports: the step that was running (upgrade_step()) and the seconds since the start. By reference: three functions share it.
function &upgrade_progress(): array {
	static $progress = [];
	$progress["start"] ??= microtime(true);
	$progress["last"] ??= $progress["start"];
	$progress["step"] ??= "start";
	return $progress;
}

// Names the step that runs from here on: the message of a failure says it. Prints nothing.
function upgrade_step(string $label): void {
	$progress = &upgrade_progress();
	$progress["step"] = $label;
}

function upgrade_say(string $text): void {
	$progress = &upgrade_progress();
	$now = microtime(true);
	echo sprintf("[+%.1fs] ", $now - $progress["last"]) . $text . PHP_EOL;
	$progress["last"] = $now;
}

function upgrade_elapsed_seconds(): float {
	return microtime(true) - upgrade_progress()["start"];
}

// "8, 12, 40 (+3 more)": a list that stays short whatever the data.
function upgrade_list(array $items): string {
	$shown = implode(", ", array_slice($items, 0, UPGRADE_LIST_MAX));
	return count($items) > UPGRADE_LIST_MAX ? $shown . " (+" . (count($items) - UPGRADE_LIST_MAX) . " more)" : $shown;
}

// "user_account 112, day_timeline 315209": the rows of the tables of $tables that exist (a name from before a rename and its new one may both be given).
function upgrade_row_counts($db, array $tables): string {
	$counts = [];
	foreach ($tables as $table) {
		if (db_querie_select_table_exists($db, $table)) $counts[] = $table . " " . db_querie_count_rows($db, $table);
	}
	return implode(", ", $counts);
}

// What a migration throws when a step fails, so that the line auto_upgrade.php prints says where and why. The transaction a data step
// opened is rolled back: a connection that is already gone must not hide the error that matters, so a failing ROLLBACK is dropped.
function upgrade_failure($db, \Throwable $error, string $migration): RuntimeException {
	try {
		$db->exec("ROLLBACK");
	}
	catch (\Throwable) {
		// the connection is lost: the server rolls back what was open
	}
	$step = upgrade_progress()["step"];
	return new RuntimeException($migration . " stopped in step \"" . $step . "\" after " . round(upgrade_elapsed_seconds(), 1) . "s: " . $error->getMessage(), 0, $error);
}

// The statements of a migration's .sql file, comment lines left out. A statement ends at a line that ends with ";"; a compound one ("BEGIN
// NOT ATOMIC", whose inner statements end with ";" too) ends at its "END;". So no string of the file may span lines, and no inner line of a
// compound statement may be "END;".
function upgrade_sql_statements(string $sql): array {
	$statements = [];
	$lines = [];
	$compound = false;
	foreach (preg_split('/\R/', $sql) as $line) {
		$line = rtrim($line);
		if ($line === "" || str_starts_with(ltrim($line), "--")) continue;
		if ($lines === [] && str_starts_with($line, "BEGIN NOT ATOMIC")) $compound = true;
		$lines[] = $line;
		if (str_ends_with($line, ";") && (!$compound || $line === "END;")) {
			$statements[] = implode("\n", $lines);
			$lines = [];
			$compound = false;
		}
	}
	if ($lines !== []) throw new RuntimeException("the .sql file ends inside a statement (no \";\" at the end of its last line): " . upgrade_sql_label(implode("\n", $lines)));
	return $statements;
}

// A statement on one short line, for the log: a compound one is named by the first table it writes.
function upgrade_sql_label(string $statement): string {
	if (str_starts_with($statement, "BEGIN NOT ATOMIC") && preg_match('/\b(INSERT INTO|UPDATE|DELETE FROM)\s+`?(\w+)`?/', $statement, $found) === 1) {
		return "BEGIN NOT ATOMIC ... " . $found[1] . " " . $found[2];
	}
	$one_line = preg_replace('/\s+/', " ", $statement);
	return mb_strlen($one_line) > UPGRADE_LABEL_MAX_CHARS ? mb_substr($one_line, 0, UPGRADE_LABEL_MAX_CHARS) . " ..." : $one_line;
}

// Runs the statements of a migration's .sql file one at a time, saying each when it is done ("sql 3/24 <statement>"). A statement that
// fails is named in the failure (upgrade_step()), with the error of the server: sent as one script, a failure would not say which statement.
function upgrade_run_sql($db, string $sql): void {
	$statements = upgrade_sql_statements($sql);
	foreach ($statements as $index => $statement) {
		$label = "sql " . ($index + 1) . "/" . count($statements) . " " . upgrade_sql_label($statement);
		upgrade_step($label);
		$db->exec($statement);
		upgrade_say($label);
	}
}

// Drops every foreign key of the database. Answers how many: the migration that called it makes them again.
function upgrade_drop_foreign_keys($db): int {
	$keys = db_querie_select_foreign_keys($db);
	foreach ($keys as $key) db_querie_drop_foreign_key($db, $key["table_name"], $key["name"]);
	return count($keys);
}

// A word of a v15 note read whole as codes: a list of [column of v16, code]. Null when anything in it is no code, or is a code where the
// notation never writes it, so that "6h", "gym" or "2024" stay the words they are. $first: nothing comes before the word in the note;
// $head: only the bleeding does.
function upgrade_fc_score_word(string $word, bool $first, bool $head): ?array {
	// a longer code first: "10DL" is not "10" and letters, "LAP" is not "L" and "AP"
	$code_pattern = '10DL|10SL|10WL|RAP|LAP|X[123]|AD|AP|VL|VH|2W|10|[HMLBCGKPYR02468]';
	$read = [];
	$mucus = false;
	$after_flow = false;
	// "C/K", "H,AP" and "8KL-X2" are codes too; a "+" or a "-" at an end ("H+") is not
	foreach (preg_split('~[/,;.+-]~', rtrim(strtoupper($word), '.,;')) as $piece) {
		if (preg_match('/^(?:' . $code_pattern . ')+$/', $piece) !== 1) return null;
		preg_match_all('/' . $code_pattern . '/', $piece, $codes);
		$previous = '';
		foreach ($codes[0] as $code) {
			// numbers written together only go up ("26": two sensations ticked), "100" or "2024" are no codes
			if (ctype_digit($code) && ctype_digit($previous) && intval($code) <= intval($previous)) return null;
			// "L" is the light flow when it opens the note, the lubrication letter anywhere else
			if (in_array($code, ['VH', 'H', 'M', 'VL'], true) || ($code === 'L' && $first && $read === [])) {
				if ($mucus) return null;   // a flow opens a word
				$column = 'fc_bleeding';
			}
			// "B" after a flow, or with only the bleeding before it, is brown; further on ("6BC") it is a letter of the mucus
			elseif ($code === 'B' && ($after_flow || ($head && !$mucus))) {
				$column = 'fc_bleeding_brown';
			}
			else {
				$column = match (true) {
					in_array($code, ['X1', 'X2', 'X3', 'AD'], true) => 'fc_number_observations',
					in_array($code, ['AP', 'RAP', 'LAP'], true) => 'fc_pain',
					ctype_digit($code[0]) => 'fc_mucus_sensation',
					default => 'fc_mucus_observation',
				};
				$mucus = true;
			}
			$after_flow = $column === 'fc_bleeding';
			$previous = $code;
			$read[] = [$column, $code];
		}
	}
	return $read;
}

// The note v15 kept in one string (day_timeline.fc_score) as the columns of v16, and in 'rest' what of it is outside the notation (null:
// nothing). The note is cut at its spaces: a word goes to the columns only when the whole of it reads as codes, so that no letter is
// picked out of a word of the user's ("douleur" holds no red "R"). The tables are written out here and not taken from constants.php: what
// a v15 string means does not change with the notation of later versions. A part holds several codes, in the order of the notation.
function upgrade_fc_score_parts(string $fc_score): array {
	// "X 2", "10 DL" and "2 W" are one code written with a space
	$note = preg_replace('/(?<![\p{L}\p{N}])(?:(X)\s+(?=[123](?![\p{L}\p{N}]))|(10)\s+(?=[DSW]L(?![\p{L}\p{N}]))|(2)\s+(?=W(?![\p{L}\p{N}])))/iu', '$1$2$3', $fc_score);

	$found = [];
	$rest = [];
	$writing = false;       // the last word went to 'rest'
	$separators = [];       // "+", "-" or "/" alone after a word of the user's: theirs if another of their words follows
	$in_sentence = false;   // the last words were the user's: a lone letter or number after them is one of them ("à 6 h")
	foreach (preg_split('/\s+/u', $note, -1, PREG_SPLIT_NO_EMPTY) as $word) {
		if (preg_match('~^[/,;.+-]+$~', $word) === 1) {
			if ($writing) $separators[] = $word;
			continue;
		}

		$first = $found === [] && $rest === [];
		$head = array_diff(array_keys($found), ['fc_bleeding', 'fc_bleeding_brown']) === [];
		$codes = upgrade_fc_score_word($word, $first, $head);
		$held = $in_sentence && preg_match('/^(?:[HMLBCGKPYR02468]|10)[.,;]*$/i', $word) === 1;

		if (!is_null($codes) && !$held) {
			foreach ($codes as [$column, $code]) $found[$column][] = $code;
			$writing = $in_sentence = false;
			$separators = [];
			continue;
		}
		// a word with a digit ("12KL") is a code gone wrong, not the start of a sentence
		if (is_null($codes)) $in_sentence = preg_match('/\p{L}/u', $word) === 1 && preg_match('/\d/', $word) !== 1;
		$rest = [...$rest, ...$separators, $word];
		$writing = true;
		$separators = [];
	}

	// the codes of a column once each, in the order of the notation (that of its SET)
	$list = fn(string $column, array $vocabulary) => isset($found[$column]) ? implode(',', array_intersect($vocabulary, $found[$column])) : null;
	return [
		'fc_bleeding' => $list('fc_bleeding', ['VH', 'H', 'M', 'L', 'VL']),
		'fc_bleeding_brown' => isset($found['fc_bleeding_brown']) ? 1 : null,
		'fc_mucus_sensation' => $list('fc_mucus_sensation', ['0', '2', '2W', '4', '6', '8', '10', '10DL', '10SL', '10WL']),
		'fc_mucus_observation' => $list('fc_mucus_observation', ['B', 'C', 'G', 'K', 'P', 'Y', 'R', 'L']),
		'fc_number_observations' => $list('fc_number_observations', ['X1', 'X2', 'X3', 'AD']),
		'fc_pain' => $list('fc_pain', ['AP', 'RAP', 'LAP']),
		'rest' => $rest !== [] ? implode(' ', $rest) : null,
	];
}

// Fills the columns of v16 from fc_score, page by page on the primary key. Answers the days read, the no_day of those with something
// outside the notation and how many of their comments it was added to just now: it goes under the day's comment (the user's own words,
// read as before the migration) and the day is stamped, so that every client reads the new comment. A run that stopped after this step
// and is run again reads the notes again: the columns are written again with the same values, and a comment that has its text keeps it once.
function upgrade_split_fc_score($db): array {
	$read = 0;
	$unexplained = [];
	$appended = 0;
	$after_no_day = 0;
	while ($rows = db_querie_select_day_timeline_fc_scores($db, $after_no_day, 5000)) {
		foreach ($rows as $row) {
			$after_no_day = intval($row["no_day"]);
			$parts = upgrade_fc_score_parts($row["fc_score"]);
			$outside = $parts["rest"];
			unset($parts["rest"]);
			db_querie_update_day_timeline_fc_parts($db, $after_no_day, $parts);
			if (!is_null($outside)) {
				$unexplained[] = $after_no_day;
				$appended += db_querie_update_day_timeline_comment_append($db, $after_no_day, UPGRADE_FC_SCORE_COMMENT . $outside);
			}
			$read++;
		}
	}
	return ["read" => $read, "unexplained" => $unexplained, "appended" => $appended];
}
