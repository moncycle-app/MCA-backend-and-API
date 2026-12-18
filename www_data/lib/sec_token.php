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

// The account's tokens, and /api/v3/token: the sign-in that makes one, the request that carries one (cookie or Bearer), the list and the
// revocation. A browser session and a script's token are the same row; only the name tells them apart. The token itself is kept nowhere:
// its SHA-256, and its first AUTH_TOKEN_PREFIX_CHARS characters in the clear (unique per account), which name it in the list and in
// DELETE /api/v3/token/{prefix}.

require_once __DIR__ . "/day_format.php";
require_once __DIR__ . "/db_ops.php";
require_once __DIR__ . "/db_querie.php";
require_once __DIR__ . "/http.php";
require_once __DIR__ . "/input.php";
require_once __DIR__ . "/log.php";
require_once __DIR__ . "/sec.php";
require_once __DIR__ . "/sec_captcha.php";

function sec_token_random(int $length = 256): string {
	$alphabet = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890';
	$token = '';
	for ($i = 0; $i < $length; $i++) $token .= $alphabet[random_int(0, strlen($alphabet) - 1)];
	return $token;
}

// Unsalted, so that a token is found with `WHERE = :hash`: the token's own entropy (256 characters) is what protects it.
function sec_token_hash(string $token): string {
	return hash("sha256", $token);
}

// The name of the session cookie. COOKIE_HOST_PREFIX asks for "__Host-MONCYCLEAPP_TOKEN": a browser keeps a cookie of that name only when it
// is Secure, has Path=/ and no Domain, so a sibling subdomain can neither set nor overwrite it. It cannot be Secure without
// PHP_SECURE_COOKIES, so it takes effect only with it. The parameters are the settings, so that each combination can be tried.
function sec_token_cookie_name(bool $host_prefix = COOKIE_HOST_PREFIX, bool $secure = PHP_SECURE_COOKIES): string {
	return $host_prefix && $secure ? COOKIE_AUTH_TOKEN_HOST : COOKIE_AUTH_TOKEN;
}

// The session cookie the request carries, under either name whatever COOKIE_HOST_PREFIX says (turning it on or off signs nobody out), the
// "__Host-" one first: [value, name], or ["", null] when there is none, or when it is a list ("MONCYCLEAPP_TOKEN[]=x").
function sec_token_from_cookie(): array {
	foreach ([COOKIE_AUTH_TOKEN_HOST, COOKIE_AUTH_TOKEN] as $name) {
		$token = $_COOKIE[$name] ?? "";
		if (is_string($token) && $token !== "") return [$token, $name];
	}
	return ["", null];
}

// SameSite=None is only honoured on a Secure cookie: without PHP_SECURE_COOKIES it falls back to Lax. A "__Host-" cookie is Secure whatever
// the setting says, or a browser would refuse it, its clearing included.
function sec_token_cookie(string $name, string $value, int $expires): void {
	$samesite = COOKIE_SAMESITE === "none" ? (PHP_SECURE_COOKIES ? "None" : "Lax") : (COOKIE_SAMESITE === "lax" ? "Lax" : "Strict");
	setcookie($name, $value, ['expires' => $expires, 'path' => '/', 'secure' => PHP_SECURE_COOKIES || $name === COOKIE_AUTH_TOKEN_HOST, 'httponly' => true, 'samesite' => $samesite]);
}

// The session cookie under the name the settings want, expiring at $expires (a timestamp: its token's death). The other name is cleared
// when the request carries it: a "__Host-" one left behind would be read first, an old one would sit beside the new.
function sec_token_set_cookie(string $token, int $expires): void {
	$name = sec_token_cookie_name();
	sec_token_cookie($name, $token, $expires);
	foreach ([COOKIE_AUTH_TOKEN_HOST, COOKIE_AUTH_TOKEN] as $other) {
		if ($other !== $name && isset($_COOKIE[$other])) sec_token_cookie($other, '', -1);
	}
}

// Both names, whichever the settings use now: the browser may hold the other from before.
function sec_token_clear_cookie(): void {
	foreach ([COOKIE_AUTH_TOKEN_HOST, COOKIE_AUTH_TOKEN] as $name) sec_token_cookie($name, '', -1);
}

// When a token dies, "Y-m-d H:i:s" UTC (the API's expiresAt); null for one the operator made to last (expire 0, no date). $row: expire,
// date_expire, date_creation. On the cron's rule it is a year after creation, which the 40 idle days can only shorten.
function sec_token_death_date(array $row): ?string {
	$death = $row["date_expire"];
	if (is_null($death) && intval($row["expire"]) !== 0) {
		$death = gmdate("Y-m-d H:i:s", strtotime($row["date_creation"] . " UTC") + AUTH_TOKEN_DEFAULT_LIFETIME_DAYS * 86400);
	}
	return $death;
}

// The cookie dies with its token; one made to last has no date, and gets the longest life a token has.
function sec_token_cookie_expires(array $row): int {
	$death = sec_token_death_date($row);
	return is_null($death) ? time() + AUTH_TOKEN_EXPIRES_MINUTES_MAX * 60 : intval(strtotime($death . " UTC"));
}

// COOKIE_HOST_PREFIX is on and the browser still sends the old name: the same token goes under the new name, same value and same expiry,
// and the old name is cleared, so that nobody signs in again. A request that already came with the new name only clears the old one.
function sec_token_cookie_upgrade(string $token, string $cookie_name, array $user_account): void {
	if (sec_token_cookie_name() !== COOKIE_AUTH_TOKEN_HOST || !isset($_COOKIE[COOKIE_AUTH_TOKEN])) return;
	if ($cookie_name === COOKIE_AUTH_TOKEN) sec_token_set_cookie($token, sec_token_cookie_expires($user_account));
	else sec_token_cookie(COOKIE_AUTH_TOKEN, '', -1);
}

// The account of the token the request carries, or null; the account and the session then name every line of the request's log. A
// token past its expiry date opens nothing, whether or not the cron has erased it yet.
function sec_token_authenticate($db): ?array {
	[$token, $cookie_name] = sec_token_from_cookie();
	// $_SERVER first: mod_php, FPM and CGI all fill it (getallheaders() is missing in some SAPIs); REDIRECT_ when a rewrite ran first
	$authorization = $_SERVER["HTTP_AUTHORIZATION"] ?? $_SERVER["REDIRECT_HTTP_AUTHORIZATION"] ?? null;
	if (is_string($authorization) && str_contains($authorization, "Bearer ")) {
		$token = explode(' ', trim($authorization), 2)[1] ?? "";
		$cookie_name = null;   // the header wins: the cookie is not this request's session
	}
	if ($token === "") return null;

	$user_account = db_querie_select_user_account_auth_token($db, sec_token_hash($token));
	if (!is_null($user_account) && !boolval($user_account["expired_auth_token"]) && sec_account_enabled($user_account)) {
		db_querie_update_auth_token_use($db, $user_account["no_auth_token"], sec_client_ip(), sec_token_user_agent());
		log_context(["uid" => intval($user_account["no_user_account"]), "sid" => intval($user_account["no_auth_token"])]);
		if (!is_null($cookie_name)) sec_token_cookie_upgrade($token, $cookie_name, $user_account);
		return $user_account;
	}
	$why = is_null($user_account) ? "unknown" : (boolval($user_account["expired_auth_token"]) ? "expired" : "disabled");
	log_event("auth.token_rejected", ["why" => $why, "uid" => $user_account["no_user_account"] ?? null, "sid" => $user_account["no_auth_token"] ?? null]);
	return null;
}

// api_start() calls it for every method that is not safe; an endpoint calls it itself for what else changes something.
function sec_token_exit_if_read_only(array $user_account): void {
	if (intval($user_account["scope_auth_token"] ?? AUTH_TOKEN_SCOPE_READ_WRITE) === AUTH_TOKEN_SCOPE_READ_ONLY) http_error(403, "read_only_token", "This token is read-only.");
}

// The user agent to keep: valid UTF-8 without control or invisible characters (the account page shows it, and a right-to-left override
// must not reorder the line), cut to the column. null when the client sent none.
function sec_token_user_agent(): ?string {
	$user_agent = $_SERVER['HTTP_USER_AGENT'] ?? '';
	if (!is_string($user_agent)) return null;
	$user_agent = preg_replace('/\p{C}+/u', '', mb_scrub(substr($user_agent, 0, 4 * AUTH_TOKEN_LIMIT_USER_AGENT_CHARS))) ?? '';
	$user_agent = mb_substr($user_agent, 0, AUTH_TOKEN_LIMIT_USER_AGENT_CHARS);
	return $user_agent === '' ? null : $user_agent;
}

// A new token for the account, with its options (sec_token_parse_options()). A prefix the account already has makes another token.
// A cookie session replaces the one the browser held: nobody can use that one any more, so its row goes, and the cookie expires with
// its new token. A custom token does not touch the cookie of the session it is made from.
function sec_token_create($db, array $user_account, array $options): array {
	$try = 0;
	do {
		if ($try++ === AUTH_TOKEN_PREFIX_TRIES) throw new \RuntimeException("no free token prefix after " . AUTH_TOKEN_PREFIX_TRIES . " tries");
		$token = sec_token_random();
		$prefix = substr($token, 0, AUTH_TOKEN_PREFIX_CHARS);
		$no_auth_token = db_querie_insert_auth_token($db, $user_account["no_user_account"], $options["name"], $options["scope"], $options["expires_in_minutes"],
			sec_token_user_agent(), sec_client_ip(), sec_token_hash($token), $prefix);
	} while (is_null($no_auth_token));
	log_context(["uid" => intval($user_account["no_user_account"]), "sid" => intval($no_auth_token)]);
	db_querie_update_user_account_logged_in($db, $user_account["no_user_account"]);
	if ($options["cookie"]) {
		[$held] = sec_token_from_cookie();
		if ($held !== "") log_context(["rev" => db_querie_delete_auth_token_by_str($db, sec_token_hash($held)) ?: null]);
		$dates = db_querie_select_auth_token_dates($db, $no_auth_token) ?? throw new \RuntimeException("the token just made is not there");
		sec_token_set_cookie($token, sec_token_cookie_expires($dates));
	}
	return ["token" => $token, "prefix" => $prefix];
}

// A lifetime field of a new token: a whole number from $min to $max of $unit, or null when it is not sent (an issue when it is wrong).
function sec_token_parse_lifetime(array $body, string $field, int $min, int $max, string $unit, array &$issues): ?int {
	if (!array_key_exists($field, $body)) return null;
	if (!is_int($body[$field])) input_wrong_type($issues, $field, $body[$field], "a whole number of $unit");
	elseif ($body[$field] < $min || $body[$field] > $max) $issues[] = input_issue($field, "out_of_range", "'$field' must be a whole number of $unit from $min to $max.");
	else return $body[$field];
	return null;
}

// The options of a new token from the body: [name, scope, expires_in_minutes, cookie, in_body]; a wrong field is an issue.
// expires_in_minutes is "expiresInMinutes", or "expiresInDays" * AUTH_TOKEN_MINUTES_PER_DAY: one code path below; null is the cron's rule
// (AUTH_TOKEN_IDLE_DAYS unused, or AUTH_TOKEN_DEFAULT_LIFETIME_DAYS old). cookie: the session cookie is set (tokenDelivery "cookie", or the
// legacy "cookie": true); in_body: the token is in the answer (everything but tokenDelivery "cookie").
function sec_token_parse_options(array $body, array &$issues): array {
	$name = AUTH_TOKEN_DEFAULT_NAME;
	$text = day_format_body_text($body, "name", AUTH_TOKEN_LIMIT_NAME_CHARS, $issues);
	if (!is_null($text)) {
		$text = trim(preg_replace('/\s+/u', ' ', $text) ?? '');   // a label in a list: one line
		if ($text !== "") $name = $text;
	}

	$scope = AUTH_TOKEN_SCOPE_READ_WRITE;
	if (array_key_exists("scope", $body)) {
		$found = is_string($body["scope"]) ? array_search($body["scope"], AUTH_TOKEN_SCOPE_NAMES, true) : false;
		if ($found === false) $issues[] = input_issue("scope", "invalid_value", "'scope' must be " . implode(" or ", array_map(fn($n) => "'$n'", AUTH_TOKEN_SCOPE_NAMES)) . ".");
		else $scope = $found;
	}

	$minutes = sec_token_parse_lifetime($body, "expiresInMinutes", AUTH_TOKEN_EXPIRES_MINUTES_MIN, AUTH_TOKEN_EXPIRES_MINUTES_MAX, "minutes", $issues);
	$days = sec_token_parse_lifetime($body, "expiresInDays", AUTH_TOKEN_EXPIRES_DAYS_MIN, AUTH_TOKEN_EXPIRES_DAYS_MAX, "days", $issues);
	if (array_key_exists("expiresInMinutes", $body) && array_key_exists("expiresInDays", $body)) {
		$issues[] = input_issue("expiresInDays", "invalid_value", "'expiresInDays' cannot be sent with 'expiresInMinutes': it is the same thing in days.");
	}
	$minutes ??= is_null($days) ? null : $days * AUTH_TOKEN_MINUTES_PER_DAY;

	$delivery = input_choice($body, "tokenDelivery", AUTH_TOKEN_DELIVERY_NAMES, $issues, false);
	$legacy_cookie = input_bool_field($body, "cookie", $issues);
	if (array_key_exists("tokenDelivery", $body) && array_key_exists("cookie", $body)) {
		$issues[] = input_issue("cookie", "invalid_value", "'cookie' is deprecated and cannot be sent with 'tokenDelivery': send 'tokenDelivery' alone.");
	}

	return [
		"name" => $name, "scope" => $scope, "expires_in_minutes" => $minutes,
		"cookie" => $delivery === AUTH_TOKEN_DELIVERY_COOKIE || $legacy_cookie === true, "in_body" => $delivery !== AUTH_TOKEN_DELIVERY_COOKIE,
	];
}

// The account's recent failed sign-ins: none counts once older than LOGIN_ATTEMPTS_DECAY_MINUTES (0 counts none at all).
function sec_token_login_attempts(array $user_account): int {
	if (LOGIN_ATTEMPTS_DECAY_MINUTES <= 0) return 0;
	if (!isset($user_account["nb_connection_attempts"]) || empty($user_account["last_failed_attempt"])) return 0;
	if (new DateTime($user_account["last_failed_attempt"]) < new DateTime("-" . LOGIN_ATTEMPTS_DECAY_MINUTES . " minutes")) return 0;
	return intval($user_account["nb_connection_attempts"]);
}

// Has the account reached a threshold (LOGIN_CAPTCHA_THRESHOLD, LOGIN_LOCKOUT_THRESHOLD; 0 is off)?
function sec_token_login_over(array $user_account, int $threshold): bool {
	return $threshold > 0 && sec_token_login_attempts($user_account) >= $threshold;
}

// A password or code asked again on a session (POST /api/v3/account, account deletion, the TOTP routes) counts against the same
// counters as a sign-in, so a stolen session cannot guess them freely: past LOGIN_LOCKOUT_THRESHOLD failures in
// LOGIN_ATTEMPTS_DECAY_MINUTES every such check is a 403 "account_locked", even for the right secret. The session itself stays valid.
// The counters are those of the request's start: requests that come together still pass, as at sign-in.
function sec_token_reauth_exit_if_locked(array $user_account): void {
	if (!sec_token_login_over($user_account, LOGIN_LOCKOUT_THRESHOLD)) return;
	log_event("account.refused", ["act" => "reauth", "err" => "account_locked"]);
	http_error(403, "account_locked", "Account temporarily locked after too many failed attempts.");
}

function sec_token_reauth_failed($db, array $user_account): void {
	db_querie_update_login_failure($db, $user_account["login_email"]);
}

function sec_token_reauth_passed($db, array $user_account): void {
	if (intval($user_account["nb_connection_attempts"] ?? 0) > 0) db_querie_update_login_failures_clear($db, $user_account["no_user_account"]);
}

// A sign-in (sec_token_login_outcome()). A refusal that came from looking at the account (AUTH_LOGIN_REFUSALS_HELD) is answered no
// sooner than AUTH_LOGIN_REFUSAL_MIN_MS after the request began: how long a password check takes depends on the kind of hash stored
// (bcrypt of cost 10 or 12, Argon2id) and on whether there is an account at all, and the time of the answer must tell neither. A
// success is not held: whoever has the password knows the account. The wait happens here, after any lock has been let go.
function sec_token_login($db, array $body, array $token_options): array {
	$login = sec_token_login_outcome($db, $body, $token_options);
	if (!isset($login["data"]) && in_array($login["code"], AUTH_LOGIN_REFUSALS_HELD, true)) {
		$started = floatval($_SERVER["REQUEST_TIME_FLOAT"] ?? microtime(true));
		$left_us = intval(($started + AUTH_LOGIN_REFUSAL_MIN_MS / 1000 - microtime(true)) * 1000000);
		if ($left_us > 0) usleep($left_us);
	}
	return $login;
}

// The sign-in itself. $body has been checked by the endpoint (email normalised, password a non-empty string, the types of code, captcha and
// captchaToken), and so have $token_options. Answers ["status" => 201, "data" => ...] or ["status", "code", "message", "meta"].
// Every outcome is logged. A refusal is counted against the address (a row reserved before the checks, given back on success), and a
// wrong password or code against the account too, which drives the captcha and the lockout. The lockout only stops a wrong password, so
// it cannot lock the owner out; with TOTP it stops the code as well, since the code is then the only thing left to guess.
// An account that must answer a captcha is checked with its row locked from the captcha to the end: the captcha is tied to the
// account's counters, which every outcome moves, so of the requests that come together with one captcha only the first tries a password.
function sec_token_login_outcome($db, array $body, array $token_options): array {
	$client_ip = sec_client_ip();
	$user_account = db_querie_select_user_account_by_email($db, $body["email"]) ?? [];
	$account_locked = sec_token_login_over($user_account, LOGIN_LOCKOUT_THRESHOLD);
	$captcha_required = sec_token_login_over($user_account, LOGIN_CAPTCHA_THRESHOLD);
	$meta = $captcha_required ? ["captchaRequired" => true] : [];   // a hint for the next attempt, on every outcome
	$attempt = 0;

	$refuse = function (int $status, string $code, string $message, bool $counted_on_account = false) use (&$user_account, $meta) {
		$known = isset($user_account["no_user_account"]);
		log_event("auth.login_failed", [
			"err" => $code,
			"att" => $known ? sec_token_login_attempts($user_account) + intval($counted_on_account) : null,
			"uid" => $known ? $user_account["no_user_account"] : null,
		]);
		return ["status" => $status, "code" => $code, "message" => $message, "meta" => $meta];
	};
	$counted = function (int $status, string $code, string $message, bool $wrong_credential = false) use ($db, $client_ip, $body, $refuse, &$attempt) {
		if ($wrong_credential) db_querie_update_login_failure($db, $body["email"]);
		if ($attempt === 0) db_querie_insert_login_attempt_ip($db, $client_ip);
		return $refuse($status, $code, $message, $wrong_credential);
	};
	$locked = fn() => $counted(403, "account_locked", "Account temporarily locked after too many failed attempts.", true);

	if (!LOGIN_ENABLED) return $counted(403, "login_disabled", "Login is disabled.");
	if ($captcha_required && !sec_captcha_ready()) return $refuse(503, "captcha_unavailable", "The captcha is not available.");
	// an address already throttled writes nothing, or it could grow the table forever
	$attempt = sec_attempt_reserve($db, $client_ip);
	if (is_null($attempt)) return $refuse(429, "rate_limited", "Too many attempts from this network, please try again later.");

	$check_credentials = function () use ($db, $body, $token_options, $meta, $counted, $refuse, $locked, &$user_account, &$account_locked, &$attempt) {
		if (isset($user_account["user_enabled"]) && !sec_account_enabled($user_account)) return $counted(403, "account_disabled", "Account deactivated.");

		// an address with no account is checked against a hash nobody can match, so that it takes as long
		if (!(password_verify($body["password"], $user_account["password"] ?? AUTH_DUMMY_PASSWORD_HASH) && isset($user_account["password"]))) {
			return $account_locked ? $locked() : $counted(401, "invalid_credentials", "Incorrect password or non-existent account.", true);
		}

		// told only to whoever knows the password; no failure, so nothing is counted
		if (is_null($user_account["email_verified_at"])) {
			sec_attempt_release($db, $attempt);
			return $refuse(403, "email_not_verified", "Verify your email address first: the link was sent to it when the account was created.");
		}

		$totp_active = $user_account["totp_state"] == TOTP_STATE_ACTIVE;
		$code = $body["code"] ?? "";
		if (!is_string($code) && !is_int($code)) $code = "";
		if ($totp_active && $account_locked) return $locked();
		if ($totp_active && !sec_totp_code_valid($user_account, $code)) {
			$given = strlen((string) $code) > 0 && intval(preg_replace('/\s+/', '', (string) $code)) > 0;
			return $given
				? $counted(401, "totp_invalid", "Correct password, but the TOTP code is incorrect.", true)
				: $counted(401, "totp_required", "Correct password, but a TOTP code is required.", true);
		}

		$attempts = sec_token_login_attempts($user_account);   // the failures this sign-in ends
		sec_password_upgrade($db, intval($user_account["no_user_account"]), $user_account["password"], $body["password"]);
		$session = sec_token_create($db, $user_account, $token_options);
		sec_attempt_release($db, $attempt);
		log_event("auth.login_succeeded", [
			"att" => $attempts, "totp" => $totp_active,
			"scope" => AUTH_TOKEN_SCOPE_NAMES[$token_options["scope"]], "cookie" => $token_options["cookie"],
		]);
		// tokenDelivery "cookie": the token leaves in the Set-Cookie header only, so that the page's script never reads it
		return ["status" => 201, "data" => array_merge(
			["prefix" => $session["prefix"]], $token_options["in_body"] ? ["token" => $session["token"]] : [],
			["userId" => $user_account["no_user_account"], "totpUsed" => $totp_active], $meta
		)];
	};

	if (!$captcha_required) return $check_credentials();

	// a wrong captcha counts against the address only: the account's counters are what the captcha is tied to
	$captcha_refused = fn(string $verdict) => $verdict === "expired"
		? $counted(403, "captcha_expired", "The captcha has expired.")
		: $counted(403, "captcha_required", "Missing or incorrect captcha.");
	$captcha_verdict = fn() => sec_captcha_verify($db, "login", $body["email"], $body["captchaToken"] ?? null, $body["captcha"] ?? "", $client_ip);

	// first without the lock, so that a wrong answer (the usual case) never holds the account
	$verdict = $captcha_verdict();
	if ($verdict !== "ok") return $captcha_refused($verdict);

	return db_ops_transaction($db, function () use ($db, $captcha_verdict, $captcha_refused, $check_credentials, &$user_account, &$account_locked) {
		// held until the end, the password hash included, and read again: a request that came with the same captcha has moved the counters
		$no_user_account = $user_account["no_user_account"];
		$user_account = db_querie_select_user_account_for_update($db, $no_user_account) ? (db_querie_select_user_account($db, $no_user_account) ?? []) : [];
		$account_locked = sec_token_login_over($user_account, LOGIN_LOCKOUT_THRESHOLD);

		$verdict = $captcha_verdict();
		return $verdict === "ok" ? $check_credentials() : $captcha_refused($verdict);
	});
}

// The address as the list shows it: cut to AUTH_TOKEN_IP_PREFIX_V4 / _V6 bits. The database keeps it whole.
function sec_token_ip_network(?string $ip): ?string {
	return sec_ip_network($ip, AUTH_TOKEN_IP_PREFIX_V4, AUTH_TOKEN_IP_PREFIX_V6);
}

// One row of db_querie_select_auth_tokens_listing() as the API shows it: no hash, no database id. A token without an expiry date dies a year
// after its creation (or after AUTH_TOKEN_IDLE_DAYS unused, which is no date); one the operator made to last (expire 0) never.
function sec_token_to_json(array $row, int $current_no_auth_token): array {
	return [
		"prefix" => $row["auth_token_prefix"],
		"name" => $row["name"],
		"scope" => AUTH_TOKEN_SCOPE_NAMES[intval($row["scope"])] ?? AUTH_TOKEN_SCOPE_NAMES[AUTH_TOKEN_SCOPE_READ_WRITE],
		"current" => intval($row["no_auth_token"]) === $current_no_auth_token,
		"createdAt" => http_iso8601($row["date_creation"]),
		"createdUserAgent" => $row["user_agent"],
		"createdIp" => sec_token_ip_network($row["ip_address"]),
		"lastUsedAt" => http_iso8601($row["date_use"]),
		"lastUsedUserAgent" => $row["user_agent_use"],
		"lastUsedIp" => sec_token_ip_network($row["ip_address_use"]),
		"expiresAt" => http_iso8601(sec_token_death_date($row)),
	];
}

// The account's tokens, the newest first, the caller's own "current".
function sec_token_list($db, array $user_account): array {
	$current = intval($user_account["no_auth_token"]);
	return array_map(fn($row) => sec_token_to_json($row, $current), db_querie_select_auth_tokens_listing($db, $user_account["no_user_account"]));
}

// The token just made, as the list shows it, null when it is not there.
function sec_token_find($db, int $no_user_account, string $prefix): ?array {
	foreach (db_querie_select_auth_tokens_listing($db, $no_user_account) as $row) {
		if ($row["auth_token_prefix"] === $prefix) return sec_token_to_json($row, intval($row["no_auth_token"]));
	}
	return null;
}

// A demo account's tokens are its visitors' sessions: listing or revoking them belongs to no one.
function sec_token_exit_if_demo(array $user_account): void {
	if (sec_session_is_demo($user_account)) http_error(403, "demo_account", "Not available on a demo account.");
}

// Revokes the token of this prefix, or with a null $prefix every token but the caller's own; answers the ids revoked. A token of another
// account is "not found". A read-only token may end its own session and nothing else; ending its own clears the cookie.
function sec_token_revoke($db, array $user_account, ?string $prefix): array {
	$no_user_account = intval($user_account["no_user_account"]);
	$own = !is_null($prefix) && $prefix === $user_account["prefix_auth_token"];
	if (!$own) {
		sec_token_exit_if_read_only($user_account);
		sec_token_exit_if_demo($user_account);
	}
	if (is_null($prefix)) return db_querie_delete_auth_tokens_other($db, $no_user_account, intval($user_account["no_auth_token"]));

	$revoked = db_querie_delete_auth_token_by_prefix($db, $no_user_account, $prefix);
	if (!$revoked) http_error(404, "not_found", "No token of this account starts with these characters.");
	if ($own) sec_token_clear_cookie();
	return $revoked;
}
