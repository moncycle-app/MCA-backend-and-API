# Upgrading

Migrations are `www_data/script/migration/vN-1_to_vN.sql`, with a `.php` runner when data has to move too. They run in order,
one version at a time, and the app runs them for you at start-up.

- [Procedure](#procedure)
- [The version of the schema](#the-version-of-the-schema)
- [From v14 to v15](#from-v14-to-v15)
- [From v15 to v16](#from-v15-to-v16)
- [From v16 to v17](#from-v16-to-v17)

## Procedure

1. **Dump the database** (`mariadb-dump`) and try the migration on a copy: time it and read its output. MariaDB commits at every
   `ALTER TABLE`, so a run that fails half way is undone by restoring the dump. The v15 to v16 migration is the exception: each of its
   steps looks at what is already there, so after a failure (read the FIRST error in `docker logs`, later restarts repeat it) a second run
   finishes what the first left. Migrations before v16 are not like that: restore the dump.
2. **Keep users out meanwhile**: stop the old container, point the proxy away, or start the new one with `MAINTENANCE_MODE=true`
   (see [Maintenance mode](../README.md#maintenance-mode)).
3. **Start the new image.** At every start the entrypoint runs `script/auto_upgrade.php`: if the database is behind
   `APP_VERSION`, it runs the migrations that lead to it. The output is in `docker logs`.
   - In `MAINTENANCE_MODE` it is skipped. Run it by hand: `docker exec <container> php /var/www/html/script/auto_upgrade.php`.
   - Without Docker: `php www_data/script/auto_upgrade.php` (reads `config.php`; `--wait=SECONDS` waits for a database that is starting).
   - A database newer than the code, or one no migration leads from, makes it exit with status 1 and change nothing.
4. **Without Docker, add the new settings to your `config.php`.** Copy them from `config.exemple.php` (for v15: `MAINTENANCE_MODE`,
   `COOKIE_SAMESITE`, `WEB_APP_ORIGINS`, `TRUSTED_PROXIES`, `NEWS_URL`, `TERMS_OF_SERVICE_URL`, `SERVER_MESSAGES`, `DEMO_ENABLED`, `CAPTCHA_SECRET` and the
   `LOGIN_*` ones). A missing one is a fatal "Undefined constant". The Docker image reads its environment and needs nothing.
5. **Check**: sign in, write a day, export it, sign out, and look for `system.exception` in the log.

## The version of the schema

The row `schema_version` of `key_value` says which migration the database is at. `schema.sql` creates it and every migration ends by
setting it:

```sql
UPDATE key_value SET value = N WHERE `key` = 'schema_version';
```

On every request the code compares it with `APP_VERSION` ([`constants.php`](../www_data/constants.php)), the app's version: the two
are the same number, so a release that changes no table still ships a migration that sets the row. A database at another number is
served nothing: every endpoint answers `503 schema_mismatch` (except `GET /api/v3/server_info`, which opens no database).

Only `auto_upgrade.php` reads this row to decide what to run, so do not run a migration by hand. It starts from the version found
(a database with the old `cle_valeur` table is v14), runs one `vN-1_to_vN` at a time up to `APP_VERSION`, and checks the row after each.
A server lock keeps two containers started together from both migrating.

## From v14 to v15

A large migration. It renames tables and columns to English, moves the `sensation` text of each day into `description` rows,
hashes session tokens, stores login addresses in lower case and merges descriptions that are equal once trimmed and lower-cased.
Its output says what it did and why.

**Accounts whose addresses differ only by case** (`Alice@X.test` and `alice@x.test`) become one. The script keeps the enabled account,
then the one that has signed in, then the one with more days, then the most recently used, then the oldest. For each other account:

- if the two hold no day on the same date, its days are merged into the kept account (which keeps its own settings, password and sessions);
- otherwise it is deleted with its days and tokens.

A `REVIEW` line marks a merge that drops the settings of a more recently used account, and a deletion that takes days with it. Read
those on the copy from step 1.

**Also:**

- Tokens get a `prefix` (first 5 characters), a scope, an optional expiry, and the user agent and address of their client. Two tokens
  of one account that start alike leave the second one with no prefix (a `REVIEW` line says so): it can only be revoked with `others=true`.
- The captcha leaves the database. Set `CAPTCHA_SECRET` ([security.md](security.md#the-captcha)).
- `user_account` gets the columns for links by e-mail; every existing account is marked as verified.
- `email1` becomes `login_email`, `email2` becomes `notification_emails` (a list separated by `;`).

**API clients** written for v14 must be updated: the contract was reshaped and moved under `/api/v2/` (the old addresses answer 404).
Start with the introduction of [`laetitia_open_api.yaml`](../www_data/api/laetitia_open_api.yaml) and `GET /api/v3/server_info`.

## From v15 to v16

`script/migration/v15_to_v16` (run by the entrypoint, or `php script/auto_upgrade.php`): take a dump first.

- The settings that are not needed to open an account move to a new table, `user_setting` (one row per account and name): `timeline_asc`,
  `auto_mail_export`, `notification_emails` and the two-factor state and secret (`totp_state`, `totp_secret`). Their columns are dropped from
  `user_account`, with `sponsor`. Values are copied, not reset. A list of notification addresses longer than 255 characters (the new limit)
  keeps the addresses that fit; the migration prints the accounts concerned.
- The tables `description` and `link_day_timeline_description` become `day_description` and `link_day_timeline_day_description`
  (`no_description` is `no_day_description`).
- The API is served under `/api/v3/`; `/api/v2/` answers 404. The proxy, the health check and the web app must use the new address.
  `GET /account` changes shape: see the YAML.
- `autoMailExport` (`auto_mail_export`) now defaults to **off**: an account without a row gets no cycle export by mail. Migrated accounts keep their stored value; accounts created from now on start with no mail, unless `POST /register` sends `autoMailExport: true` (optional).
- **PHP 8.5.** The image is built on it; without Docker, install it first (`composer install` refuses an older one).
- **The database and the mail server are one string each**, and the old settings are not read any more:

  | Before | Now |
  |---|---|
  | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_ID` | `DB_DSN=mysql:host=HOST;port=PORT;dbname=NAME;user=ID` |
  | `SMTP_HOST`, `SMTP_PORT`, `SMTP_MAIL` | `SMTP_URL=smtps://MAIL@HOST:PORT`, the `@` of the address written `%40` |

  `DB_PASSWORD_FILE` and `SMTP_PASSWORD_FILE` do not change, nor do the secret files. A container started with the old settings has no database:
  it stops at `db_init` with "the setting DB_DSN is empty". `CREATION_COMPTE` and `CONNEXION_COMPTE` are gone: use `REGISTRATION_ENABLED`
  and `LOGIN_ENABLED`.
- **The FertilityCare note is split into a column per part** (`day_timeline.fc_score` is dropped). The note is cut at its spaces and a word goes
  to the parts only when the whole of it reads as codes of the notation ("8KL", "C/K", "X2"). Anything else ("12KL", "H+", words of the user's)
  is added under the day's comment, after "Note FC d'origine : ", and the day is sent again by the next sync. A lone letter or number in the middle
  of a sentence ("à 6 h") stays with it. The migration says how many days are concerned.
- **Every id becomes a `BIGINT UNSIGNED`.** That rewrites the tables: `day_timeline` took about a minute for 7 million days (on a laptop, time it on
  your copy, step 1), and writes wait meanwhile. Stay in maintenance. The disk needs room for a second copy of each table during the rewrite.
- **Account ids under 100 are kept for the demo accounts**, and new accounts start at 100. A real account under 100 moves after the last id
  in use, with its days, cycles, labels, settings and sessions: nobody is signed out. Its `userId` (API, and `identifier` of the NFP file)
  changes, so a client that keeps data by `userId` takes it for another account, and log lines from before name it by its old id.
- **New keys** make the reads of a sync and of the cron answer from an index. For 7.4 million days, the 15-year account: a sync's list of written dates went from 200 ms to 0.07 ms,
  its cycles from 160 ms to 0.09 ms, the cron's list of inactive accounts from 110 s to 2 s. They cost disk (the keys of `day_timeline` went from 343 MB to 1.1 GB, ids included) and
  about 10 % on a write of a day.
- Foreign keys and keys get the names of `schema.sql`, whatever a database came through. A label with no account, which nothing could show, is deleted (the
  migration says how many), and `auth_token.contry_code`, which nothing wrote, is dropped.
- **Every database connection is on UTC** (`SET time_zone = '+00:00'`, made once when it opens), and `syncTimestamp` is read from
  `UTC_TIMESTAMP()`. v15 read the clock in the zone of the database server and told it as UTC (a `Z`), which is the same thing only on
  a server that runs on UTC (the official `mariadb` image does). The migration says which one yours was and changes no row: the `TIMESTAMP`
  columns hold UTC whatever the zone. On a server east of UTC, a `syncTimestamp` a client saved before the upgrade is ahead of the real
  time by the offset, so its first sync can miss what another device wrote in that interval; a full sync (no `since`) settles it.
- The setting `dateFormat` is gone from `/api/v3/account`: the API refuses it (`400 validation_failed`) and no longer lists it. Use `dateOrder`.
- **Token lifetime and delivery** (additive, nothing breaks): `POST /token` takes `expiresInMinutes` (1 to 525600) and `tokenDelivery`
  (`body`, the default, or `cookie`: the token is then in the cookie only). The session cookie now expires with its token (it used to last 5 years). The new setting **`COOKIE_HOST_PREFIX`** (off) names the
  cookie `__Host-MONCYCLEAPP_TOKEN`: turn it on only once the firewall in front accepts that name; nobody is signed out either way. Without Docker,
  copy it from `config.exemple.php` into your `config.php`, or the app stops on an undefined constant.

**Reading the output.** About 40 lines whatever the size of the database, one per step, each with the seconds it took (`[+1.2s]`): the rows of
every table before and after (what the steps deleted is the difference), the zone of the server, the notes and lists that were changed (a list
names its first 8 accounts or days, then "+N more"), and each statement of `v15_to_v16.sql` as `sql 4/25 ...`. A failure is one line,
`v15_to_v16 stopped in step "..." after Ns: <error of the server>`: the step tells what was running (the numbered `sql n/25` is the n-th
statement of the file), and the line is the same in `docker logs`. Fix the cause and run it again: this migration finishes what it left
(tested by stopping it after each of its 25 statements, and by killing its connection in the middle of the note split: the database
ends the same as after one clean run). On a 61 MB copy (315 000 days, 130 000 FertilityCare notes) it takes 14 seconds, 11 of them the notes.

## From v16 to v17

`script/migration/v16_to_v17` gives the two demo accounts their new address, drops `user_account.nfp_method` (instant) and sets the
version of the schema.

v17 adds a demo account in Spanish, German, Italian, Polish and Portuguese (ids 4 to 8). With `DEMO_ENABLED` they appear at the next
hourly reset, or at once with `php demo_reset.php`; until then the demo button fails in those languages.

**The method (cervical mucus or FertilityCare, with or without temperature) is each cycle's, no longer the account's.** This one breaks
`/api/v3`, so upgrade the web app with the server and update the other clients:

- `POST /register` and `POST /account` refuse `method` and `temperatureTracking` (`400 validation_failed`), and `GET /account` no longer
  has them. `meta.currentCycleUpdated` and `409 cycle_finished` are gone.
- `POST /cycle` takes `method` and `temperatureTracking` (optional), and `POST /cycle/{id}` changes them on any cycle, finished or not.
- A new cycle takes the type its first day had (that of the cycle before it, also when a cycle is split in two). The first cycle of an
  account is cervical mucus without temperature unless `POST /cycle` says otherwise.
- Cycles keep their type. **An account with days and no cycle** keeps its days but not its method: it chooses again with its first cycle.
  To know how many are concerned, count them **before** the upgrade:

```sql
SELECT u.`nfp_method`, COUNT(*) FROM `user_account` u
WHERE EXISTS (SELECT 1 FROM `day_timeline` d WHERE d.`no_user_account` = u.`no_user_account`)
  AND NOT EXISTS (SELECT 1 FROM `cycle` c WHERE c.`no_user_account` = u.`no_user_account`)
GROUP BY u.`nfp_method`;
```

The app is renamed **Laetitia** in v17. Before and after the upgrade:

- **Firewall first.** The session cookie is now `LAETITIA_TOKEN` and the contract's file `laetitia_open_api.yaml`: a firewall that names
  the old ones must accept the new ones before the server is upgraded.
- **Nobody is signed out** on the same domain: the former `MONCYCLEAPP_TOKEN` cookie is read and renamed. A browser never sends a cookie,
  nor the web app's local copy with its unsent changes, to a new domain.
- **Set `APP_URL`** (and the terms of service addresses) if you relied on the defaults: they are now on `laetitia.app`.
- The former demo addresses (`demo.fr@moncycle.app`, `demo.en@moncycle.app`) still sign in.
- Export files are named `laetitia_<date>`. `script/stat.php` prints `laetitia_` metrics, and the `moncycle_app_` ones as before.
