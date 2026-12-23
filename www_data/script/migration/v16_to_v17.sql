-- v16 to v17.
-- Schema changes of v17 go here, above the version line, each ALTER TABLE with its ALGORITHM (INSTANT, or INPLACE with LOCK=NONE),
-- and in script/db/schema.sql as well.
--
-- MariaDB commits at every ALTER TABLE, so a run that stops half way leaves a half migrated database, and the Docker entrypoint
-- runs the migration again at every start. Every statement here is therefore safe to run twice (IF EXISTS / IF NOT EXISTS): a second
-- run finishes what the first one left. A statement ends with ";" at the end of a line (upgrade_run_sql() splits the file there).

-- The version of the schema, which the code checks at every request (APP_VERSION, constants.php): a database that says another
-- number is not served (503 schema_mismatch). Every migration ends by setting it to its own number.
INSERT INTO `key_value` (`key`, `value`) VALUES ('schema_version', 17) ON DUPLICATE KEY UPDATE `value` = 17;
