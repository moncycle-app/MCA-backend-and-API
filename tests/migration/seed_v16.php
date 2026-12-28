<?php
// SPDX-License-Identifier: AGPL-3.0-or-later
// The v16 database tests/migration/check.sh migrates: `$schema` (v16's schema.sql, from its git tag) is defined before this file, which empties the
// test database, loads it and adds rows in every table: the two demo accounts and real ones, days of both ranges of ids with FertilityCare columns, a
// pause and a comment at its full length, cycles, labels with `%` and `_`, settings, sessions and login attempts.
// Refuses any database whose name does not start with test_.
require "/var/www/html/config.php";
require "/var/www/html/lib/db_ops.php";
$db = db_ops_connect([PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
if (!str_starts_with(strval($db->query("SELECT DATABASE()")->fetchColumn()), "test_")) exit("seed_v16: not a test_* database: refused\n");

// with CHECK_ROWS set (after the migration) nothing is written: the demo accounts must have their new addresses
if (getenv("CHECK_ROWS")) {
    $emails = $db->query("SELECT login_email FROM user_account WHERE no_user_account IN (2, 3) ORDER BY no_user_account")->fetchAll(PDO::FETCH_COLUMN);
    if ($emails !== ["demo.fr@laetitia.app", "demo.en@laetitia.app"]) exit("FAIL: demo addresses are " . implode(", ", $emails) . "\n");
    echo "ok: the demo accounts have their new addresses\n";
    exit;
}

$db->exec("SET FOREIGN_KEY_CHECKS = 0");
foreach ($db->query("SHOW TABLES")->fetchAll(PDO::FETCH_COLUMN) as $table) $db->exec("DROP TABLE `$table`");
$db->exec("SET FOREIGN_KEY_CHECKS = 1");
db_ops_exec_script($db, $schema);

$hash = '$2y$10$abcdefghijklmnopqrstuuABCDEFGHIJKLMNOPQRSTUVWXYZ01234';
$account = $db->prepare("INSERT INTO user_account (no_user_account, name, nfp_method, age, login_email, password, language, research, email_verified_at) VALUES (?,?,?,?,?,?,?,?,NOW())");
$account->execute([2, "demo", 1, 1990, "demo.fr@moncycle.app", $hash, "FR", 0]);
$account->execute([3, "demo", 3, 1990, "demo.en@moncycle.app", $hash, "EN", 0]);
$account->execute([100, "Real_%One", 4, 1985, "real.one@example.org", $hash, "EN", 1]);
$account->execute([150, "Réal Two", 3, 1992, "real.two@example.org", $hash, "FR", 0]);

$setting = $db->prepare("INSERT INTO user_setting (no_user_account, name, value_int, value_str) VALUES (?,?,?,?)");
foreach ([[100, "totp_state", 2, null], [100, "totp_secret", null, "JBSWY3DPEHPK3PXP"], [100, "notification_emails", null, "a@b.org;c@d.org"],
    [100, "custom.some_key", null, "é%_"], [150, "auto_mail_export", 1, null]] as $row) $setting->execute($row);

$day = $db->prepare("INSERT INTO day_timeline (no_day, no_user_account, date_obs, day_not_observed, fc_bleeding, fc_mucus_sensation, fc_mucus_observation, stamp, temperature, observation_paused, comment, revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)");
$day->execute([1, 2, "2026-01-01", null, null, null, null, "R", null, null, "demo", 1]);
$day->execute([2, 3, "2026-01-01", null, "H,M", "6", "C,K", "R", null, null, "demo", 1]);
$day->execute([10000, 100, "2026-02-01", null, null, "10DL", "K,L", "G", 36.55, null, str_repeat("é", 512), 7]);
$day->execute([10001, 100, "2026-02-02", null, null, null, null, "", null, 1, null, 2]);
$day->execute([10002, 150, "2026-03-01", 1, null, null, null, "Y", null, null, "c%_", 1]);

$cycle = $db->prepare("INSERT INTO cycle (no_user_account, no_day, nfp_method, comment, revision) VALUES (?,?,?,?,?)");
foreach ([[2, 1, 1, null, 1], [100, 10000, 4, str_repeat("é", 1024), 3]] as $row) $cycle->execute($row);

$label = $db->prepare("INSERT INTO day_description (no_day_description, no_user_account, name, type) VALUES (?,?,?,?)");
foreach ([[1, 2, "demo label", 1], [60, 100, "100% sure_", 2], [61, 100, "undefined", 0], [62, 150, "x", 1]] as $row) $label->execute($row);
$link = $db->prepare("INSERT INTO link_day_timeline_day_description (no_day, no_day_description) VALUES (?,?)");
foreach ([[1, 1], [10000, 60], [10000, 61], [10002, 62]] as $row) $link->execute($row);

$db->exec("INSERT INTO auth_token (no_user_account, name, scope, expire, auth_token_str, auth_token_prefix) VALUES (100, 'laptop', 2, 0, '" . str_repeat("a", 64) . "', 'aaaaa'), (150, 'phone', 1, 1, '" . str_repeat("b", 64) . "', 'bbbbb')");
$db->exec("INSERT INTO login_attempt_ip (ip_address) VALUES ('1.2.3.4'), ('2001:db8::1')");

foreach (["user_account", "user_setting", "day_timeline", "cycle", "day_description", "link_day_timeline_day_description", "auth_token"] as $table) {
    echo "  v16 $table: ", $db->query("SELECT COUNT(*) FROM `$table`")->fetchColumn(), " rows\n";
}
