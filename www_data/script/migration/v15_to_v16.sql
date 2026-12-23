-- v15 to v16.
-- Schema changes of v16 go here, each ALTER TABLE with its ALGORITHM (INSTANT, or INPLACE with LOCK=NONE).
--
-- MariaDB commits at every ALTER TABLE, so a run that stops half way leaves a half migrated database, and the Docker entrypoint
-- runs the migration again at every start. Every statement here is therefore safe to run twice (IF EXISTS / IF NOT EXISTS, a
-- statement that rewrites a table is atomic): a second run finishes what the first one left. v15_to_v16.php has done what is not
-- in this file (the table renames, the foreign keys dropped, the orphan rows deleted, the FertilityCare columns).

-- v15 mailed in French whatever the language stored: an account on the default (EN) or with none chose no other language, so it keeps
-- getting French; one that picked another language keeps it.
UPDATE `user_account` SET `language` = 'FR' WHERE `language` IN ('EN', '');

-- Every id is a BIGINT UNSIGNED: an id is never given twice, so MEDIUMINT (16.7 million days, all accounts together) would run out. Changing the
-- type rewrites the table (no INPLACE for it), so each table is rewritten once, with its keys of v16 in the same statement. v15_to_v16.php has
-- dropped the foreign keys; a table comes after the one it refers to, and gets its foreign keys back here. Run in maintenance.
--
-- The keys of v16 serve the reads of every sync and of the cron, read from the index alone. Gone are the ones that repeat the start of a longer key
-- (no_user_account, no_day), which is enough for their foreign key. A database that came through v14 has some of them under their old French
-- names: IF EXISTS, so that every database ends up as schema.sql.
ALTER TABLE `user_account`
MODIFY `no_user_account` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
ADD KEY IF NOT EXISTS `inscription_date` (`inscription_date`),
ADD KEY IF NOT EXISTS `email_verified_at_inscription_date` (`email_verified_at`,`inscription_date`),
ALGORITHM=COPY, LOCK=SHARED;

ALTER TABLE `day_description`
CHANGE IF EXISTS `no_description` `no_day_description` bigint(20) unsigned NOT NULL AUTO_INCREMENT FIRST,
MODIFY `no_user_account` bigint(20) unsigned NOT NULL,
DROP KEY IF EXISTS `no_user_account`,
ADD CONSTRAINT `fk_day_description_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE,
ALGORITHM=COPY, LOCK=SHARED;

-- date_obs loses its default: a date of zeros never was a day, and every insert gives one.
ALTER TABLE `day_timeline`
MODIFY `no_day` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
MODIFY `no_user_account` bigint(20) unsigned NOT NULL,
ALTER `date_obs` DROP DEFAULT,
DROP KEY IF EXISTS `no_user_account`,
DROP KEY IF EXISTS `date_obs`,
DROP KEY IF EXISTS `no_compte`,
RENAME KEY IF EXISTS `unique_compte_and_date` TO `unique_user_account_and_date`,
ADD KEY IF NOT EXISTS `user_account_last_write_date` (`no_user_account`,`last_write_db`,`date_obs`),
ADD KEY IF NOT EXISTS `user_account_paused_date` (`no_user_account`,`observation_paused`,`date_obs`),
ADD KEY IF NOT EXISTS `date_obs_user_account` (`date_obs`,`no_user_account`),
ADD CONSTRAINT `fk_day_timeline_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE,
ALGORITHM=COPY, LOCK=SHARED;

-- contry_code: nothing ever wrote it.
ALTER TABLE `auth_token`
MODIFY `no_auth_token` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
MODIFY `no_user_account` bigint(20) unsigned NOT NULL,
DROP IF EXISTS `contry_code`,
DROP KEY IF EXISTS `no_user_account`,
DROP KEY IF EXISTS `no_compte`,
RENAME KEY IF EXISTS `jetton_str` TO `auth_token_str`,
ADD CONSTRAINT `fk_auth_token_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE,
ALGORITHM=COPY, LOCK=SHARED;

-- date_attempt: the daily purge, which would otherwise lock the whole table while it reads it, when an attack has filled it.
ALTER TABLE `login_attempt_ip`
MODIFY `no_login_attempt_ip` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
ADD KEY IF NOT EXISTS `date_attempt` (`date_attempt`),
ALGORITHM=COPY, LOCK=SHARED;

-- A link is its two ids: the unique key was the row's identity already, it now says so.
ALTER TABLE `link_day_timeline_day_description`
MODIFY `no_day` bigint(20) unsigned NOT NULL,
CHANGE IF EXISTS `no_description` `no_day_description` bigint(20) unsigned NOT NULL AFTER `no_day`,
MODIFY `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
DROP KEY IF EXISTS `no_day`,
DROP KEY IF EXISTS `unique_day_timeline_and_description`,
RENAME KEY IF EXISTS `no_description` TO `no_day_description`,
DROP KEY IF EXISTS `PRIMARY`,
ADD PRIMARY KEY (`no_day`,`no_day_description`),
ADD CONSTRAINT `fk_link_day_timeline` FOREIGN KEY (`no_day`) REFERENCES `day_timeline` (`no_day`) ON DELETE CASCADE,
ADD CONSTRAINT `fk_link_day_description` FOREIGN KEY (`no_day_description`) REFERENCES `day_description` (`no_day_description`) ON DELETE CASCADE,
ALGORITHM=COPY, LOCK=SHARED;

-- The settings that are not needed to create or to open an account (one row per account and name; no row = the default of
-- constants.php), the two-factor authentication, and the keys the apps of third parties keep for their user. A number is in
-- value_int, a text in value_str (the name tells which). The foreign key is added apart: v15_to_v16.php drops every one before this
-- file runs, so a table left by an earlier run has none.
CREATE TABLE IF NOT EXISTS `user_setting` (
  `no_user_setting` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `no_user_account` bigint(20) unsigned NOT NULL,
  `name` varchar(255) COLLATE utf8mb4_bin NOT NULL,
  `value_int` int(11) DEFAULT NULL,
  `value_str` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
  `date_creation` timestamp NOT NULL DEFAULT current_timestamp(),
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  PRIMARY KEY (`no_user_setting`),
  UNIQUE KEY `unique_user_account_and_name` (`no_user_account`,`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

ALTER TABLE `user_setting`
ADD CONSTRAINT `fk_user_setting_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE,
ALGORITHM=COPY, LOCK=SHARED;

-- The columns copied here are dropped just below: once they are gone the copy was done, and a second run must not read them.
BEGIN NOT ATOMIC
  IF EXISTS (SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'user_account' AND COLUMN_NAME = 'timeline_asc') THEN
    INSERT INTO `user_setting` (`no_user_account`, `name`, `value_int`)
    SELECT `no_user_account`, 'timeline_asc', `timeline_asc` FROM `user_account`
    ON DUPLICATE KEY UPDATE `value_int` = VALUES(`value_int`);

    INSERT INTO `user_setting` (`no_user_account`, `name`, `value_int`)
    SELECT `no_user_account`, 'auto_mail_export', `auto_mail_export` FROM `user_account`
    ON DUPLICATE KEY UPDATE `value_int` = VALUES(`value_int`);

    INSERT INTO `user_setting` (`no_user_account`, `name`, `value_str`)
    SELECT `no_user_account`, 'notification_emails', `notification_emails` FROM `user_account`
    WHERE `notification_emails` IS NOT NULL AND `notification_emails` <> ''
    ON DUPLICATE KEY UPDATE `value_str` = VALUES(`value_str`);

    INSERT INTO `user_setting` (`no_user_account`, `name`, `value_int`)
    SELECT `no_user_account`, 'totp_state', `totp_state` FROM `user_account` WHERE `totp_state` IS NOT NULL
    ON DUPLICATE KEY UPDATE `value_int` = VALUES(`value_int`);

    INSERT INTO `user_setting` (`no_user_account`, `name`, `value_str`)
    SELECT `no_user_account`, 'totp_secret', `totp_secret` FROM `user_account` WHERE `totp_secret` IS NOT NULL
    ON DUPLICATE KEY UPDATE `value_str` = VALUES(`value_str`);
  END IF;
END;

ALTER TABLE `user_account`
DROP IF EXISTS `notification_emails`, DROP IF EXISTS `totp_state`, DROP IF EXISTS `totp_secret`, DROP IF EXISTS `timeline_asc`, DROP IF EXISTS `sponsor`, DROP IF EXISTS `auto_mail_export`,
ALGORITHM=INPLACE, LOCK=NONE;

-- (The comment of a day, 512 characters instead of 256, is widened by v15_to_v16.php, before the data steps: they may add to it.)

-- The FertilityCare note was one string that every read had to parse. v15_to_v16.php has added a column per part and filled them.
ALTER TABLE `day_timeline`
DROP IF EXISTS `fc_score`,
ALGORITHM=INSTANT;

-- union_sex becomes intercourse (a rename, same type and place; INSTANT; IF EXISTS makes a second run harmless).
ALTER TABLE `day_timeline`
CHANGE IF EXISTS `union_sex` `intercourse` tinyint(1) unsigned DEFAULT NULL,
ALGORITHM=INSTANT;

-- The version of a day, moved by one at each write of it (or of a label it carries): a client sends the one it saw as If-Match, and a
-- write made on an older version is refused (412 revision_mismatch). A day already stored was written once at least: 1.
ALTER TABLE `day_timeline`
ADD COLUMN IF NOT EXISTS `revision` int(10) unsigned NOT NULL DEFAULT 1,
ALGORITHM=INSTANT;

-- A cycle is a row of its own, on the day_timeline row of its first day, with a type (an nfp_method id, as user_account's) and a comment.
-- `no_day`: one cycle a day, and the join from a day to the cycle it starts. `user_account`: the cycles of an account. The
-- foreign keys are added apart, as user_setting's: v15_to_v16.php drops every one before this file runs.
CREATE TABLE IF NOT EXISTS `cycle` (
  `no_cycle` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `no_user_account` bigint(20) unsigned NOT NULL,
  `no_day` bigint(20) unsigned NOT NULL,
  `nfp_method` smallint(5) unsigned NOT NULL,
  `comment` varchar(1024) COLLATE utf8mb4_bin DEFAULT NULL,
  `last_write_client_UTC` timestamp NULL DEFAULT NULL,
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  `revision` int(10) unsigned NOT NULL DEFAULT 1,
  PRIMARY KEY (`no_cycle`),
  UNIQUE KEY `no_day` (`no_day`),
  KEY `user_account` (`no_user_account`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

ALTER TABLE `cycle`
ADD CONSTRAINT `fk_cycle_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE,
ADD CONSTRAINT `fk_cycle_day_timeline` FOREIGN KEY (`no_day`) REFERENCES `day_timeline` (`no_day`) ON DELETE CASCADE,
ALGORITHM=COPY, LOCK=SHARED;

-- One cycle per day flagged cycle_1st_day, with the account's method of today as its type (no earlier one was kept) and the day's moments.
-- The flag is dropped just below: once it is gone the copy was done; a second run before that copies only the days not copied yet.
BEGIN NOT ATOMIC
  IF EXISTS (SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'day_timeline' AND COLUMN_NAME = 'cycle_1st_day') THEN
    INSERT INTO `cycle` (`no_user_account`, `no_day`, `nfp_method`, `last_write_client_UTC`, `last_write_db`)
    SELECT dt.no_user_account, dt.no_day, u.nfp_method, dt.last_write_client_UTC, dt.last_write_db
    FROM day_timeline AS dt JOIN user_account AS u ON u.no_user_account = dt.no_user_account
    WHERE dt.cycle_1st_day = 1 AND NOT EXISTS (SELECT 1 FROM `cycle` AS cy WHERE cy.no_day = dt.no_day)
    ORDER BY dt.no_user_account, dt.date_obs;
  END IF;
END;

-- The first days are known from the cycle table only: the flag goes, and the key a database may have of it. No row changes: no copy.
ALTER TABLE `day_timeline`
DROP KEY IF EXISTS `user_account_cycle_1st_day_date`,
ALGORITHM=INPLACE, LOCK=NONE;

ALTER TABLE `day_timeline`
DROP COLUMN IF EXISTS `cycle_1st_day`,
ALGORITHM=INSTANT;

-- The demo accounts (2 = FR, 3 = EN, script/db/demo.sql) are made again: one a language, 500 days each, with ids that are given, not
-- counted. The first 10000 ids of day_timeline are theirs (the counter starts at 10000), so the days of real accounts that sit in that range
-- move above every id in use (the cycles and the links that name them with them: ids are in no API, no client keeps one). The old demo
-- rows go (every row of an account goes with it); the hourly script/demo_reset.php loads the new ones when DEMO_ENABLED. A second run
-- moves nothing: no day of a real account is left under 10000. last_write_db is set to itself: a day that only changes its id says
-- nothing new, so no sync sends it again.
DELETE FROM `user_account` WHERE `no_user_account` IN (2, 3) AND `login_email` IN ('demo.bl@moncycle.app', 'demo.fc@moncycle.app');

-- The account ids under 100 are the demo accounts' too (the counter starts at 100): a real account that sits there moves above every
-- id in use, with every row that names it, in one transaction. Its sessions and links stay good; its `userId`, as the API and the NFP
-- file tell it, changes. A second run moves nothing.
BEGIN NOT ATOMIC
  DECLARE `account_shift` bigint(20) unsigned;
  IF EXISTS (SELECT 1 FROM `user_account` WHERE `no_user_account` < 100 AND `no_user_account` NOT IN (2, 3)) THEN
    SET `account_shift` = GREATEST(100, (SELECT MAX(`no_user_account`) FROM `user_account`) + 1);
    SET foreign_key_checks = 0;
    START TRANSACTION;
    UPDATE `user_setting` SET `no_user_account` = `no_user_account` + `account_shift`, `last_write_db` = `last_write_db` WHERE `no_user_account` < 100 AND `no_user_account` NOT IN (2, 3);
    UPDATE `day_timeline` SET `no_user_account` = `no_user_account` + `account_shift`, `last_write_db` = `last_write_db` WHERE `no_user_account` < 100 AND `no_user_account` NOT IN (2, 3);
    UPDATE `cycle` SET `no_user_account` = `no_user_account` + `account_shift`, `last_write_db` = `last_write_db` WHERE `no_user_account` < 100 AND `no_user_account` NOT IN (2, 3);
    UPDATE `auth_token` SET `no_user_account` = `no_user_account` + `account_shift`, `last_write_db` = `last_write_db` WHERE `no_user_account` < 100 AND `no_user_account` NOT IN (2, 3);
    UPDATE `day_description` SET `no_user_account` = `no_user_account` + `account_shift`, `last_write_db` = `last_write_db` WHERE `no_user_account` < 100 AND `no_user_account` NOT IN (2, 3);
    UPDATE `user_account` SET `no_user_account` = `no_user_account` + `account_shift`, `last_write_db` = `last_write_db` WHERE `no_user_account` < 100 AND `no_user_account` NOT IN (2, 3);
    COMMIT;
    SET foreign_key_checks = 1;
  END IF;
END;

-- An UPDATE does not move the counter: this puts it past the ids just given, 100 at least.
ALTER TABLE `user_account` AUTO_INCREMENT = 100, ALGORITHM=INPLACE, LOCK=NONE;

BEGIN NOT ATOMIC
  DECLARE `id_shift` bigint(20) unsigned;
  IF EXISTS (SELECT 1 FROM `day_timeline` WHERE `no_day` < 10000 AND `no_user_account` NOT IN (2, 3)) THEN
    SET `id_shift` = GREATEST(10000, (SELECT MAX(`no_day`) FROM `day_timeline`) + 1);
    SET foreign_key_checks = 0;
    START TRANSACTION;
    UPDATE `link_day_timeline_day_description` AS l JOIN `day_timeline` AS d ON d.`no_day` = l.`no_day`
      SET l.`no_day` = l.`no_day` + `id_shift`, l.`last_write_db` = l.`last_write_db` WHERE d.`no_day` < 10000 AND d.`no_user_account` NOT IN (2, 3);
    UPDATE `cycle` AS cy JOIN `day_timeline` AS d ON d.`no_day` = cy.`no_day`
      SET cy.`no_day` = cy.`no_day` + `id_shift`, cy.`last_write_db` = cy.`last_write_db` WHERE d.`no_day` < 10000 AND d.`no_user_account` NOT IN (2, 3);
    UPDATE `day_timeline` SET `no_day` = `no_day` + `id_shift`, `last_write_db` = `last_write_db` WHERE `no_day` < 10000 AND `no_user_account` NOT IN (2, 3);
    COMMIT;
    SET foreign_key_checks = 1;
  END IF;
END;

ALTER TABLE `day_timeline` AUTO_INCREMENT = 10000, ALGORITHM=INPLACE, LOCK=NONE;

-- The version of the schema, which the code checks at every request (APP_VERSION, constants.php): a database that says another
-- number is not served (503 schema_mismatch). Every migration ends by setting it to its own number.
INSERT INTO `key_value` (`key`, `value`) VALUES ('schema_version', 16) ON DUPLICATE KEY UPDATE `value` = 16;
