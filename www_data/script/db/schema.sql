SET NAMES utf8mb4;

CREATE TABLE `user_account` (
  `no_user_account` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `name` varchar(255) COLLATE utf8mb4_bin NOT NULL,
  `nfp_method` smallint(5) unsigned NOT NULL DEFAULT 1,
  `age` smallint(5) unsigned NOT NULL,
  `login_email` varchar(255) COLLATE utf8mb4_bin NOT NULL,
  `password` varchar(255) COLLATE utf8mb4_bin NOT NULL,
  `language` varchar(2) COLLATE utf8mb4_bin NOT NULL,
  `nb_connection_attempts` smallint(5) unsigned NOT NULL DEFAULT 0,
  `last_failed_attempt` timestamp NULL DEFAULT NULL,
  `research` tinyint(1) unsigned NOT NULL DEFAULT 0,
  `user_enabled` tinyint(1) unsigned NOT NULL DEFAULT 1,
  `is_inactive` tinyint(1) unsigned NOT NULL DEFAULT 0,
  `last_auth_date` timestamp NULL DEFAULT NULL,
  `inscription_date` timestamp NOT NULL DEFAULT current_timestamp(),
  `last_password_change` timestamp NULL DEFAULT NULL,
  `register_comment` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
  `last_write_client_UTC` timestamp NULL DEFAULT NULL,
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  `email_verified_at` timestamp NULL DEFAULT NULL,
  `email_token_hash` char(64) COLLATE utf8mb4_bin DEFAULT NULL,
  `email_token_purpose` tinyint(1) unsigned DEFAULT NULL,
  `email_token_expires_at` timestamp NULL DEFAULT NULL,
  `email_token_new_email` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
  `terms_accepted_at` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`no_user_account`),
  UNIQUE KEY `login_email` (`login_email`),
  UNIQUE KEY `email_token_hash` (`email_token_hash`),
  KEY `inscription_date` (`inscription_date`),
  KEY `email_verified_at_inscription_date` (`email_verified_at`,`inscription_date`)
) ENGINE=InnoDB AUTO_INCREMENT=100 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `user_setting` (
  `no_user_setting` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `no_user_account` bigint(20) unsigned NOT NULL,
  `name` varchar(255) COLLATE utf8mb4_bin NOT NULL,
  `value_int` int(11) DEFAULT NULL,
  `value_str` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
  `date_creation` timestamp NOT NULL DEFAULT current_timestamp(),
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  PRIMARY KEY (`no_user_setting`),
  UNIQUE KEY `unique_user_account_and_name` (`no_user_account`,`name`),
  CONSTRAINT `fk_user_setting_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `day_timeline` (
  `no_day` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `no_user_account` bigint(20) unsigned NOT NULL,
  `date_obs` date NOT NULL,
  `day_not_observed` tinyint(1) unsigned DEFAULT NULL,
  `fc_bleeding` set('VH','H','M','L','VL') COLLATE utf8mb4_bin DEFAULT NULL,
  `fc_bleeding_brown` tinyint(1) unsigned DEFAULT NULL,
  `fc_mucus_sensation` set('0','2','2W','4','6','8','10','10DL','10SL','10WL') COLLATE utf8mb4_bin DEFAULT NULL,
  `fc_mucus_observation` set('B','C','G','K','P','Y','R','L') COLLATE utf8mb4_bin DEFAULT NULL,
  `fc_number_observations` set('X1','X2','X3','AD') COLLATE utf8mb4_bin DEFAULT NULL,
  `fc_pain` set('AP','RAP','LAP') COLLATE utf8mb4_bin DEFAULT NULL,
  `fc_arrow` varchar(1) COLLATE utf8mb4_bin DEFAULT NULL,
  `stamp` varchar(3) COLLATE utf8mb4_bin NOT NULL,
  `temperature` decimal(4,2) unsigned DEFAULT NULL,
  `time_temp_taken` time DEFAULT NULL,
  `is_peak` tinyint(1) unsigned DEFAULT NULL,
  `counter_start` tinyint(1) unsigned DEFAULT NULL,
  `intercourse` tinyint(1) unsigned DEFAULT NULL,
  `observation_paused` tinyint(1) unsigned DEFAULT NULL,
  `comment` varchar(512) COLLATE utf8mb4_bin DEFAULT NULL,
  `last_write_client_UTC` timestamp NULL DEFAULT NULL,
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  `revision` int(10) unsigned NOT NULL DEFAULT 1,
  PRIMARY KEY (`no_day`),
  UNIQUE KEY `unique_user_account_and_date` (`no_user_account`,`date_obs`),
  KEY `user_account_last_write_date` (`no_user_account`,`last_write_db`,`date_obs`),
  KEY `user_account_paused_date` (`no_user_account`,`observation_paused`,`date_obs`),
  KEY `date_obs_user_account` (`date_obs`,`no_user_account`),
  CONSTRAINT `fk_day_timeline_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=10000 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- A cycle starts on the day_timeline row of its first day (no_day, of the same account). Its type is an nfp_method id, as user_account's.
-- `no_day`: one cycle a day, and the join from a day to the cycle it starts. `user_account`: the cycles of an account (a sync, a list).
CREATE TABLE `cycle` (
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
  KEY `user_account` (`no_user_account`),
  CONSTRAINT `fk_cycle_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE,
  CONSTRAINT `fk_cycle_day_timeline` FOREIGN KEY (`no_day`) REFERENCES `day_timeline` (`no_day`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `auth_token` (
  `no_auth_token` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `no_user_account` bigint(20) unsigned NOT NULL,
  `name` varchar(256) COLLATE utf8mb4_bin NOT NULL,
  `scope` tinyint(1) unsigned NOT NULL DEFAULT 2,
  `expire` tinyint(1) unsigned NOT NULL DEFAULT 0,
  `date_expire` timestamp NULL DEFAULT NULL,
  `date_creation` timestamp NOT NULL DEFAULT current_timestamp(),
  `date_use` timestamp NULL DEFAULT NULL,
  `user_agent` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
  `user_agent_use` varchar(255) COLLATE utf8mb4_bin DEFAULT NULL,
  `ip_address` varchar(45) COLLATE utf8mb4_bin DEFAULT NULL,
  `ip_address_use` varchar(45) COLLATE utf8mb4_bin DEFAULT NULL,
  `auth_token_str` varchar(512) COLLATE utf8mb4_bin NOT NULL,
  `auth_token_prefix` varchar(5) COLLATE utf8mb4_bin DEFAULT NULL,
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  PRIMARY KEY (`no_auth_token`),
  UNIQUE KEY `auth_token_str` (`auth_token_str`),
  UNIQUE KEY `unique_user_account_and_prefix` (`no_user_account`,`auth_token_prefix`),
  CONSTRAINT `fk_auth_token_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=5 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `login_attempt_ip` (
  `no_login_attempt_ip` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `ip_address` varchar(45) COLLATE utf8mb4_bin NOT NULL,
  `date_attempt` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`no_login_attempt_ip`),
  KEY `ip_address_date_attempt` (`ip_address`,`date_attempt`),
  KEY `date_attempt` (`date_attempt`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `day_description` (
  `no_day_description` bigint(20) unsigned NOT NULL AUTO_INCREMENT,
  `no_user_account` bigint(20) unsigned NOT NULL,
  `name` varchar(256) COLLATE utf8mb4_bin NOT NULL,
  `type` tinyint(1) unsigned NOT NULL DEFAULT 0,
  `last_write_client_UTC` timestamp NULL DEFAULT NULL,
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  PRIMARY KEY (`no_day_description`),
  UNIQUE KEY `unique_user_account_and_name` (`no_user_account`,`name`),
  CONSTRAINT `fk_day_description_user_account` FOREIGN KEY (`no_user_account`) REFERENCES `user_account` (`no_user_account`) ON DELETE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=50 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `link_day_timeline_day_description` (
  `no_day` bigint(20) unsigned NOT NULL,
  `no_day_description` bigint(20) unsigned NOT NULL,
  `last_write_db` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE current_timestamp(),
  PRIMARY KEY (`no_day`,`no_day_description`),
  KEY `no_day_description` (`no_day_description`),
  CONSTRAINT `fk_link_day_timeline` FOREIGN KEY (`no_day`) REFERENCES `day_timeline` (`no_day`) ON DELETE CASCADE,
  CONSTRAINT `fk_link_day_description` FOREIGN KEY (`no_day_description`) REFERENCES `day_description` (`no_day_description`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE `key_value` (
  `key` varchar(255) NOT NULL,
  `value` bigint(20) unsigned DEFAULT NULL,
  PRIMARY KEY (`key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- 'schema_version' must be APP_VERSION (constants.php): the code serves nothing from a database that says another number.
INSERT INTO `key_value` (`key`, `value`) VALUES
('schema_version',	16);
