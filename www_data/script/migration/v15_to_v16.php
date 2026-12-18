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

if (PHP_SAPI !== "cli") {
    http_response_code(404);
    exit;
}

require_once __DIR__ . "/../../config.php";
require_once __DIR__ . "/../../lib/db_ops.php";
require_once __DIR__ . "/../../lib/upgrade.php";

// The output is short whatever the data: one line per step ("[+1.2s]" = seconds since the line before), lists capped (upgrade_list()),
// and a failure says the step it stopped in (upgrade_failure()).
print("MONCYCLE.APP: DB migration from v15 to v16, run by script/auto_upgrade.php (which checks the version of the database first: DO NOT RUN IT ASIDE).");
print(PHP_EOL);

$db = db_ops_open();
$db->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);

// NOTE: MariaDB commits at every ALTER TABLE / CREATE TABLE / RENAME, so the transaction below protects the data steps only, not the
// schema ones, and the entrypoint runs this script again at every start. A run that stops half way leaves a half migrated database,
// so every step looks at what is there before it acts (a column, a table that exists or not, a note already added) and a second run
// finishes the first. A dump taken before (docs/upgrading.md) is still the way back.
try {

    upgrade_step("reading v15_to_v16.sql");
    $v15_to_v16_schema_migration = file_get_contents(__DIR__ . "/v15_to_v16.sql");

    if ($v15_to_v16_schema_migration === false) {
        throw new RuntimeException("cannot read v15_to_v16.sql: nothing has been changed");
    }

    // The rows of every table now and at the end: what the steps delete (orphans, the old demo accounts) is the difference.
    upgrade_step("counting rows");
    upgrade_say("rows before: " . upgrade_row_counts($db, ["user_account", "day_timeline", "auth_token", "login_attempt_ip", "description", "day_description", "link_day_timeline_description", "link_day_timeline_day_description", "user_setting", "cycle"]));

    // The zone of the database server. v15 read NOW() in it and told the result as UTC (a "Z"); v16 puts every connection on UTC
    // (db_ops_connect()) and reads UTC_TIMESTAMP(). The TIMESTAMP columns hold UTC whatever the zone, so no row changes: said here
    // because what a client saved from v15 (its `syncTimestamp`) was in the server's zone.
    upgrade_step("server time zone");
    $server_offset = db_querie_select_server_utc_offset($db);
    if ($server_offset === 0) {
        upgrade_say("the database server runs on UTC: nothing to change, the timestamps of v16 are those of v15");
    } else {
        $offset_text = sprintf("%s%02d:%02d", $server_offset < 0 ? "-" : "+", intdiv(abs($server_offset), 3600), intdiv(abs($server_offset) % 3600, 60));
        upgrade_say("the database server runs on UTC" . $offset_text . ", not on UTC: v15 told its local time as UTC, v16 tells UTC. No row changes (TIMESTAMP columns hold UTC).");
        upgrade_say($server_offset > 0
            ? "A `syncTimestamp` saved by a client before the upgrade is ahead of the real time by that much: a sync with it can miss what another device wrote in that interval. A full sync (no `since`) settles it."
            : "A `syncTimestamp` saved by a client before the upgrade is behind the real time by that much: a sync with it sends some days a second time, which is harmless.");
    }

    // The FertilityCare note, split in columns: they must exist before the data step that fills them, and v15_to_v16.sql drops fc_score
    // after it. Here and not in the .sql, which runs as a whole, after the data steps. An ALTER TABLE commits: before the transaction.
    // fc_score is dropped by v15_to_v16.sql once the columns are filled: no fc_score means a run that went further, columns included.
    upgrade_step("day_timeline: FertilityCare columns, comment width");
    $has_fc_score = db_querie_select_column_exists($db, "day_timeline", "fc_score");
    if ($has_fc_score) {
        $db->exec("ALTER TABLE `day_timeline`
            ADD IF NOT EXISTS `fc_bleeding` set('VH','H','M','L','VL') COLLATE utf8mb4_bin DEFAULT NULL AFTER `fc_score`,
            ADD IF NOT EXISTS `fc_bleeding_brown` tinyint(1) unsigned DEFAULT NULL AFTER `fc_bleeding`,
            ADD IF NOT EXISTS `fc_mucus_sensation` set('0','2','2W','4','6','8','10','10DL','10SL','10WL') COLLATE utf8mb4_bin DEFAULT NULL AFTER `fc_bleeding_brown`,
            ADD IF NOT EXISTS `fc_mucus_observation` set('B','C','G','K','P','Y','R','L') COLLATE utf8mb4_bin DEFAULT NULL AFTER `fc_mucus_sensation`,
            ADD IF NOT EXISTS `fc_number_observations` set('X1','X2','X3','AD') COLLATE utf8mb4_bin DEFAULT NULL AFTER `fc_mucus_observation`,
            ADD IF NOT EXISTS `fc_pain` set('AP','RAP','LAP') COLLATE utf8mb4_bin DEFAULT NULL AFTER `fc_number_observations`,
            ALGORITHM=INSTANT");
        // The note of a day: 512 characters instead of 256, now and not in the .sql: a FertilityCare note that no code explains is added to
        // the comment below (a varchar that grows within the same length prefix, so INSTANT is not available but INPLACE does not copy the table).
        $db->exec("ALTER TABLE `day_timeline` MODIFY `comment` varchar(512) COLLATE utf8mb4_bin DEFAULT NULL, ALGORITHM=INPLACE, LOCK=NONE");
        upgrade_say("day_timeline: FertilityCare columns added, comment widened to 512 characters");
    }

    // `description` is the label of a day (a sensation, an observation): the tables say so. Here and not in the .sql, because the rows
    // deleted below are found by their v16 names.
    upgrade_step("tables renamed");
    if (db_querie_select_table_exists($db, "description")) {
        $db->exec("RENAME TABLE `description` TO `day_description`");
        upgrade_say("description renamed to day_description");
    }
    if (db_querie_select_table_exists($db, "link_day_timeline_description")) {
        $db->exec("RENAME TABLE `link_day_timeline_description` TO `link_day_timeline_day_description`");
        upgrade_say("link_day_timeline_description renamed to link_day_timeline_day_description");
    }

    $db->exec("START TRANSACTION");

    // Data steps (before the schema ones).
    // user_setting.value_str holds 255 characters, notification_emails held 1024: a list that does not fit keeps the addresses that do.
    // (the column is gone once the .sql has moved it to user_setting)
    upgrade_step("data: notification_emails longer than 255 characters");
    $too_long = db_querie_select_column_exists($db, "user_account", "notification_emails")
        ? $db->query("SELECT `no_user_account`, `notification_emails` FROM `user_account` WHERE CHAR_LENGTH(`notification_emails`) > 255")->fetchAll(PDO::FETCH_ASSOC)
        : [];
    $cut_accounts = [];
    foreach ($too_long as $row) {
        $kept = [];
        foreach (explode(";", $row["notification_emails"]) as $address) {
            if (mb_strlen(implode(";", [...$kept, $address])) <= 255) $kept[] = $address;
        }
        $update = $db->prepare("UPDATE `user_account` SET `notification_emails` = :list WHERE `no_user_account` = :no_user_account");
        $update->execute(["list" => implode(";", $kept), "no_user_account" => $row["no_user_account"]]);
        $cut_accounts[] = $row["no_user_account"];
    }
    if ($cut_accounts !== []) {
        upgrade_say(count($cut_accounts) . " lists of notification addresses cut to the addresses that fit 255 characters (accounts " . upgrade_list($cut_accounts) . ")");
    }

    if ($has_fc_score) {
        upgrade_step("data: FertilityCare notes split in columns");
        $fc_split = upgrade_split_fc_score($db);
        $line = $fc_split["read"] . " FertilityCare notes split in columns";
        if ($fc_split["unexplained"] !== []) {
            $line .= "; " . count($fc_split["unexplained"]) . " held a part that is no code, and the whole note was added to the day's comment"
                . ($fc_split["appended"] < count($fc_split["unexplained"]) ? " (" . $fc_split["appended"] . " now, the others by an earlier run)" : "")
                . " (days " . upgrade_list($fc_split["unexplained"]) . ")";
        }
        upgrade_say($line);
    }

    // Rows the foreign keys of v16 would refuse (a database that came through old versions, or was loaded with the checks off, can hold
    // them): deleted, which is what ON DELETE CASCADE would have done. A label with no account is one of them, and its column becomes
    // NOT NULL: no read ever shows it, they all ask for an account. The links last: the deletions above may have orphaned some.
    upgrade_step("data: rows without an account, links without a day or a label");
    $deleted = [];
    foreach (["day_timeline" => "days", "auth_token" => "sessions", "day_description" => "labels"] as $table => $what) {
        $deleted[] = db_querie_delete_without_account($db, $table) . " " . $what;
    }
    $link_column = db_querie_select_column_exists($db, "link_day_timeline_day_description", "no_day_description") ? "no_day_description" : "no_description";
    $label_column = db_querie_select_column_exists($db, "day_description", "no_day_description") ? "no_day_description" : "no_description";
    $deleted[] = db_querie_delete_link_day_timeline_day_description_orphans($db, $link_column, $label_column) . " links";
    upgrade_say("deleted, for want of an account, a day or a label they need: " . implode(", ", $deleted));

    $db->exec("COMMIT");
    upgrade_say("data steps committed");

    // The ids become BIGINT: a key and what refers to it must change together, so the foreign keys go first and v15_to_v16.sql makes them
    // again, each table rebuilt once. Their names differ from one database to another (those of schema.sql, or those of the older migrations).
    upgrade_step("dropping the foreign keys");
    upgrade_say(upgrade_drop_foreign_keys($db) . " foreign keys dropped, v15_to_v16.sql makes them again");

    // The ids of every table are rewritten: about 1 minute per 7 million days. Each statement says itself when it is done.
    upgrade_run_sql($db, $v15_to_v16_schema_migration);

    upgrade_step("counting rows");
    upgrade_say("rows after: " . upgrade_row_counts($db, ["user_account", "day_timeline", "auth_token", "login_attempt_ip", "day_description", "link_day_timeline_day_description", "user_setting", "cycle"]));
    print("DONE in " . round(upgrade_elapsed_seconds(), 1) . "s");
    print(PHP_EOL);

} catch (\Throwable $th) {
    $failure = upgrade_failure($db, $th, "v15_to_v16");
    $db = null;

    throw $failure;
}

$db = null;
