<?php
// SPDX-License-Identifier: AGPL-3.0-or-later
// The v15 database tests/migration/check.sh migrates: `$schema` (v15's schema.sql, from its git tag) is defined before this file, which empties the
// test database, loads it and adds rows that hurt: the two old demo accounts, real accounts under and over id 100 with days under and over id 10000, mixed settings, a list
// of notification addresses longer than 255 characters, FertilityCare notes of every shape (inside and outside the notation), labels with `%` and `_`,
// and orphans the v16 foreign keys refuse (a day, a session, a label and links with no owner). With CHECK_ROWS set (and no `$schema`) it writes
// nothing: it reads the migrated database and compares the notes with what they must have become. Refuses any database whose name does not start with test_.
require "/var/www/html/config.php";
require "/var/www/html/lib/db_ops.php";
$db = db_ops_connect([PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
if (!str_starts_with(strval($db->query("SELECT DATABASE()")->fetchColumn()), "test_")) exit("seed_v15: not a test_* database: refused\n");

// The notes of real.one@example.org, one a day from 2026-02-01: the note of v15, the fc_* columns v16 must hold (those not named: NULL) and,
// under 'rest', what must be added to the day's comment.
$notes = [
    ["H", ["bleeding" => "H"]],
    ["VLB", ["bleeding" => "VL", "bleeding_brown" => 1]],
    ["MB", ["bleeding" => "M", "bleeding_brown" => 1]],
    ["6C/K", ["mucus_sensation" => "6", "mucus_observation" => "C,K"]],
    ["10DL KL X2", ["mucus_sensation" => "10DL", "mucus_observation" => "K,L", "number_observations" => "X2"]],
    ["12KL", ["rest" => "12KL"]],
    ["LAP", ["pain" => "LAP"]],
    ["RAP 2W", ["mucus_sensation" => "2W", "pain" => "RAP"]],
    ["BL", ["bleeding_brown" => 1, "mucus_observation" => "L"]],
    ["B", ["bleeding_brown" => 1]],
    ["8PY X3 AD", ["mucus_sensation" => "8", "mucus_observation" => "P,Y", "number_observations" => "X3,AD"]],
    ["0", ["mucus_sensation" => "0"]],
    ["", []],
    ["weird !! text", ["rest" => "weird !! text"]],
    ["12KL X1 AP", ["number_observations" => "X1", "pain" => "AP", "rest" => "12KL"]],
    ["8kl mal au dos", ["mucus_sensation" => "8", "mucus_observation" => "K,L", "rest" => "mal au dos"]],
    ["douleur à 6 h", ["rest" => "douleur à 6 h"]],                      // a lone number or letter inside a sentence is part of it
    ["gym 6h, H+ 100", ["rest" => "gym 6h, H+ 100"]],                    // no code is picked out of a word
    ["26 10 DL X 2", ["mucus_sensation" => "2,6,10DL", "number_observations" => "X2"]],   // two sensations ticked; codes with a space
    ["H caillots + AD", ["bleeding" => "H", "number_observations" => "AD", "rest" => "caillots"]],
    ["M B", ["bleeding" => "M", "bleeding_brown" => 1]],
    ["ML", ["bleeding" => "M", "mucus_observation" => "L"]],             // as v15 read it: "L" is the light flow only when it opens the note
    ["HMB 6BC", ["bleeding" => "H,M", "bleeding_brown" => 1, "mucus_sensation" => "6", "mucus_observation" => "B,C"]],
];

if (getenv("CHECK_ROWS")) {
    $read = $db->prepare("SELECT d.fc_bleeding, d.fc_bleeding_brown, d.fc_mucus_sensation, d.fc_mucus_observation, d.fc_number_observations, d.fc_pain, d.comment
        FROM day_timeline AS d JOIN user_account AS u ON u.no_user_account = d.no_user_account WHERE u.login_email = 'real.one@example.org' AND d.date_obs = ?");
    $wrong = 0;
    foreach ($notes as $i => [$note, $expected]) {
        $read->execute([date("Y-m-d", strtotime("2026-02-01 +$i day"))]);
        $row = $read->fetch(PDO::FETCH_ASSOC);
        $comment = $i % 3 ? "c%_$i" : str_repeat("é", 250);
        if (isset($expected["rest"])) $comment .= "\n" . UPGRADE_FC_SCORE_COMMENT . $expected["rest"];
        foreach (["bleeding", "bleeding_brown", "mucus_sensation", "mucus_observation", "number_observations", "pain", "comment"] as $part) {
            $want = $part === "comment" ? $comment : ($expected[$part] ?? null);
            $got = $row[$part === "comment" ? "comment" : "fc_$part"];
            if (strval($got) === strval($want) && is_null($got) === is_null($want)) continue;
            echo "  note \"$note\": $part is ", json_encode($got, JSON_UNESCAPED_UNICODE), ", expected ", json_encode($want, JSON_UNESCAPED_UNICODE), "\n";
            $wrong++;
        }
    }
    echo $wrong ? "FAIL: $wrong values of the notes are not the expected ones\n" : "ok: " . count($notes) . " notes as expected\n";
    exit($wrong ? 1 : 0);
}

$db->exec("SET FOREIGN_KEY_CHECKS = 0");
foreach ($db->query("SHOW TABLES")->fetchAll(PDO::FETCH_COLUMN) as $table) $db->exec("DROP TABLE `$table`");
$db->exec("SET FOREIGN_KEY_CHECKS = 1");
db_ops_exec_script($db, $schema);

$hash = '$2y$10$abcdefghijklmnopqrstuuABCDEFGHIJKLMNOPQRSTUVWXYZ01234';
$account = $db->prepare("INSERT INTO user_account (no_user_account, name, nfp_method, age, login_email, notification_emails, password, language, totp_state, totp_secret, timeline_asc, auto_mail_export, research, email_verified_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NOW())");
$long = implode(";", array_map(fn($i) => "someone-with-a-long-address-$i@example-domain-number-$i.org", range(1, 16)));   // 1000 characters
$account->execute([2, "demo", 1, 1990, "demo.bl@moncycle.app", null, $hash, "FR", null, null, 1, 0, 0]);
$account->execute([3, "demo", 3, 1990, "demo.fc@moncycle.app", null, $hash, "EN", null, null, 1, 0, 0]);
$account->execute([21, "Real_%One", 4, 1985, "real.one@example.org", $long, $hash, "EN", 2, "JBSWY3DPEHPK3PXP", 0, 1, 1]);
$account->execute([22, "Real Two", 3, 1992, "real.two@example.org", "a@b.org;c@d.org", $hash, "", null, null, 1, 1, 0]);
$account->execute([23, "Real Three", 1, 1992, "real.three@example.org", "", $hash, "FR", 1, null, 1, 0, 0]);
$account->execute([150, "Real Four", 1, 1992, "real.four@example.org", null, $hash, "FR", null, null, 1, 0, 0]);   // already over the reserved ids: does not move

$day = $db->prepare("INSERT INTO day_timeline (no_day, no_user_account, date_obs, day_not_observed, fc_score, fc_arrow, stamp, temperature, is_peak, union_sex, cycle_1st_day, observation_paused, comment) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)");
foreach ([[1, 2, "2026-01-01"], [2, 2, "2026-01-02"], [1001, 3, "2026-01-01"]] as [$id, $owner, $date]) {
    $day->execute([$id, $owner, $date, null, null, null, "R", null, null, null, $id === 1 ? 1 : null, null, "demo"]);
}
$no_day = 5;
foreach ($notes as $i => [$note]) {
    $day->execute([$no_day++, 21, date("Y-m-d", strtotime("2026-02-01 +$i day")), null, $note === "" ? null : $note, null, "G", 36.55, null, $i % 2,
        $i === 0 || $i === 7 ? 1 : null, $i === 12 ? 1 : null, $i % 3 ? "c%_$i" : str_repeat("é", 250)]);
}
$day->execute([50000, 22, "2026-03-01", 1, null, "↑", "Y", null, 1, null, 1, null, null]);
$day->execute([50001, 22, "2026-03-02", null, "H", null, "BB", null, null, null, null, 1, "x"]);
$day->execute([9998, 23, "2026-04-01", null, null, null, "", null, null, null, 1, null, null]);   // a real account, just under the demo range
$day->execute([60000, 23, "2026-04-02", null, null, null, "R", null, null, null, null, null, null]);

$label = $db->prepare("INSERT INTO description (no_description, no_user_account, name, type) VALUES (?,?,?,?)");
foreach ([[1, 2, "demo label", 1], [60, 21, "100% sure_", 2], [61, 21, "undefined", 0], [62, 22, "x", 1], [63, null, "orphan label", 1]] as $row) $label->execute($row);
$link = $db->prepare("INSERT INTO link_day_timeline_description (no_day, no_description) VALUES (?,?)");
foreach ([[1, 1], [5, 60], [6, 60], [6, 61], [50000, 62], [9998, 62]] as $row) $link->execute($row);

$db->exec("SET FOREIGN_KEY_CHECKS = 0");
$db->exec("INSERT INTO day_timeline (no_day, no_user_account, date_obs, stamp) VALUES (70000, 999, '2026-05-01', 'R')");
$db->exec("INSERT INTO link_day_timeline_description (no_day, no_description) VALUES (70000, 60), (5, 9999), (88888, 60)");
$db->exec("INSERT INTO auth_token (no_user_account, name, scope, expire, auth_token_str, auth_token_prefix) VALUES (999, 'ghost', 2, 0, '" . str_repeat("f", 64) . "', 'ghost')");
$db->exec("SET FOREIGN_KEY_CHECKS = 1");
$db->exec("INSERT INTO auth_token (no_user_account, name, scope, expire, auth_token_str, auth_token_prefix) VALUES (21, 'laptop', 2, 0, '" . str_repeat("a", 64) . "', 'aaaaa'), (22, 'phone', 1, 1, '" . str_repeat("b", 64) . "', 'bbbbb')");
$db->exec("INSERT INTO login_attempt_ip (ip_address) VALUES ('1.2.3.4'), ('5.6.7.8')");

foreach (["user_account", "day_timeline", "description", "link_day_timeline_description", "auth_token"] as $table) {
    echo "  v15 $table: ", $db->query("SELECT COUNT(*) FROM `$table`")->fetchColumn(), " rows\n";
}
