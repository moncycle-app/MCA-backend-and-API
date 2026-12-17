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
require_once __DIR__ . "/../../lib/sec.php";
require_once __DIR__ . "/../../lib/sec_token.php";

print("MONCYCLE.APP");
print(PHP_EOL);

print("DB migration script from v14 to v15.");
print(PHP_EOL);
print("IMPORTANT : this script runs the file v14_to_v15.sql. It is run by script/auto_upgrade.php, which checks the version of the database first: DO NOT RUN IT ASIDE!");
print(PHP_EOL);

print("-----");
print(PHP_EOL);
print(PHP_EOL);

$db = db_ops_open();
$db->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);

// NOTE: MariaDB commits at every ALTER TABLE / CREATE TABLE / RENAME, so the transaction below protects the
// data steps only, not the schema ones. A run that stops half way leaves a half migrated database: restore the
// dump taken before (docs/upgrading.md), do not run the script again on it. The accounts merged or deleted
// below are final from the first ALTER on: the dump is the only way back.
try {

    $db->exec("START TRANSACTION");

    print("reading v14_to_v15.sql file ...");
    print(PHP_EOL);

    $v14_to_v15_shema_migration = file_get_contents(__DIR__ . "/v14_to_v15.sql");

    if ($v14_to_v15_shema_migration === false) {
        throw new RuntimeException("cannot read v14_to_v15.sql: nothing has been changed");
    }

    print("looking for addresses held by several accounts ...");
    print(PHP_EOL);

    // Addresses are stored in lower case from v15 on (the file lowers the stored ones). v14 compared them exactly
    // (utf8mb4_bin), so `Alice@X.test` and `alice@x.test` could be two accounts: they would become one address and
    // the unique key would refuse. For each such address one account is kept, the one most likely to be the right
    // one, and each of the others is either merged into it or deleted:
    //   - merged when the two hold no day on the same date: its days move to the kept account (nothing is lost but
    //     its own settings, password and sessions, which the kept account's replace);
    //   - deleted, with its days and tokens (ON DELETE CASCADE), when they hold a day on the same date: which of two
    //     days of one date is the right one is not for a script to say.
    // The report says why of every choice. This reads the v14 tables, before anything is changed.

    // What tells two accounts apart, strongest first: the column of the query below, and what the report says when
    // the kept account wins on it (%1$s: its value, %2$s: the other account's). The query ranks on these columns,
    // in this order, and the oldest account wins what is left: so the first column that differs is the reason.
    $criteria = [
        "enabled"       => 'the kept account is enabled, the other one is disabled and cannot log in',
        "authenticated" => 'the kept account has authenticated, the other one never did (no login date, no token)',
        "day_count"     => 'the kept account holds more days (%1$s against %2$s)',
        "last_activity" => 'the kept account was used more recently (%1$s against %2$s)',
    ];

    // last_activity: the latest of the last login, the last use of a token and the last change of a day. GREATEST
    // answers NULL when one of its arguments is NULL, hence the oldest possible timestamp for "never".
    $accounts = $db->query(
        "SELECT d.email, c.no_compte, c.email1, c.methode AS nfp_method, c.actif AS enabled, c.inscription_date, c.derniere_co_date,
                (c.derniere_co_date IS NOT NULL OR COALESCE(j.tokens, 0) > 0) AS authenticated,
                COALESCE(j.tokens, 0) AS tokens, COALESCE(o.day_count, 0) AS day_count, o.first_day, o.last_day,
                NULLIF(GREATEST(COALESCE(c.derniere_co_date, '1970-01-01 00:00:01'),
                                COALESCE(j.last_use, '1970-01-01 00:00:01'),
                                COALESCE(o.last_modified, '1970-01-01 00:00:01')), '1970-01-01 00:00:01') AS last_activity
         FROM compte AS c
         INNER JOIN (SELECT LOWER(email1) AS email FROM compte GROUP BY email HAVING COUNT(*) > 1) AS d ON d.email = LOWER(c.email1)
         LEFT JOIN (SELECT no_compte, COUNT(*) AS day_count, MIN(date_obs) AS first_day, MAX(date_obs) AS last_day, MAX(dernier_modif) AS last_modified
                    FROM observation GROUP BY no_compte) AS o ON o.no_compte = c.no_compte
         LEFT JOIN (SELECT no_compte, COUNT(*) AS tokens, MAX(date_use) AS last_use
                    FROM jetton WHERE no_compte IS NOT NULL GROUP BY no_compte) AS j ON j.no_compte = c.no_compte
         ORDER BY d.email, " . implode(" DESC, ", array_keys($criteria)) . " DESC, c.no_compte"
    )->fetchAll(PDO::FETCH_ASSOC);

    $groups = [];
    foreach ($accounts as $account) {
        $groups[$account["email"]][] = $account;
    }

    // The dates both accounts hold a day on. Asked of the database each time, not worked out once: the days an account
    // already took from another count (a third account may hold a date the second one brought).
    $statement_count_shared_days = $db->prepare(
        "SELECT COUNT(*) FROM observation AS k
         INNER JOIN observation AS o ON o.date_obs = k.date_obs
         WHERE k.no_compte = :kept AND o.no_compte = :other"
    );
    $statement_move_days = $db->prepare("UPDATE observation SET no_compte = :kept WHERE no_compte = :other");
    $statement_delete_account = $db->prepare("DELETE FROM compte WHERE no_compte = :no_compte");

    $merged_accounts = 0;
    $moved_days = 0;
    $deleted_accounts = 0;
    $deleted_days = 0;
    $deleted_tokens = 0;
    $to_review = 0;

    foreach ($groups as $email => $members) {

        print("> " . $email . " is held by " . count($members) . " accounts:");
        print(PHP_EOL);

        foreach ($members as $member) {
            print(sprintf(
                "    account %s \"%s\": %s, method %s, registered %s, last login %s, last activity %s, tokens %s, days %s%s",
                $member["no_compte"], $member["email1"], $member["enabled"] ? "enabled" : "DISABLED", $member["nfp_method"], $member["inscription_date"],
                $member["derniere_co_date"] ?? "never", $member["last_activity"] ?? "never", $member["tokens"], $member["day_count"],
                $member["day_count"] > 0 ? " (" . $member["first_day"] . " to " . $member["last_day"] . ")" : ""
            ));
            print(PHP_EOL);
        }

        // the query put the account to keep first
        $keeper = array_shift($members);

        foreach ($members as $loser) {

            $statement_count_shared_days->bindValue(":kept", $keeper["no_compte"], PDO::PARAM_INT);
            $statement_count_shared_days->bindValue(":other", $loser["no_compte"], PDO::PARAM_INT);
            $statement_count_shared_days->execute();
            $shared_days = (int) $statement_count_shared_days->fetchColumn();

            // a choice to look at again: the one that was used more recently than what stays
            $used_more_recently = ($loser["last_activity"] ?? "") > ($keeper["last_activity"] ?? "");

            if ($shared_days === 0) {

                print("  keeping account " . $keeper["no_compte"] . ", merging account " . $loser["no_compte"] . " into it: no day on the same date, its days move to account "
                    . $keeper["no_compte"] . " (days " . $loser["day_count"] . ")");
                print(PHP_EOL);

                // what the merge drops is the settings of the merged account, so look at it again if it was the one in use
                // (its method, name, password and sessions are gone)
                if ($used_more_recently || $loser["nfp_method"] != $keeper["nfp_method"]) {
                    print("  REVIEW account " . $loser["no_compte"] . " merged: its settings are lost");
                    print($used_more_recently ? ", it was used more recently than the kept account" : "");
                    print($loser["nfp_method"] != $keeper["nfp_method"] ? ", its method " . $loser["nfp_method"] . " differs from the kept account's " . $keeper["nfp_method"] : "");
                    print(PHP_EOL);
                    $to_review++;
                }

                // the days first: the account's own deletion takes with it whatever still belongs to it
                $statement_move_days->bindValue(":kept", $keeper["no_compte"], PDO::PARAM_INT);
                $statement_move_days->bindValue(":other", $loser["no_compte"], PDO::PARAM_INT);
                $statement_move_days->execute();

                if ($statement_move_days->rowCount() != $loser["day_count"]) {
                    throw new RuntimeException("account " . $loser["no_compte"] . ": " . $statement_move_days->rowCount() . " days moved, " . $loser["day_count"] . " expected");
                }

                $merged_accounts++;
                $moved_days += $loser["day_count"];
            }
            else {

                $reason = "nothing tells the two apart (same state, same data, same last use), the oldest account is kept";
                foreach ($criteria as $column => $message) {
                    if ((string) $keeper[$column] !== (string) $loser[$column]) {
                        $reason = sprintf($message, $keeper[$column] ?? "never", $loser[$column] ?? "never");
                        break;
                    }
                }

                print("  keeping account " . $keeper["no_compte"] . ", deleting account " . $loser["no_compte"] . ": days on the same dates as the kept account ("
                    . $shared_days . "), no merge; " . $reason);
                print(PHP_EOL);

                // a choice to look at again: what goes held days, or was used more recently than what stays
                if ($loser["day_count"] > 0 || $used_more_recently) {
                    print("  REVIEW account " . $loser["no_compte"] . " goes with its data (days " . $loser["day_count"] . ", tokens " . $loser["tokens"] . ")");
                    print($used_more_recently ? " and was used more recently than the kept account" : "");
                    print(PHP_EOL);
                    $to_review++;
                }

                $deleted_accounts++;
                $deleted_days += $loser["day_count"];
            }

            // its sessions go with it, in both cases
            $deleted_tokens += $loser["tokens"];

            $statement_delete_account->bindValue(":no_compte", $loser["no_compte"], PDO::PARAM_INT);
            $statement_delete_account->execute();

            if ($statement_delete_account->rowCount() != 1) {
                throw new RuntimeException("account " . $loser["no_compte"] . " was not deleted");
            }
        }
    }

    // nothing may be left for the unique key to refuse in the file below
    if ($db->query("SELECT LOWER(email1) AS email FROM compte GROUP BY email HAVING COUNT(*) > 1")->fetch() !== false) {
        throw new RuntimeException("some addresses are still held by several accounts");
    }

    print(count($groups) . " addresses held by several accounts: " . $merged_accounts . " accounts merged into another (" . $moved_days . " days moved), "
        . $deleted_accounts . " deleted with " . $deleted_days . " days; " . $deleted_tokens . " tokens deleted with those accounts");
    print(PHP_EOL);
    if ($to_review > 0) {
        print("!! " . $to_review . " accounts to review (lines REVIEW above): if a choice is wrong, restore the dump taken before and decide by hand");
        print(PHP_EOL);
    }

    print("DONE !");
    print(PHP_EOL);
    print("-----");
    print(PHP_EOL);
    print(PHP_EOL);

    print("migrating shema (executing v14_to_v15.sql) ...");
    print(PHP_EOL);

    $db->exec($v14_to_v15_shema_migration);

    print("DONE !");
    print(PHP_EOL);
    print("-----");
    print(PHP_EOL);
    print(PHP_EOL);
    print("migrating data ...");
    print(PHP_EOL);

    // The rows are read a batch at a time, by their id: a whole table in memory goes past memory_limit on a large database, and that
    // fatal error cannot be caught. Each batch is one transaction, which is also much faster than one per statement. No row is printed:
    // what a day holds does not go into a log.
    $statement_select_obs  = $db->prepare("SELECT no_day, no_user_account, sensation, stamp FROM day_timeline WHERE no_day > :last_no_day ORDER BY no_day LIMIT 5000");
    $statement_select_desc = $db->prepare("SELECT no_description FROM description WHERE name = :desc_name AND no_user_account=:account_no LIMIT 1");
    $statement_insert_desc = $db->prepare("INSERT INTO `description` (`no_user_account`, `name`, `type`) VALUES (:no_user_account, :name, 0)");
    $statement_insert_link = $db->prepare("INSERT INTO `link_day_timeline_description` (`no_day`, `no_description`) VALUES (:observation_no, :description_no)");
    $statement_migrate_stamp = $db->prepare("UPDATE `day_timeline` SET `stamp` = :new_stamp WHERE `no_day` = :no_day");

    $last_no_day = 0;
    $migrated_days = 0;

    // ITERATE ON ALL OBSERVATIONS
    while (true) {

        $statement_select_obs->bindValue(":last_no_day", $last_no_day, PDO::PARAM_INT);
        $statement_select_obs->execute();
        $batch = $statement_select_obs->fetchAll(PDO::FETCH_ASSOC);
        if (!$batch) break;

        // only saves a query, so it is emptied with each batch
        $cached_descriptions = [];
        $db->exec("START TRANSACTION");

        foreach ($batch as $obs) {

            $last_no_day = $obs["no_day"];

            if (!empty($obs["stamp"])) {

                $new_stamp = str_ireplace(":)", "BB", $obs["stamp"]);
                $new_stamp = str_ireplace(".", "R", $new_stamp);
                $new_stamp = str_ireplace("=", "Y", $new_stamp);
                $new_stamp = str_ireplace("I", "G", $new_stamp);

                if ($obs["stamp"] != $new_stamp) {
                    $statement_migrate_stamp->bindValue(":no_day", $obs["no_day"], PDO::PARAM_INT);
                    $statement_migrate_stamp->bindValue(":new_stamp", $new_stamp, PDO::PARAM_STR);
                    $statement_migrate_stamp->execute();
                }
            }

            if (empty($obs["sensation"])) continue;

            // THERE IS SENSATION TO MIGRATE
            // names that are equal once trimmed and lower-cased are one description ("Humide", "humide ") and one link per day
            $linked_today = [];

            foreach (explode(',', $obs["sensation"]) as $sens) {
                $sens = mb_strtolower(trim($sens));
                if ($sens === "" || isset($linked_today[$sens])) continue;
                $linked_today[$sens] = true;

                $no_desc = $cached_descriptions[$obs["no_user_account"]][$sens] ?? null;

                if ($no_desc === null) {
                    $statement_select_desc->bindValue(":desc_name", $sens, PDO::PARAM_STR);
                    $statement_select_desc->bindValue(":account_no", $obs["no_user_account"], PDO::PARAM_INT);
                    $statement_select_desc->execute();
                    $description = $statement_select_desc->fetch(PDO::FETCH_ASSOC);

                    if ($description) {
                        $no_desc = intval($description["no_description"]);
                    }
                    else {
                        $statement_insert_desc->bindValue(":no_user_account", $obs["no_user_account"], PDO::PARAM_INT);
                        $statement_insert_desc->bindValue(":name", $sens, PDO::PARAM_STR);
                        $statement_insert_desc->execute();
                        $no_desc = intval($db->lastInsertId());
                    }
                    $cached_descriptions[$obs["no_user_account"]][$sens] = $no_desc;
                }

                try {
                    $statement_insert_link->bindValue(":observation_no", $obs["no_day"], PDO::PARAM_INT);
                    $statement_insert_link->bindValue(":description_no", $no_desc, PDO::PARAM_INT);
                    $statement_insert_link->execute();
                } catch (PDOException $th) {
                    // two names the database holds equal: the day already has the link. Any other error stops the migration, because
                    // the column the text comes from is dropped below
                    if (intval($th->errorInfo[1] ?? 0) !== 1062) throw $th;
                }
            }
        }

        $db->exec("COMMIT");
        $migrated_days += count($batch);
        print($migrated_days . " days migrated");
        print(PHP_EOL);
    }

    print("DONE !");
    print(PHP_EOL);
    print("-----");
    print(PHP_EOL);
    print(PHP_EOL);
    print("migrating auth tokens to hashed storage ...");
    print(PHP_EOL);

    // auth_token_str used to be stored in plaintext. Every row is a session by now: the
    // captcha challenges that shared the table (no_user_account NULL, the answer in the
    // `captcha` column) were deleted by the SQL file above, with the column. A row already hashed
    // has strlen 64 (sha256 hex), not 256 (sec_token_random() output), and is skipped.
    // This is also the only moment the plain token is here to take its first characters from (auth_token_prefix, unique per
    // account: GET /api/v2/token shows it, DELETE /api/v2/token names a token by it).
    $statement_select_tokens = $db->prepare("SELECT no_auth_token, auth_token_str FROM `auth_token` WHERE no_auth_token > :last_no_auth_token ORDER BY no_auth_token LIMIT 5000");
    $statement_hash_token = $db->prepare("UPDATE `auth_token` SET `auth_token_str` = :hashed_token, `auth_token_prefix` = :prefix WHERE `no_auth_token` = :no_auth_token");

    $last_no_auth_token = 0;
    $hashed_tokens = 0;

    while (true) {

        $statement_select_tokens->bindValue(":last_no_auth_token", $last_no_auth_token, PDO::PARAM_INT);
        $statement_select_tokens->execute();
        $batch = $statement_select_tokens->fetchAll(PDO::FETCH_ASSOC);
        if (!$batch) break;

        $db->exec("START TRANSACTION");

        foreach ($batch as $token_row) {
            $last_no_auth_token = $token_row["no_auth_token"];
            if (strlen($token_row["auth_token_str"]) != 256) continue;

            $statement_hash_token->bindValue(":hashed_token", sec_token_hash($token_row["auth_token_str"]), PDO::PARAM_STR);
            $statement_hash_token->bindValue(":no_auth_token", $token_row["no_auth_token"], PDO::PARAM_INT);
            $statement_hash_token->bindValue(":prefix", substr($token_row["auth_token_str"], 0, AUTH_TOKEN_PREFIX_CHARS), PDO::PARAM_STR);
            try {
                $statement_hash_token->execute();
            } catch (PDOException $th) {
                // two tokens of one account that start alike (1 in 900 million a pair): the second one keeps no prefix, so the account page
                // cannot revoke it by itself ("Déconnecter tous mes autres appareils" still does)
                if (intval($th->errorInfo[1] ?? 0) !== 1062) throw $th;
                print("REVIEW auth_token " . $token_row["no_auth_token"] . " starts like another token of its account: it has no prefix");
                print(PHP_EOL);
                $statement_hash_token->bindValue(":prefix", null, PDO::PARAM_NULL);
                $statement_hash_token->execute();
            }
            $hashed_tokens++;
        }

        $db->exec("COMMIT");
    }

    print($hashed_tokens . " tokens hashed");
    print(PHP_EOL);
    print("DONE !");
    print(PHP_EOL);
    print("-----");
    print(PHP_EOL);
    print(PHP_EOL);
    print("deleting old shema: the sensation column of day_timeline (its text is in description now) ...");
    print(PHP_EOL);

    $db->exec("ALTER TABLE `day_timeline` DROP `sensation`, ALGORITHM=INSTANT, LOCK=NONE");

    // Last, once every row has moved: without this row the database is not served, so a run that stopped half way (a fatal error, a
    // container killed) is refused by auto_upgrade.php instead of being taken for a finished one.
    $db->exec("INSERT INTO `key_value` (`key`, `value`) VALUES ('schema_version', 15) ON DUPLICATE KEY UPDATE `value` = 15");

    print("commiting DB changes ...");
    print(PHP_EOL);  

    $db->exec("COMMIT");

    print("DONE !");
    print(PHP_EOL);

} catch (\Throwable $th) {
    $db->exec("ROLLBACK");
    $db = null;

    throw $th;
}

$db = null;
