# SPDX-License-Identifier: AGPL-3.0-or-later
"""/token: sign in, how long a token lives and how it reaches the client (body or cookie, and the cookie's name), the sessions of an
account (list, scope, revoke, log out), the captcha after failures, the demo accounts."""
import datetime
import email.utils
import unittest
from urllib.parse import unquote

from moncycle import *

BODY_THAT_FAILS_BEFORE_ANY_CHECK = {"email": "a@example.org", "password": "x"}   # a 400 is answered before the password is looked at


def iso(stamp):
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def set_cookies(r):
    """Every Set-Cookie of an answer as {name: {"value", "expires" (a datetime or None), "attributes" (lower-cased)}}."""
    found = {}
    for line in r.headers.get_all("Set-Cookie") or []:
        parts = [p.strip() for p in line.split(";")]
        name, _, value = parts[0].partition("=")
        attributes = [p.lower() for p in parts[1:]]
        expires = next((email.utils.parsedate_to_datetime(p.partition("=")[2]) for p in parts[1:] if p.lower().startswith("expires=")), None)
        found[name] = {"value": unquote(value), "expires": expires, "attributes": attributes}
    return found


def is_cleared(cookie):
    return cookie["value"] in ("", "deleted") and cookie["expires"] is not None and cookie["expires"].year == 1970


class SignIn(ApiTest):
    def test_the_right_password_gives_a_token_that_works(self):
        a = Account()
        r = a.sign_in(name="backup script")
        self.assertStatus(r, 201)
        self.assertEqual(len(r.data["token"]), 256)
        self.assertEqual(r.data["token"][:5], r.data["prefix"])
        self.assertStatus(request("GET", "account", token=r.data["token"]), 200)

    def test_the_address_is_not_case_sensitive(self):
        a = Account()
        r = request("POST", "token", {"email": "  " + a.email.upper() + " ", "password": a.password}, ip=a.ip)
        self.assertStatus(r, 201)

    def test_a_wrong_password_and_an_unknown_address_look_the_same(self):
        a = Account()
        wrong = a.sign_in(password="wrong")
        nobody = request("POST", "token", {"email": unique("no.") + "@example.invalid", "password": "x"})
        self.assertError(wrong, 401, "invalid_credentials")
        self.assertEqual((wrong.status, wrong.error["code"], wrong.error["message"]), (nobody.status, nobody.error["code"], nobody.error["message"]))

    def test_a_cookie_only_when_asked(self):
        a = Account()
        self.assertIsNone(a.sign_in().headers.get("Set-Cookie"))
        cookie = a.sign_in(tokenDelivery="cookie").headers.get("Set-Cookie")
        self.assertIn("LAETITIA_TOKEN=", cookie)
        self.assertIn("HttpOnly", cookie)

    def test_the_cookie_signs_a_call_in(self):
        a = Account()
        cookie = a.sign_in(tokenDelivery="cookie").headers["Set-Cookie"].split(";")[0]
        self.assertStatus(request("GET", "account", headers={"Cookie": cookie}), 200)

    def test_refusals(self):
        self.assertIssues(request("POST", "token", {"email": "not an address", "password": "x"}), "email")
        self.assertIssues(request("POST", "token", {"email": "a@example.org", "password": ["x"]}), "password")
        self.assertIssues(request("POST", "token", {"email": "a@example.org", "password": "x", "scope": "root"}), "scope")

    def test_the_fields_the_contract_dropped_are_unknown(self):
        for field, value in (("cookie", True), ("cookie", False), ("expiresInDays", 1)):
            with self.subTest(field=field, value=value):
                self.assertIssues(request("POST", "token", dict(BODY_THAT_FAILS_BEFORE_ANY_CHECK, **{field: value})), field)


class Lifetime(ApiTest):
    def test_expires_in_minutes_is_a_whole_number_from_one_minute_to_a_year(self):
        for bad in (0, -1, 525601, "60", 1.5, True, [60]):
            with self.subTest(value=bad):
                self.assertIssues(request("POST", "token", dict(BODY_THAT_FAILS_BEFORE_ANY_CHECK, expiresInMinutes=bad)), "expiresInMinutes")
        a = Account()
        for good in (1, 525600):
            with self.subTest(value=good):
                self.assertStatus(a.sign_in(expiresInMinutes=good), 201)

    def test_a_token_dies_that_many_minutes_after_it_is_made(self):
        a = Account()
        r = a.sign_in(expiresInMinutes=120)
        self.assertStatus(r, 201)
        self.assertEqual(iso(r.data["expiresAt"]) - iso(r.data["createdAt"]), datetime.timedelta(minutes=120))
        now = datetime.datetime.now(datetime.timezone.utc)
        self.assertLess(abs((iso(r.data["createdAt"]) - now).total_seconds()), 120)
        listed = {t["prefix"]: t for t in a.get("token").data}[r.data["prefix"]]
        self.assertEqual(listed["expiresAt"], r.data["expiresAt"])

    def test_a_token_made_with_no_lifetime_lives_a_year(self):
        r = Account().sign_in()
        self.assertEqual(iso(r.data["expiresAt"]) - iso(r.data["createdAt"]), datetime.timedelta(days=365))

    def test_a_token_past_its_date_opens_nothing_and_is_not_listed(self):
        a = Account()
        r = a.sign_in(expiresInMinutes=1)
        token = r.data["token"]
        self.assertStatus(request("GET", "account", token=token), 200)   # used: its date still decides
        self.assertEqual(sql("UPDATE auth_token SET date_expire = NOW() - INTERVAL 1 SECOND WHERE auth_token_prefix = ? AND no_user_account = ?", r.data["prefix"], a.id), 1)
        self.assertError(request("GET", "account", token=token), 401, "unauthorized")
        self.assertNotIn(r.data["prefix"], [t["prefix"] for t in a.get("token").data])


class Delivery(ApiTest):
    def test_by_default_the_token_is_in_the_body_and_no_cookie_is_set(self):
        a = Account()
        for extra in ({}, {"tokenDelivery": "body"}):
            with self.subTest(extra=extra):
                r = a.sign_in(**extra)
                self.assertStatus(r, 201)
                self.assertEqual(len(r.data["token"]), 256)
                self.assertIsNone(r.headers.get("Set-Cookie"))

    def test_with_cookie_delivery_the_token_is_in_the_cookie_and_nowhere_else(self):
        a = Account()
        r = a.sign_in(tokenDelivery="cookie")
        self.assertStatus(r, 201)
        cookies = set_cookies(r)
        self.assertEqual(list(cookies), ["LAETITIA_TOKEN"])
        cookie = cookies["LAETITIA_TOKEN"]
        self.assertEqual(len(cookie["value"]), 256)
        self.assertNotIn("token", r.data)
        self.assertNotIn(cookie["value"].encode(), r.body)   # in no part of the answer
        self.assertNotIn(cookie["value"].encode(), b"".join(h.encode() for k, h in r.headers.items() if k.lower() != "set-cookie"))
        for key in ("prefix", "userId", "totpUsed", "name", "scope", "current", "createdAt", "expiresAt"):
            self.assertIn(key, r.data)
        self.assertEqual(cookie["value"][:5], r.data["prefix"])
        self.assertIn("httponly", cookie["attributes"])
        self.assertIn("path=/", cookie["attributes"])
        self.assertFalse([x for x in cookie["attributes"] if x.startswith("domain")])
        self.assertStatus(request("GET", "account", headers={"Cookie": "LAETITIA_TOKEN=" + cookie["value"]}), 200)

    def test_a_delivery_that_is_not_body_or_cookie_is_refused(self):
        for bad in ("header", "", "Cookie", 1, True, ["cookie"]):
            with self.subTest(value=bad):
                self.assertIssues(request("POST", "token", dict(BODY_THAT_FAILS_BEFORE_ANY_CHECK, tokenDelivery=bad)), "tokenDelivery")

    def test_the_cookie_expires_the_moment_its_token_does(self):
        a = Account()
        for extra in ({}, {"expiresInMinutes": 90}, {"expiresInMinutes": 3 * 1440}):
            with self.subTest(extra=extra):
                r = a.sign_in(tokenDelivery="cookie", **extra)
                expires = set_cookies(r)["LAETITIA_TOKEN"]["expires"]
                self.assertLessEqual(abs((expires - iso(r.data["expiresAt"])).total_seconds()), 1)
                if extra:
                    self.assertLess(expires - iso(r.data["createdAt"]), datetime.timedelta(days=4))   # never the five years it used to be

    def test_signing_in_again_with_a_cookie_ends_the_session_the_browser_held(self):
        a = Account()
        first = a.sign_in(tokenDelivery="cookie")
        held = set_cookies(first)["LAETITIA_TOKEN"]["value"]
        second = request("POST", "token", {"email": a.email, "password": a.password, "tokenDelivery": "cookie"}, headers={"Cookie": "LAETITIA_TOKEN=" + held}, ip=a.ip)
        self.assertStatus(second, 201)
        self.assertError(request("GET", "account", token=held), 401, "unauthorized")


class CookieName(ApiTest):
    def test_the_name_for_every_combination_of_the_settings(self):
        for host_prefix in (False, True):
            for secure in (False, True):
                with self.subTest(host_prefix=host_prefix, secure=secure):
                    name = fixture("cookie_name", hostPrefix=host_prefix, secure=secure)["name"]
                    self.assertEqual(name, "__Host-LAETITIA_TOKEN" if host_prefix and secure else "LAETITIA_TOKEN")

    def test_either_name_signs_a_call_in(self):
        a = Account()
        for name in ("LAETITIA_TOKEN", "__Host-LAETITIA_TOKEN"):
            with self.subTest(name=name):
                self.assertStatus(request("GET", "account", headers={"Cookie": name + "=" + a.token}), 200)

    def test_the_host_name_is_read_first_so_a_cookie_planted_by_a_sibling_site_does_not_override_it(self):
        a = Account()
        planted = "x" * 256
        self.assertStatus(request("GET", "account", headers={"Cookie": "__Host-LAETITIA_TOKEN=%s; LAETITIA_TOKEN=%s" % (a.token, planted)}), 200)
        self.assertError(request("GET", "account", headers={"Cookie": "__Host-LAETITIA_TOKEN=%s; LAETITIA_TOKEN=%s" % (planted, a.token)}), 401, "unauthorized")

    def test_logging_out_clears_every_name(self):
        a = Account()
        r = a.delete("token")
        self.assertStatus(r, 204)
        cookies = set_cookies(r)
        self.assertEqual(sorted(cookies), ["LAETITIA_TOKEN", "MONCYCLEAPP_TOKEN", "__Host-LAETITIA_TOKEN", "__Host-MONCYCLEAPP_TOKEN"])
        self.assertTrue(all(is_cleared(c) for c in cookies.values()), cookies)

    def test_a_cookie_under_a_former_name_gets_the_same_token_under_todays(self):
        a = Account()
        for former in ("MONCYCLEAPP_TOKEN", "__Host-MONCYCLEAPP_TOKEN"):
            with self.subTest(former=former):
                r = request("GET", "account", headers={"Cookie": former + "=" + a.token})
                self.assertStatus(r, 200)
                cookies = set_cookies(r)
                self.assertEqual(sorted(cookies), sorted(["LAETITIA_TOKEN", former]))
                self.assertEqual(cookies["LAETITIA_TOKEN"]["value"], a.token)
                self.assertTrue(is_cleared(cookies[former]), cookies)

    def test_todays_name_is_read_before_the_former_one(self):
        a = Account()
        stale = "x" * 256
        r = request("GET", "account", headers={"Cookie": "MONCYCLEAPP_TOKEN=%s; LAETITIA_TOKEN=%s" % (stale, a.token)})
        self.assertStatus(r, 200)
        self.assertEqual(list(set_cookies(r)), ["MONCYCLEAPP_TOKEN"])

    def test_the_name_is_not_changed_while_the_setting_is_off(self):
        a = Account()
        for name in ("LAETITIA_TOKEN", "__Host-LAETITIA_TOKEN"):
            with self.subTest(name=name):
                self.assertIsNone(request("GET", "account", headers={"Cookie": name + "=" + a.token}).headers.get("Set-Cookie"))


@unittest.skipUnless(BASE_HOST_PREFIX, "needs a server with COOKIE_HOST_PREFIX on (tests/run.sh starts one)")
class HostPrefix(ApiTest):
    """The server with COOKIE_HOST_PREFIX on (and PHP_SECURE_COOKIES, the default)."""

    def call(self, method, path, body=None, **kw):
        return request(method, path, body, base=BASE_HOST_PREFIX, **kw)

    def sign_in(self, a, cookie_header=None, **extra):
        headers = {"Cookie": cookie_header} if cookie_header else None
        return self.call("POST", "token", dict({"email": a.email, "password": a.password}, **extra), headers=headers, ip=a.ip)

    def own_token(self, a):
        return next(t for t in a.get("token").data if t["current"])

    def test_a_cookie_sign_in_sets_the_secure_host_cookie_and_no_other(self):
        a = Account()
        r = self.sign_in(a, tokenDelivery="cookie")
        self.assertStatus(r, 201)
        cookies = set_cookies(r)
        self.assertEqual(list(cookies), ["__Host-LAETITIA_TOKEN"])
        attributes = cookies["__Host-LAETITIA_TOKEN"]["attributes"]
        for required in ("secure", "path=/", "httponly"):
            self.assertIn(required, attributes)
        self.assertFalse([x for x in attributes if x.startswith("domain")])
        self.assertNotIn("token", r.data)
        self.assertStatus(self.call("GET", "account", headers={"Cookie": "__Host-LAETITIA_TOKEN=" + cookies["__Host-LAETITIA_TOKEN"]["value"]}), 200)

    def test_a_browser_with_the_old_name_gets_the_same_token_under_the_new_one_with_the_same_expiry(self):
        a = Account()
        for label, token, expires_at in (
            ("default rule", a.token, iso(self.own_token(a)["expiresAt"])),
            ("ninety minutes", None, None),
        ):
            with self.subTest(token=label):
                if token is None:
                    made = self.sign_in(a, expiresInMinutes=90)
                    token, expires_at = made.data["token"], iso(made.data["expiresAt"])
                r = self.call("GET", "account", headers={"Cookie": "LAETITIA_TOKEN=" + token})
                self.assertStatus(r, 200)
                cookies = set_cookies(r)
                self.assertEqual(sorted(cookies), ["LAETITIA_TOKEN", "__Host-LAETITIA_TOKEN"])
                moved = cookies["__Host-LAETITIA_TOKEN"]
                self.assertEqual(moved["value"], token)
                self.assertLessEqual(abs((moved["expires"] - expires_at).total_seconds()), 1)
                self.assertTrue(is_cleared(cookies["LAETITIA_TOKEN"]), cookies)

    def test_a_browser_with_a_former_name_gets_the_same_token_under_the_host_one(self):
        a = Account()
        for former in ("MONCYCLEAPP_TOKEN", "__Host-MONCYCLEAPP_TOKEN"):
            with self.subTest(former=former):
                r = self.call("GET", "account", headers={"Cookie": former + "=" + a.token})
                self.assertStatus(r, 200)
                cookies = set_cookies(r)
                self.assertEqual(sorted(cookies), sorted(["__Host-LAETITIA_TOKEN", former]))
                self.assertEqual(cookies["__Host-LAETITIA_TOKEN"]["value"], a.token)
                self.assertTrue(is_cleared(cookies[former]), cookies)

    def test_a_browser_that_has_the_new_name_gets_nothing_back(self):
        a = Account()
        r = self.call("GET", "account", headers={"Cookie": "__Host-LAETITIA_TOKEN=" + a.token})
        self.assertStatus(r, 200)
        self.assertIsNone(r.headers.get("Set-Cookie"))

    def test_a_browser_with_both_names_only_has_the_old_one_cleared(self):
        a = Account()
        r = self.call("GET", "account", headers={"Cookie": "__Host-LAETITIA_TOKEN=%s; LAETITIA_TOKEN=%s" % (a.token, a.token)})
        self.assertStatus(r, 200)
        cookies = set_cookies(r)
        self.assertEqual(list(cookies), ["LAETITIA_TOKEN"])
        self.assertTrue(is_cleared(cookies["LAETITIA_TOKEN"]))

    def test_a_bearer_call_is_not_the_cookies_session_and_moves_nothing(self):
        a = Account()
        r = self.call("GET", "account", token=a.token, headers={"Cookie": "LAETITIA_TOKEN=" + a.token})
        self.assertStatus(r, 200)
        self.assertIsNone(r.headers.get("Set-Cookie"))

    def test_a_dead_cookie_is_not_moved(self):
        r = self.call("GET", "account", headers={"Cookie": "LAETITIA_TOKEN=" + "x" * 256})
        self.assertError(r, 401, "unauthorized")
        self.assertIsNone(r.headers.get("Set-Cookie"))

    def test_signing_in_again_replaces_the_old_cookie_with_the_new_name(self):
        a = Account()
        old = a.sign_in(tokenDelivery="cookie")   # on the server with the setting off: the old name
        held = set_cookies(old)["LAETITIA_TOKEN"]["value"]
        r = self.sign_in(a, cookie_header="LAETITIA_TOKEN=" + held, tokenDelivery="cookie")
        self.assertStatus(r, 201)
        cookies = set_cookies(r)
        self.assertEqual(sorted(cookies), ["LAETITIA_TOKEN", "__Host-LAETITIA_TOKEN"])
        self.assertTrue(is_cleared(cookies["LAETITIA_TOKEN"]))
        self.assertError(request("GET", "account", token=held), 401, "unauthorized")

    def test_logging_out_clears_every_name(self):
        a = Account()
        r = self.call("DELETE", "token", token=a.token)
        self.assertStatus(r, 204)
        cookies = set_cookies(r)
        self.assertEqual(sorted(cookies), ["LAETITIA_TOKEN", "MONCYCLEAPP_TOKEN", "__Host-LAETITIA_TOKEN", "__Host-MONCYCLEAPP_TOKEN"])
        self.assertTrue(all(is_cleared(c) for c in cookies.values()), cookies)


class CookieAndOrigin(ApiTest):
    """A cookie rides along on a request from any page the browser sends it for: the origin of a write is what stops a page of another
    origin, and a sibling subdomain is another origin."""

    def test_a_write_with_a_valid_cookie_from_an_origin_that_is_not_allowed_is_refused(self):
        a = Account()
        cookie = {"Cookie": "LAETITIA_TOKEN=" + a.token}
        host = BASE.split("//", 1)[1]
        # the request's own host is allowed under either scheme (behind a TLS proxy the app sees http): everything else is compared whole
        for origin in ("https://evil.example.org", "null", "http://sibling." + host, "http://" + host + ".evil.example", "http://" + host + "@evil.example",
                       BASE + "0", "http://" + host.split(":")[0] + ":1"):
            with self.subTest(origin=origin):
                self.assertError(request("POST", "account", {"nickname": "Changed"}, headers=dict(cookie, Origin=origin), ip=a.ip), 403, "cross_origin_refused")
        self.assertNotEqual(a.get("account").data["nickname"], "Changed")

    def test_a_write_from_a_sibling_site_with_no_origin_header_is_refused_by_its_fetch_site(self):
        a = Account()
        for site in ("same-site", "cross-site"):
            with self.subTest(site=site):
                r = request("POST", "account", {"nickname": "Changed"}, headers={"Cookie": "LAETITIA_TOKEN=" + a.token, "Sec-Fetch-Site": site}, ip=a.ip)
                self.assertError(r, 403, "cross_origin_refused")

    def test_the_servers_own_origin_is_allowed(self):
        a = Account()
        for headers in ({"Origin": BASE}, {"Origin": BASE.upper().replace("HTTP", "http")}, {"Sec-Fetch-Site": "same-origin"}):
            with self.subTest(headers=headers):
                r = request("POST", "account", {"nickname": "Own"}, headers=dict(headers, Cookie="LAETITIA_TOKEN=" + a.token), ip=a.ip)
                self.assertStatus(r, 200)


class Captcha(ApiTest):
    def test_after_three_failures_the_account_wants_a_captcha_even_for_the_right_password(self):
        a = Account()
        for _ in range(3):
            self.assertError(a.sign_in(password="wrong"), 401, "invalid_credentials")
        self.assertError(a.sign_in(), 403, "captcha_required")

    def test_a_solved_captcha_lets_the_right_password_in(self):
        a = Account()
        for _ in range(3):
            a.sign_in(password="wrong")
        c = fixture("captcha", purpose="login", email=a.email, ip=a.ip)
        self.assertStatus(a.sign_in(captcha=c["answer"], captchaToken=c["token"]), 201)

    def test_a_wrong_answer_is_refused(self):
        a = Account()
        for _ in range(3):
            a.sign_in(password="wrong")
        c = fixture("captcha", purpose="login", email=a.email, ip=a.ip)
        self.assertError(a.sign_in(captcha="nope", captchaToken=c["token"]), 403, "captcha_required")   # asked again

    def test_a_captcha_is_for_one_purpose_and_one_address(self):
        a = Account()
        for _ in range(3):
            a.sign_in(password="wrong")
        for purpose, email in (("register", a.email), ("login", "other@example.invalid")):
            c = fixture("captcha", purpose=purpose, email=email, ip=a.ip)
            self.assertEqual(a.sign_in(captcha=c["answer"], captchaToken=c["token"]).status, 403)

    def test_the_challenge_is_an_image_and_a_token(self):
        r = request("POST", "captcha", {"purpose": "login", "email": "a@example.invalid"})
        self.assertStatus(r, 200)
        self.assertTrue(r.data["image"].startswith("data:image/"))
        self.assertRegex(r.data["token"], r"^[0-9]+\.[0-9a-f]{64}$")

    def test_the_challenge_refuses_an_unknown_purpose(self):
        self.assertIssues(request("POST", "captcha", {"purpose": "other", "email": "a@example.invalid"}), "purpose")


class Sessions(ApiTest):
    def test_the_list_shows_every_token_without_the_token_itself(self):
        a = Account()
        a.sign_in(name="cli")
        tokens = a.get("token").data
        self.assertEqual(len(tokens), 2)
        for t in tokens:
            self.assertNotIn("token", t)
        self.assertEqual([t["current"] for t in tokens].count(True), 1)
        self.assertIn("cli", [t["name"] for t in tokens])

    def test_a_read_only_token_reads_and_cannot_write(self):
        a = Account()
        tok = a.sign_in(scope="readOnly").data["token"]
        self.assertStatus(request("GET", "account", token=tok), 200)
        self.assertError(request("POST", "account", {"nickname": "x"}, token=tok), 403, "read_only_token")
        self.assertError(request("POST", "day/2026-09-20", {}, token=tok), 403, "read_only_token")
        self.assertError(request("POST", "totp", {}, token=tok), 403, "read_only_token")

    def test_revoking_one_token(self):
        a = Account()
        other = a.sign_in().data
        self.assertEqual(a.delete("token/" + other["prefix"]).data, {"revoked": 1})
        self.assertError(request("GET", "account", token=other["token"]), 401, "unauthorized")
        self.assertError(a.delete("token/" + other["prefix"]), 404, "not_found")

    def test_revoking_every_other_token_keeps_this_one(self):
        a = Account()
        mine = a.sign_in().data["token"]
        a.sign_in()
        r = request("DELETE", "token?others=true", token=mine)
        self.assertEqual(r.data, {"revoked": 2})    # the account's first token and the one just made
        self.assertStatus(request("GET", "account", token=mine), 200)
        self.assertError(a.get("account"), 401, "unauthorized")

    def test_logging_out_is_204_and_ends_the_session_and_is_harmless_twice(self):
        a = Account()
        self.assertStatus(a.delete("token"), 204)
        self.assertError(a.get("account"), 401, "unauthorized")
        self.assertStatus(request("DELETE", "token"), 204)

    def test_a_token_does_not_reach_the_sessions_of_another_account(self):
        a, b = Account(), Account()
        self.assertError(b.delete("token/" + a.sign_in().data["prefix"]), 404, "not_found")


class Demo(ApiTest):
    def test_the_two_public_demo_accounts_sign_in_and_keep_their_password(self):
        for email in ("demo.fr@laetitia.app", "demo.en@laetitia.app"):
            with self.subTest(email=email):
                r = request("POST", "token", {"email": email, "password": "demo"})
                self.assertStatus(r, 201)
                tok = r.data["token"]
                self.assertStatus(request("GET", "account", token=tok), 200)
                r = request("POST", "account", {"password": "demo", "newPassword": "Another-passw0rd"}, token=tok)
                self.assertError(r, 403, "demo_account")   # its password is public

    def test_a_former_demo_address_still_signs_in_its_account(self):
        for former, email in (("demo.fr@moncycle.app", "demo.fr@laetitia.app"), ("demo.en@moncycle.app", "demo.en@laetitia.app")):
            with self.subTest(email=former):
                r = request("POST", "token", {"email": former, "password": "demo"})
                self.assertStatus(r, 201)
                self.assertEqual(request("GET", "account", token=r.data["token"]).data["loginEmail"], email)

    def test_each_demo_account_has_500_days_and_cycles_of_the_three_types(self):
        for email, language in (("demo.fr@laetitia.app", "FR"), ("demo.en@laetitia.app", "EN")):
            with self.subTest(email=email):
                tok = request("POST", "token", {"email": email, "password": "demo"}).data["token"]
                self.assertEqual(request("GET", "account", token=tok).data["language"], language)
                sync = request("GET", "timeline_sync", token=tok).data
                self.assertEqual(len(sync["days"]), 500)
                kinds = {(c["method"], c["temperatureTracking"]) for c in sync["cycles"]}
                self.assertEqual(kinds, {("cervicalMucus", False), ("cervicalMucus", True), ("fertilityCare", False)})
                self.assertEqual(len(sync["cycles"]), len(sync["allCyclesFirstDay"]))
