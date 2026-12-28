-- v16 to v17.
-- Schema changes of v17 go here, above the version line, each ALTER TABLE with its ALGORITHM (INSTANT, or INPLACE with LOCK=NONE),
-- and in script/db/schema.sql as well.
--
-- MariaDB commits at every ALTER TABLE, so a run that stops half way leaves a half migrated database, and the Docker entrypoint
-- runs the migration again at every start. Every statement here is therefore safe to run twice (IF EXISTS / IF NOT EXISTS): a second
-- run finishes what the first one left. A statement ends with ";" at the end of a line (upgrade_run_sql() splits the file there).

-- The demo accounts take their address under the app's new name (demo.sql). IGNORE: an account that already holds the address must
-- not stop the upgrade.
UPDATE IGNORE `user_account` SET `login_email` = 'demo.fr@laetitia.app' WHERE `no_user_account` = 2 AND `login_email` = 'demo.fr@moncycle.app';
UPDATE IGNORE `user_account` SET `login_email` = 'demo.en@laetitia.app' WHERE `no_user_account` = 3 AND `login_email` = 'demo.en@moncycle.app';

-- The method is each cycle's alone (cycle.nfp_method): the account's goes. An account with no cycle yet makes its choice again with
-- its first one.
ALTER TABLE `user_account`
DROP COLUMN IF EXISTS `nfp_method`,
ALGORITHM=INSTANT;

-- The version of the schema, which the code checks at every request (APP_VERSION, constants.php): a database that says another
-- number is not served (503 schema_mismatch). Every migration ends by setting it to its own number.
INSERT INTO `key_value` (`key`, `value`) VALUES ('schema_version', 17) ON DUPLICATE KEY UPDATE `value` = 17;
