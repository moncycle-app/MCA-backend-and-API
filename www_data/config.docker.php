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

// the fixed constants of the app (DB codes, vocabularies, limits, export layouts)
require_once __DIR__ . "/constants.php";

// the typed readers of the environment variables below (env_string, env_int, env_bool)
require_once __DIR__ . "/lib/env.php";

define("APP_URL", env_string("APP_URL", "https://tableau.moncycle.app/"));

// The database, as one PDO string: "mysql:host=db;port=3306;dbname=moncycle;user=moncycle". The password is in it (password=..., a ";" in it
// written ";;") or, better, in DB_PASSWORD. Each of the two can come from a Docker secret: DB_DSN_FILE, DB_PASSWORD_FILE.
define("DB_DSN", env_secret("DB_DSN"));
define("DB_PASSWORD", env_secret("DB_PASSWORD"));

// The mail server, as one URL: "smtps://login@host:465" (implicit TLS, the default port is 465) or "smtp://login@host:587" (STARTTLS, required).
// A login or password with a special character is percent-encoded (bonjour%40moncycle.app). The sender is the login, or ?from=address. The
// password is in the URL or, better, in SMTP_PASSWORD. Each of the two can come from a Docker secret: SMTP_URL_FILE, SMTP_PASSWORD_FILE.
define("SMTP_URL", env_secret("SMTP_URL"));
define("SMTP_PASSWORD", env_secret("SMTP_PASSWORD"));

define("REGISTRATION_ENABLED", env_bool("REGISTRATION_ENABLED", true));
define("LOGIN_ENABLED", env_bool("LOGIN_ENABLED", true));

// The two public demo accounts, one a language (ids 2 FR and 3 EN, script/db/demo.sql; the sign-in page has one button, which picks by language, and their
// password is "demo"). On: they can sign in, and script/demo_reset.php loads demo.sql every hour, which puts them back
// as it makes them (what a visitor wrote in them is lost). Off: nobody can sign in to them, their sessions stop
// working, and the cron leaves them alone. Off by default: an instance that is not the public one has no use for
// an account whose password is published.
define("DEMO_ENABLED", env_bool("DEMO_ENABLED", false));

// Maintenance: every endpoint of the API answers 503 "maintenance" before it reads or writes anything (the
// health check excepted: a container stuck "unhealthy" would be restarted), and script/cron.php refuses to run
// (exit status 1, `system.cron_ended` with ok:false and msg "maintenance"). The migration scripts do not look at it:
// they are run in maintenance.
define("MAINTENANCE_MODE", env_bool("MAINTENANCE_MODE", false));

define("CSV_SEP", env_string("CSV_SEP", ";"));

// Lines of the cervical mucus PDF chart: the grid of its table, the outline of a white stamp.
// PDF_CERVICAL_MUCUS_BORDERS=false draws a chart with no line at all. The FertilityCare grid is made of
// its lines and keeps them.
define("PDF_CERVICAL_MUCUS_BORDERS", env_bool("PDF_CERVICAL_MUCUS_BORDERS", true));

define("PHP_SECURE_COOKIES", env_bool("PHP_SECURE_COOKIES", true));

// The SameSite attribute of the session cookie: strict, lax or none (any case). Strict costs nothing while the
// web app and the API share an origin or sit on sibling subdomains of one site. A web app on another site needs
// lax (page navigations) or none (requests from scripts; only with PHP_SECURE_COOKIES, else it is lax).
define("COOKIE_SAMESITE", env_choice("COOKIE_SAMESITE", COOKIE_SAMESITE_VALUES, "strict"));

// Name the session cookie "__Host-MONCYCLEAPP_TOKEN" instead of "MONCYCLEAPP_TOKEN": a browser only keeps that name when the cookie is
// Secure, has Path=/ and no Domain, so a sibling subdomain cannot set or overwrite it. Takes effect only with PHP_SECURE_COOKIES. Off by
// default: a web application firewall in front may refuse any cookie name but MONCYCLEAPP_TOKEN, so it must accept this one first.
// Nobody is signed out when it is turned on or off: both names are read, and a browser with the old one gets the new one on its next call.
define("COOKIE_HOST_PREFIX", env_bool("COOKIE_HOST_PREFIX", false));

// The browser origins ("https://app.example.org", comma list) that may write to the API besides its own
// and APP_URL's: a staging site, a dev server, another front end. A write from any other origin is
// refused (403 cross_origin_refused). Empty: none.
define("WEB_APP_ORIGINS", env_origins("WEB_APP_ORIGINS"));

// The reverse proxies in front of the app (addresses or CIDR ranges, comma list). Only a request that
// comes from one of them has its X-Forwarded-For believed, to find the real client address (the login
// throttling and the log use it). Empty: every request is a client, whatever it sends.
define("TRUSTED_PROXIES", env_ip_ranges("TRUSTED_PROXIES"));

// The news banner of the web app: the https address of a JSON file ({"fr": {title, description, url, pubDate}, ...}) that the browser
// fetches and draws as text. Unset: Tech 4 Fertility's. Set empty: no banner. A dev server may be http://localhost:PORT/... The Docker
// image also reads it for the CSP (connect-src, server_conf/docker-entrypoint.sh).
define("NEWS_URL", getenv("NEWS_URL") === false ? "https://tech4fertility.org/latest-news.json" : trim(getenv("NEWS_URL")));

// The "important information" box of the web app (maintenance, update, incident; not the Tech 4 Fertility news): one plain text per
// language, SERVER_MESSAGE_EN, SERVER_MESSAGE_FR... (one variable per code of ACCOUNT_LANGUAGES). A language with no text shows the English
// one; no English text and no text for the language: no box. At most SERVER_MESSAGE_MAX_CHARS characters, no markup (drawn as text).
// GET /api/v3/server_info tells them as `importantMessages`.
define("SERVER_MESSAGES", env_language_texts("SERVER_MESSAGE"));

// The terms of service: https pages. The sign-up page shows one in an iframe, beside the box to tick, the account page links to it and
// GET /api/v3/server_info tells them to every client.
// TERMS_OF_SERVICE_URL is the default page, the one of every language that has none of its own (English on the official instance).
// TERMS_OF_SERVICE_URLS is a page per language, "fr=https://...,de=https://..." (language code in lower case): a new language is a new pair.
// Unset: the official instance's. Set empty: none (with both empty there is no page to show or link, the box stays required).
// The Docker image also reads them for the CSP (frame-src, server_conf/docker-entrypoint.sh).
define("TERMS_OF_SERVICE_URL", getenv("TERMS_OF_SERVICE_URL") === false ? "https://moncycle.app/en/term_of_service.html" : trim(getenv("TERMS_OF_SERVICE_URL")));
define("TERMS_OF_SERVICE_URLS", env_parse_language_urls(getenv("TERMS_OF_SERVICE_URLS") === false ? "fr=https://moncycle.app/ToS/term_of_service_fr.html" : getenv("TERMS_OF_SERVICE_URLS")));

// The password policy: a regex, without delimiters (PCRE, and JavaScript for the `pattern` of a form), that a new password must match. Empty
// or not a valid regex: the default, PASSWORD_POLICY_REGEX_DEFAULT of constants.php (10 characters at least, a lower case letter, an upper
// case letter, a digit). A new password is at most PASSWORD_MAX_CHARS (128) characters whatever the regex says. GET /api/v3/server_info tells the one in force.
define("PASSWORD_POLICY_REGEX", env_string("PASSWORD_POLICY_REGEX", PASSWORD_POLICY_REGEX_DEFAULT));

// Login brute-force defense. A value of 0 turns the feature it sets off.
// Failed attempts on an account older than this many minutes restart at 1 (0: they are not
// counted at all, so there is no captcha and no lockout); db_querie_update_login_failure() binds it too.
define("LOGIN_ATTEMPTS_DECAY_MINUTES", env_int("LOGIN_ATTEMPTS_DECAY_MINUTES", 60));
// Failed attempts on an account after which login asks for a captcha (0: never).
define("LOGIN_CAPTCHA_THRESHOLD", env_int("LOGIN_CAPTCHA_THRESHOLD", 3));
// ... after which a wrong password locks the account; the right one still logs in (0: never).
define("LOGIN_LOCKOUT_THRESHOLD", env_int("LOGIN_LOCKOUT_THRESHOLD", 15));
// Failed attempts from one IP, in the window of db_querie_count_login_attempt_ip(), before HTTP 429 (0: no limit).
define("LOGIN_IP_MAX_ATTEMPTS", env_int("LOGIN_IP_MAX_ATTEMPTS", 30));

// The biggest request body any endpoint takes, in bytes (the NFP file of /api/v3/import is the biggest one: 15 years of full days are
// about 7.7 MB). A body over it is refused with 413 file_too_large by PHP (lib/http.php) and, in the Docker image, by Apache before PHP starts.
// 1024 at least. Outside Docker, set post_max_size and the web server's own limit (LimitRequestBody, client_max_body_size) to the same
// number, and keep memory_limit about 6 times above it (docs/deployment.md). The Docker image reads this value at every start and puts it
// in Apache and php.ini: change the variable, restart the container.
define("REQUEST_BODY_MAX_BYTES", max(1024, env_int("REQUEST_BODY_MAX_BYTES", 10485760)));

// The key that signs the captcha challenges (lib/sec_captcha.php): at least 32 characters, random, secret. Empty or shorter:
// the captcha is closed, and register, recover_password and the login of an account that must answer one refuse with
// 503 captcha_unavailable. The Docker image makes one at start-up when none is given; a restart then only voids the
// challenges in flight, and several instances behind one address must share the same value.
define("CAPTCHA_SECRET", env_string("CAPTCHA_SECRET"));

// Logs (lib/log.php, docs/logs.md). A value that is not one of the allowed ones takes the default:
// a typo never turns the log off.
// The least severe level written: off, error, warning, info, debug.
define("LOG_LEVEL", env_choice("LOG_LEVEL", LOG_LEVEL_VALUES, "info"));
// Comma list of the categories written: auth, account, data, export, mail, system, http. Empty: all.
define("LOG_CATEGORIES", env_list("LOG_CATEGORIES", LOG_CATEGORY_VALUES));
// stdout, stderr, or the absolute path of a file (in Docker, inside /var/log/moncycle). Anything else is stdout.
define("LOG_OUTPUT", env_string("LOG_OUTPUT", "stdout"));
// json: one object per line. text: "<time> <level> <event> key=value ..." for a person reading a terminal.
define("LOG_FORMAT", env_choice("LOG_FORMAT", LOG_FORMAT_VALUES, "json"));
// The client address in the log: full, truncate (a.b.c.0, or the first 3 groups of an IPv6) or none.
define("LOG_IP", env_choice("LOG_IP", LOG_IP_VALUES, "full"));
// The request header whose value, when it is plain, is the request id of the log (else one is made).
// Unlike the others an empty value is a value: no header is read, an id is always made.
define("LOG_REQUEST_ID_HEADER", getenv("LOG_REQUEST_ID_HEADER") === false ? "X-Request-Id" : trim(getenv("LOG_REQUEST_ID_HEADER")));
