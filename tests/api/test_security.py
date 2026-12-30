# SPDX-License-Identifier: AGPL-3.0-or-later
"""The promises of security, each checked on every operation of the contract at once, so that a new route or a change of the code
cannot break one unseen:

- nothing is read or written without a live credential (none, unknown, forged from a real one, logged out, revoked, past its date,
  idle, of a disabled or of a deleted account): a 401 before anything else;
- a token reaches its own account only: the ids of another account find nothing, the same dates and names reach the caller's own rows,
  and no answer holds anything of another account;
- a read-only token writes nothing, and a write from a page of another origin is refused on every route, the sign-in included;
- the sign-up, the links by mail, the lock and two-factor end where they should.

A refusal must also have written nothing: the account is compared before and after (snapshot()). The operations come from the contract
(contract_operations()): a new one is checked here as soon as it is documented, once calls() says how its owner would call it.
"""
import base64
import hashlib
import random
import string
import types

from moncycle import *

PERIOD = "from=2026-09-01&to=2026-09-30"
FIRST_DAY, OTHER_DAY = "2026-09-20", "2026-09-21"

# What anyone may call. Opening another operation to visitors changes this set, on purpose.
PUBLIC = {("GET", "/server_info"), ("GET", "/health_check"), ("GET", "/pub_stat"), ("POST", "/register"), ("POST", "/captcha"),
          ("POST", "/verify_email"), ("POST", "/token"), ("POST", "/recover_password")}


def random_token(length=256):
    return "".join(random.choices(string.ascii_letters + string.digits, k=length))


def token_hash(token):
    """What the database keeps of a token."""
    return hashlib.sha256(token.encode()).hexdigest()


def add_token(a, **columns):
    """A live read-write token of account `a`, written to the table as a sign-in writes it (a sign-in costs an Argon2id hash), with
    `columns` changed (scope 1 is read-only)."""
    token = random_token(64)
    row = dict({"no_user_account": a.id, "name": "tests", "scope": 2, "expire": 2, "auth_token_str": token_hash(token), "auth_token_prefix": token[:5]}, **columns)
    sql("INSERT INTO auth_token (%s) VALUES (%s)" % (", ".join(row), ", ".join("?" * len(row))), *row.values())
    return token


class Victim(Account):
    """An account with one of everything an operation can name: a day that starts a cycle, the cycle with a comment, a label, a
    description, a custom setting, a second token (`prefix`); each holds `mark`, which no other account has. `nfp`: its NFP export."""

    def __init__(self):
        self.mark = unique("mark")
        super().__init__(nickname=self.mark)
        for r in (self.post("day/" + FIRST_DAY, {"cycleFirstDay": True, "stampColor": "Red", "comment": self.mark, "freeMucusSensation": [self.mark + "-label"]}),
                  self.post("day/" + OTHER_DAY, {"stampColor": "Green", "comment": self.mark})):
            assert r.status == 201, r
        self.cycle = self.get("cycle").data[0]["id"]
        assert self.post("cycle/%d" % self.cycle, {"comment": self.mark}).status == 200
        self.description = self.post("description", {"name": self.mark + "-desc", "type": "observation"}).data["id"]
        assert self.post("account", {"customSettings": {"mark": self.mark}}).status == 200
        self.prefix = add_token(self, name=self.mark)[:5]
        self.nfp = self.get("export/nfp?" + PERIOD + "&toFillAsNotObserved=false").json


def calls(a):
    """{(verb, path): (url, body)}: each operation of the contract as the owner of account `a` would call it to read or change the most of
    it: its own ids and dates, a body the server accepts. DELETE /token?others=true is added: it revokes, where a plain DELETE /token logs out."""
    taken = "taken over"
    return {
        ("GET", "/server_info"): ("server_info", None),
        ("GET", "/health_check"): ("health_check", None),
        ("GET", "/pub_stat"): ("pub_stat", None),
        ("POST", "/register"): ("register", {"email": a.email, "password": a.password, "nickname": taken, "birthYear": 1990, "termsAccepted": True}),
        ("POST", "/captcha"): ("captcha", {"purpose": "login", "email": a.email}),
        ("POST", "/verify_email"): ("verify_email", {"purpose": "resetPassword", "token": "x" * 43, "newPassword": "Taken-over-passw0rd"}),
        ("POST", "/token"): ("token", {"email": a.email, "password": a.password}),
        ("GET", "/token"): ("token", None),
        ("DELETE", "/token"): ("token", None),
        ("DELETE", "/token?others=true"): ("token?others=true", None),
        ("DELETE", "/token/{prefix}"): ("token/" + a.prefix, None),
        ("POST", "/recover_password"): ("recover_password", {"email": a.email}),
        ("POST", "/totp"): ("totp", {}),
        ("POST", "/totp/confirm"): ("totp/confirm", {"code": "123456", "password": a.password}),
        ("POST", "/totp/disable"): ("totp/disable", {"code": "123456"}),
        ("GET", "/account"): ("account", None),
        ("POST", "/account"): ("account", {"nickname": taken, "customSettings": {"mark": taken}}),
        ("POST", "/account/deletion"): ("account/deletion", {"password": a.password}),
        ("GET", "/timeline_sync"): ("timeline_sync", None),
        ("GET", "/day"): ("day?" + PERIOD, None),
        ("GET", "/day/{date}"): ("day/" + FIRST_DAY, None),
        ("POST", "/day/{date}"): ("day/" + OTHER_DAY, {"stampColor": "White", "comment": taken}),
        ("DELETE", "/day/{date}"): ("day/" + OTHER_DAY, None),
        ("GET", "/cycle"): ("cycle", None),
        ("POST", "/cycle"): ("cycle", {"startDate": "2026-09-25", "comment": taken}),
        ("GET", "/cycle/{id}"): ("cycle/%d" % a.cycle, None),
        ("POST", "/cycle/{id}"): ("cycle/%d" % a.cycle, {"comment": taken}),
        ("DELETE", "/cycle/{id}"): ("cycle/%d" % a.cycle, None),
        ("GET", "/description"): ("description", None),
        ("POST", "/description"): ("description", {"name": taken, "type": "sensation"}),
        ("POST", "/description/{id}"): ("description/%d" % a.description, {"name": taken}),
        ("DELETE", "/description/{id}"): ("description/%d" % a.description, None),
        ("GET", "/export/{format}"): ("export/csv?" + PERIOD, None),
        ("POST", "/import"): ("import?override=true", a.nfp),
        ("GET", "/all_of_my_data_plz"): ("all_of_my_data_plz", None),
    }


def guarded():
    """The operations behind a login, as keys of calls(), the revocation of the other tokens included. Not a plain DELETE /token: a
    logout answers 204 with or without a session (test_a_logout_without_a_live_session_ends_nothing)."""
    ops = [(verb, path) for verb, path, _, public in contract_operations() if not public and (verb, path) != ("DELETE", "/token")]
    return ops + [("DELETE", "/token?others=true")]


def snapshot(a):
    """What account `a` holds, read by its owner and from its row: equal before and after a call means the call changed nothing of it.
    When a token was last used is left out: any call moves it."""
    def read(path):
        r = request("GET", path, token=a.token, ip=a.ip)
        assert r.status == 200, r
        return r.data
    sync = read("timeline_sync")
    del sync["syncTimestamp"]
    return {
        "account": read("account"),
        "sync": sync,
        "tokens": [{k: v for k, v in t.items() if not k.startswith("lastUsed")} for t in read("token")],
        "row": sql("SELECT u.login_email, u.password, u.last_password_change, u.email_token_hash, u.email_verified_at, u.user_enabled,"
                   " u.nb_connection_attempts FROM user_account AS u WHERE u.no_user_account = ?", a.id),
        "settings": sql("SELECT s.name, s.value_int, s.value_str FROM user_setting AS s WHERE s.no_user_account = ? ORDER BY s.name", a.id),
    }


class Coverage(ApiTest):
    def test_the_operations_anyone_may_call_are_exactly_these(self):
        self.assertEqual({(verb, path) for verb, path, _, public in contract_operations() if public}, PUBLIC)

    def test_every_operation_of_the_contract_has_its_call_here(self):
        stub = types.SimpleNamespace(email="x@example.invalid", password=PASSWORD, prefix="abcde", cycle=1, description=1, nfp={})
        self.assertEqual(set(calls(stub)), {(verb, path) for verb, path, _, _ in contract_operations()} | {("DELETE", "/token?others=true")})


class NoLiveCredential(ApiTest):
    """Every operation behind a login, called as the owner would (its own ids, a body it would accept), with something that is not a
    live credential: 401, and the account is as it was."""

    def assertRefusedEverywhere(self, a, **credential):
        for verb, path in guarded():
            url, body = calls(a)[(verb, path)]
            with self.subTest(op="%s %s" % (verb, path)):
                r = request(verb, url, body, ip=a.ip, **credential)
                if path == "/all_of_my_data_plz":
                    self.assertStatus(r, 401)   # a download the browser opens: a bare 401 pointing at the sign-in page
                else:
                    self.assertError(r, 401, "unauthorized")

    def test_no_credential(self):
        a = Victim()
        before = snapshot(a)
        self.assertRefusedEverywhere(a)
        self.assertEqual(snapshot(a), before)

    def test_a_token_or_a_session_cookie_nobody_was_given(self):
        a = Victim()
        before = snapshot(a)
        self.assertRefusedEverywhere(a, token=random_token())
        for name in ("LAETITIA_TOKEN", "__Host-LAETITIA_TOKEN"):
            with self.subTest(cookie=name):
                self.assertRefusedEverywhere(a, headers={"Cookie": "%s=%s" % (name, random_token())})
        self.assertEqual(snapshot(a), before)

    def test_what_the_database_keeps_of_a_token_and_a_part_of_a_token_open_nothing(self):
        a = Victim()
        before = snapshot(a)
        for forged, what in ((token_hash(a.token), "the stored hash"), (a.token[:5], "the prefix"), (a.token[:-1], "one character less"), (a.token + "x", "one more")):
            with self.subTest(forged=what):
                self.assertRefusedEverywhere(a, token=forged)
        self.assertEqual(snapshot(a), before)

    def test_a_live_token_anywhere_but_the_bearer_header_or_the_session_cookie(self):
        a = Victim()
        before = snapshot(a)
        basic = base64.b64encode(("%s:%s" % (a.email, a.password)).encode()).decode()
        for headers, what in (({"Authorization": a.token}, "no scheme"), ({"Authorization": "Basic " + basic}, "basic"),
                              ({"X-Auth-Token": a.token}, "another header"), ({"Cookie": "token=" + a.token}, "another cookie"),
                              ({"Cookie": "LAETITIA_TOKEN[]=" + a.token}, "a cookie list")):
            with self.subTest(credential=what):
                self.assertRefusedEverywhere(a, headers=headers)
        for query in ("token", "access_token"):
            self.assertError(request("GET", "account?%s=%s" % (query, a.token), ip=a.ip), 401, "unauthorized")
        self.assertEqual(snapshot(a), before)

    def test_a_token_logged_out_or_revoked(self):
        a = Victim()
        logged_out, revoked = add_token(a), add_token(a)
        self.assertStatus(request("DELETE", "token", token=logged_out, ip=a.ip), 204)
        self.assertEqual(a.delete("token/" + revoked[:5]).data, {"revoked": 1})
        before = snapshot(a)
        for token, what in ((logged_out, "logged out"), (revoked, "revoked")):
            with self.subTest(token=what):
                self.assertRefusedEverywhere(a, token=token)
        self.assertEqual(snapshot(a), before)

    def test_a_token_past_its_date_unused_for_41_days_or_made_366_days_ago(self):
        a = Victim()
        dead = {}
        for what, expire, change in (("past its date", 0, "date_expire = NOW() - INTERVAL 1 SECOND"), ("unused for 41 days", 2, "date_use = NOW() - INTERVAL 41 DAY"),
                                     ("made 366 days ago", 2, "date_creation = NOW() - INTERVAL 366 DAY")):
            dead[what] = add_token(a, expire=expire)
            sql("UPDATE auth_token SET %s WHERE auth_token_str = ?" % change, token_hash(dead[what]))
        before = snapshot(a)
        for what, token in dead.items():
            with self.subTest(token=what):
                self.assertRefusedEverywhere(a, token=token)
        self.assertEqual(snapshot(a), before)

    def test_the_token_of_a_disabled_account(self):
        a = Victim()
        before = snapshot(a)
        sql("UPDATE user_account SET user_enabled = 0 WHERE no_user_account = ?", a.id)
        try:
            self.assertRefusedEverywhere(a, token=a.token)
        finally:
            sql("UPDATE user_account SET user_enabled = 1 WHERE no_user_account = ?", a.id)
        self.assertEqual(snapshot(a), before)

    def test_the_token_of_a_deleted_account_and_nothing_of_the_account_comes_back(self):
        a = Victim()
        self.assertStatus(a.post("account/deletion", {"password": a.password}), 204)
        self.assertRefusedEverywhere(a, token=a.token)
        for table in ("user_account", "auth_token", "user_setting", "day_timeline", "cycle", "day_description"):
            self.assertEqual(int(sql("SELECT COUNT(*) AS n FROM %s WHERE no_user_account = ?" % table, a.id)[0]["n"]), 0, table)

    def test_a_logout_without_a_live_session_ends_nothing(self):
        a = Victim()
        dead = add_token(a)
        self.assertStatus(request("DELETE", "token", token=dead, ip=a.ip), 204)
        before = snapshot(a)
        for token in (None, dead, random_token()):
            self.assertStatus(request("DELETE", "token", token=token, ip=a.ip), 204)
        self.assertEqual(snapshot(a), before)

    def test_what_visitors_may_call_tells_nothing_of_an_account(self):
        a = Victim()
        ip = random_ip()
        answers = [request("GET", path, ip=ip) for path in ("server_info", "health_check", "pub_stat")] + [
            request("POST", "captcha", {"purpose": "login", "email": a.email}, ip=ip),
            request("POST", "token", {"email": a.email, "password": "Wrong-passw0rd-123"}, ip=ip),
            request("POST", "verify_email", {"purpose": "accountCreation", "token": "x" * 43}, ip=ip),
        ]
        for r in answers:
            self.assertNotIn(a.mark.encode(), r.body, repr(r))
            self.assertNotIn(a.email.encode(), r.body, repr(r))


class AnotherAccount(ApiTest):
    """Account b, signed in, aims at what account a holds: its ids, its dates, its names, its address."""

    def test_the_ids_of_another_account_are_not_found_by_any_operation(self):
        a, b = Victim(), Account()
        before = snapshot(a)
        named = [(verb, path) for verb, path in guarded() if "{id}" in path or "{prefix}" in path]
        self.assertGreaterEqual(len(named), 6)
        for verb, path in named:
            url, body = calls(a)[(verb, path)]
            with self.subTest(op="%s %s" % (verb, path)):
                self.assertError(b.call(verb, url, body), 404, "not_found")
        self.assertEqual(snapshot(a), before)

    def test_no_read_answers_anything_of_another_account(self):
        a, b = Victim(), Victim()
        for verb, path in [op for op in guarded() if op[0] == "GET"]:
            own_url = calls(b)[(verb, path)][0]
            with self.subTest(op=path):
                own = b.get(own_url)
                self.assertStatus(own, 200)
                self.assertIn(b.mark.encode(), own.body)   # the answer does hold the caller's own data
                for url in {own_url, calls(a)[(verb, path)][0]}:
                    body = b.get(url).body
                    self.assertNotIn(a.mark.encode(), body)
                    self.assertNotIn(a.email.encode(), body)
        for file_format in ("csv", "nfp"):
            with self.subTest(export=file_format):
                body = b.get("export/%s?%s" % (file_format, PERIOD)).body
                self.assertIn(b.mark.encode(), body)
                self.assertNotIn(a.mark.encode(), body)

    def test_the_same_dates_and_names_reach_only_the_callers_own_rows(self):
        a, b = Victim(), Account()
        before = snapshot(a)
        label, name = a.mark + "-label", a.mark + "-desc"
        self.assertStatus(b.post("day/" + FIRST_DAY, {"cycleFirstDay": True, "stampColor": "White", "freeMucusSensation": [label]}), 201)
        self.assertStatus(b.post("day/" + OTHER_DAY, {"stampColor": "Green"}), 201)
        self.assertStatus(b.delete("day/" + OTHER_DAY), 204)
        self.assertStatus(b.post("cycle", {"startDate": OTHER_DAY}), 201)
        self.assertStatus(b.post("description", {"name": name, "type": "observation"}), 201)   # a name is unique within an account only
        self.assertStatus(b.post("account", {"customSettings": {"mark": "b"}}), 200)
        self.assertEqual(snapshot(a), before)
        self.assertEqual(sorted(d["name"] for d in b.get("description").data), sorted([label, name]))

    def test_an_import_writes_into_the_callers_account_only(self):
        a, b = Victim(), Account()
        before = snapshot(a)
        r = b.post("import?override=true", a.nfp)
        self.assertStatus(r, 200)
        self.assertEqual(r.data["daysCreated"], [FIRST_DAY, OTHER_DAY])
        self.assertEqual(snapshot(a), before)
        self.assertEqual(b.get("day/" + FIRST_DAY).data["comment"], a.mark)   # the days of the file are b's now

    def test_the_sessions_password_two_factor_and_deletion_of_an_account_are_its_own(self):
        a, b = Victim(), Account()
        before = snapshot(a)
        self.assertStatus(b.post("totp"), 200)
        self.assertStatus(b.post("account", {"password": b.password, "newPassword": "Another-passw0rd-B", "logoutOtherDevices": True}), 200)
        self.assertStatus(b.delete("token?others=true"), 200)
        self.assertStatus(b.post("account/deletion", {"password": "Another-passw0rd-B"}), 204)
        self.assertEqual(snapshot(a), before)

    def test_a_change_of_address_never_takes_the_address_of_another_account(self):
        a, b = Account(), Account()
        before = snapshot(a)
        self.assertStatus(b.post("account", {"password": b.password, "loginEmail": a.email}), 200)   # as for a free address: nobody learns who has an account
        self.assertIsNone(sql("SELECT u.email_token_hash AS h FROM user_account AS u WHERE u.no_user_account = ?", b.id)[0]["h"])   # and no link was made
        link = fixture("email_token", userId=b.id, purpose=3, newEmail=a.email)["token"]   # a link made while the address was still free
        self.assertError(request("POST", "verify_email", {"purpose": "changeEmail", "token": link}), 409, "email_taken")
        self.assertEqual(b.get("account").data["loginEmail"], b.email)
        self.assertEqual(snapshot(a), before)

    def test_a_field_naming_an_account_or_a_row_cannot_be_sent(self):
        a, b = Victim(), Victim()
        before = snapshot(a)
        self.assertIssues(b.post("account", {"userId": a.id, "nickname": "x"}), "userId")
        self.assertIssues(b.post("cycle", {"id": a.cycle, "startDate": "2026-09-25"}), "id")
        self.assertIssues(b.post("cycle/%d" % b.cycle, {"id": a.cycle, "comment": "x"}), "id")
        self.assertIssues(b.post("description/%d" % b.description, {"id": a.description, "name": "x"}), "id")
        self.assertEqual(snapshot(a), before)


class ReadOnlyToken(ApiTest):
    def test_every_write_is_refused_to_a_read_only_token_and_writes_nothing(self):
        a = Victim()
        read_only = add_token(a, scope=1)
        before = snapshot(a)
        for verb, path in [op for op in guarded() if op[0] != "GET"]:
            url, body = calls(a)[(verb, path)]
            with self.subTest(op="%s %s" % (verb, path)):
                self.assertError(request(verb, url, body, token=read_only, ip=a.ip), 403, "read_only_token")
        self.assertEqual(snapshot(a), before)

    def test_a_read_only_token_reads_everything_its_account_holds(self):
        a = Victim()
        read_only = add_token(a, scope=1)
        for verb, path in [op for op in guarded() if op[0] == "GET"]:
            with self.subTest(op=path):
                r = request("GET", calls(a)[(verb, path)][0], token=read_only, ip=a.ip)
                self.assertStatus(r, 200)
                self.assertIn(a.mark.encode(), r.body)

    def test_a_read_only_token_ends_its_own_session_and_no_other(self):
        a = Victim()
        read_only = add_token(a, scope=1)
        self.assertError(request("DELETE", "token/" + a.prefix, token=read_only, ip=a.ip), 403, "read_only_token")
        self.assertEqual(request("DELETE", "token/" + read_only[:5], token=read_only, ip=a.ip).data, {"revoked": 1})
        self.assertError(request("GET", "account", token=read_only, ip=a.ip), 401, "unauthorized")
        self.assertStatus(a.get("account"), 200)


class ForeignPage(ApiTest):
    def test_every_write_from_a_page_of_another_origin_is_refused_before_anything_is_read(self):
        a = Victim()
        before = snapshot(a)
        cookie = "LAETITIA_TOKEN=" + a.token   # the browser sends it along whatever page asks
        for (verb, path), (url, body) in calls(a).items():
            if verb == "GET":
                continue
            for page, what in (({"Origin": "https://evil.example"}, "origin"), ({"Sec-Fetch-Site": "cross-site"}, "fetch site")):
                with self.subTest(op="%s %s" % (verb, path), page=what):
                    self.assertError(request(verb, url, body, headers=dict(page, Cookie=cookie), ip=a.ip), 403, "cross_origin_refused")
        self.assertEqual(snapshot(a), before)


class Flows(ApiTest):
    def test_sign_up_prove_the_address_sign_in_use_and_log_out(self):
        email, ip = unique("sec.") + "@example.invalid", random_ip()
        c = fixture("captcha", purpose="register", email=email, ip=ip)
        body = {"email": email, "password": PASSWORD, "nickname": "S", "birthYear": 1990, "termsAccepted": True, "captcha": c["answer"], "captchaToken": c["token"]}
        self.assertStatus(request("POST", "register", body, ip=ip), 202)
        uid = int(sql("SELECT u.no_user_account AS id FROM user_account AS u WHERE u.login_email = ?", email)[0]["id"])
        link = fixture("email_token", userId=uid, purpose=1)["token"]
        self.assertStatus(request("POST", "verify_email", {"purpose": "accountCreation", "token": link}), 200)
        signed_in = request("POST", "token", {"email": email, "password": PASSWORD}, ip=ip)
        self.assertStatus(signed_in, 201)
        token = signed_in.data["token"]
        self.assertEqual(request("GET", "account", token=token, ip=ip).data["userId"], uid)
        self.assertStatus(request("DELETE", "token", token=token, ip=ip), 204)
        self.assertError(request("GET", "account", token=token, ip=ip), 401, "unauthorized")

    def test_a_reset_link_changes_the_password_of_its_own_account_once_whoever_posts_it(self):
        a, b = Account(), Account()
        b_before = snapshot(b)
        password = lambda: sql("SELECT u.password FROM user_account AS u WHERE u.no_user_account = ?", a.id)[0]["password"]
        old = password()
        link = fixture("email_token", userId=a.id, purpose=2)["token"]
        reset = {"purpose": "resetPassword", "token": link, "newPassword": "Reset-passw0rd-123"}
        self.assertStatus(request("POST", "verify_email", reset, token=b.token, ip=b.ip), 200)   # posted from b's session: the link names its account
        self.assertNotEqual(password(), old)
        changed = password()
        self.assertError(request("POST", "verify_email", dict(reset, newPassword="Again-passw0rd-123")), 400, "invalid_token")
        self.assertEqual(password(), changed)
        self.assertEqual(snapshot(b), b_before)

    def test_a_password_changed_on_the_account_page_ends_a_reset_link_in_the_mailbox(self):
        a = Account()
        link = fixture("email_token", userId=a.id, purpose=2)["token"]
        self.assertStatus(a.post("account", {"password": a.password, "newPassword": "Changed-passw0rd-1"}), 200)
        r = request("POST", "verify_email", {"purpose": "resetPassword", "token": link, "newPassword": "Reset-passw0rd-123"})
        self.assertError(r, 400, "invalid_token")

    def test_a_reset_by_mail_leaves_two_factor_on(self):
        a, secret = totp_on()
        link = fixture("email_token", userId=a.id, purpose=2)["token"]
        self.assertStatus(request("POST", "verify_email", {"purpose": "resetPassword", "token": link, "newPassword": "Reset-passw0rd-123"}), 200)
        a.password = "Reset-passw0rd-123"
        self.assertError(a.sign_in(), 401, "totp_required")   # the new password is right, and the mailbox alone does not open the account

    def test_an_active_second_factor_is_neither_replaced_nor_turned_off_without_its_code(self):
        a, secret = totp_on()
        before = snapshot(a)["settings"]
        wrong = "%06d" % (int(fixture("totp", secret=secret)["code"]) % 999999 + 1)
        self.assertError(a.post("totp"), 409, "totp_already_enabled")
        self.assertError(a.post("totp/confirm", {"code": wrong, "password": a.password}), 409, "totp_already_enabled")
        self.assertError(a.post("totp/disable", {"code": wrong}), 401, "totp_invalid")
        self.assertEqual(snapshot(a)["settings"], before)
        self.assertEqual(a.get("account").data["totpState"], "active")

    def test_a_set_up_never_confirmed_asks_for_no_code(self):
        a = Account()
        self.assertStatus(a.post("totp"), 200)
        r = a.sign_in()
        self.assertStatus(r, 201)
        self.assertIs(r.data["totpUsed"], False)

    def test_past_the_lock_threshold_a_session_checks_no_password_or_code_and_stays_open(self):
        a = Account()
        self.assertStatus(a.post("totp"), 200)
        sql("UPDATE user_account SET nb_connection_attempts = 1000, last_failed_attempt = NOW() WHERE no_user_account = ?", a.id)
        before = snapshot(a)
        for path, body in (("account", {"password": a.password, "newPassword": "Locked-passw0rd-1"}),
                           ("account", {"password": a.password, "notificationEmails": "x@example.org"}),
                           ("account", {"password": a.password, "loginEmail": unique("new.") + "@example.invalid"}),
                           ("account/deletion", {"password": a.password}),
                           ("totp/confirm", {"password": a.password, "code": "123456"})):
            with self.subTest(path=path, field=sorted(body)[0]):
                self.assertError(a.post(path, body), 403, "account_locked")
        self.assertEqual(snapshot(a), before)

    def test_a_wrong_password_given_to_a_session_counts_as_a_failed_sign_in(self):
        a = Account()
        for _ in range(3):
            self.assertError(a.post("account", {"password": "Wrong-passw0rd-1", "newPassword": "Other-passw0rd-1"}), 401, "invalid_password")
        self.assertError(a.sign_in(), 403, "captcha_required")

    def test_a_disabled_account_neither_signs_in_nor_uses_a_session_until_enabled_again(self):
        a = Account()
        sql("UPDATE user_account SET user_enabled = 0 WHERE no_user_account = ?", a.id)
        self.assertError(a.get("account"), 401, "unauthorized")
        self.assertError(a.sign_in(), 403, "account_disabled")
        sql("UPDATE user_account SET user_enabled = 1 WHERE no_user_account = ?", a.id)
        self.assertStatus(a.get("account"), 200)
