# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the tests share: a small HTTP client, throwaway accounts, and a few assertions that print the answer when they fail.

Only the standard library. The server is the one at MONCYCLE_TEST_URL (tests/run.sh starts it); it runs on a database
named test_*, with a dead SMTP port, and offers the fixtures of tests/support/router.php under /_test/.
"""
import json
import os
import random
import re
import string
import unittest
import urllib.error
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "www_data")
SPEC = open(os.path.join(ROOT, "api", "laetitia_open_api.yaml"), encoding="utf-8").read()   # the contract

BASE = os.environ.get("MONCYCLE_TEST_URL", "http://127.0.0.1:8190").rstrip("/")
# A second server on the same database with COOKIE_HOST_PREFIX on (tests/run.sh starts it); None on a server of your own.
BASE_HOST_PREFIX = (os.environ.get("MONCYCLE_TEST_URL_HOST_PREFIX") or "").rstrip("/") or None
PASSWORD = "Test-passw0rd-Longer"   # matches the default password policy
# The four types of a cycle, by their nfp_method id, as a /cycle body takes them.
TYPES = {1: {"method": "cervicalMucus", "temperatureTracking": True}, 2: {"method": "cervicalMucus", "temperatureTracking": False},
         3: {"method": "fertilityCare", "temperatureTracking": False}, 4: {"method": "fertilityCare", "temperatureTracking": True}}


class Response:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    @property
    def json(self):
        return json.loads(self.body) if self.body else None

    @property
    def data(self):
        """The `data` of a success answer."""
        return self.json["data"]

    @property
    def error(self):
        """The `error` of a failure answer: {"code", "message", "details"?}."""
        return self.json["error"]

    def __repr__(self):
        return "HTTP %d %s" % (self.status, self.body[:400].decode("utf-8", "replace"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def random_ip():
    """A client address of its own: the server throttles sign-ins per address and trusts X-Forwarded-For from the test network."""
    return "203.%d.%d.%d" % (random.randint(1, 250), random.randint(1, 250), random.randint(1, 250))   # a public range: the private ones are the proxies


def request(method, path, body=None, token=None, headers=None, raw=None, ip=None, base=None):
    """One call. `path` is what follows /api/v3/ (or starts with / for anything else). `body` is sent as JSON; `raw` is sent as is.
    `base`: another server than the test server (BASE_HOST_PREFIX)."""
    url = (base or BASE) + (path if path.startswith("/") else "/api/v3/" + path)
    h = {"X-Forwarded-For": ip or random_ip()}
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    if token:
        h["Authorization"] = "Bearer " + token
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with _opener.open(req, timeout=30) as r:
            return Response(r.status, r.headers, r.read())
    except urllib.error.HTTPError as e:
        return Response(e.code, e.headers, e.read())


def fixture(name, **body):
    """A fixture of the test server (tests/support/router.php)."""
    r = request("POST", "/_test/" + name, body)
    assert r.status == 200, r
    return r.json


def sql(statement, *params):
    """Rows of a SELECT (a list of dicts), or the number of rows an INSERT/UPDATE/DELETE touched."""
    r = fixture("sql", sql=statement, params=list(params))
    return r.get("rows", r.get("rowCount"))


def unique(prefix="t"):
    return prefix + "".join(random.choices(string.ascii_lowercase + string.digits, k=10))


def contract_operations():
    """[(verb, path, operationId, public)] from the `paths:` section of the contract, read as text (no YAML library needed). public: the
    operation says `security: []`; the others take the file's global security, a token or the session cookie. operationId is None when missing."""
    paths = SPEC[SPEC.index("\npaths:\n"):SPEC.index("\ncomponents:\n")]
    found, path = [], None
    for line in paths.splitlines():
        if m := re.match(r"^  (/\S*):\s*$", line):
            path = m.group(1)
        elif m := re.match(r"^    (get|post|delete|put|patch):\s*$", line):
            found.append([m.group(1).upper(), path, None, False])
        elif m := re.match(r"^      operationId:\s*(\S+)", line):
            found[-1][2] = m.group(1)
        elif re.match(r"^      security:\s*\[\]\s*$", line):
            found[-1][3] = True
    return [tuple(op) for op in found]


class Account:
    """A verified account with a read-write token."""

    def __init__(self, password=PASSWORD, nickname="Test"):
        self.email = unique("t.") + "@example.invalid"
        self.password = password
        self.ip = random_ip()
        made = fixture("account", email=self.email, password=password, nickname=nickname)
        self.id, self.token = made["userId"], made["token"]

    def call(self, method, path, body=None, **kw):
        kw.setdefault("ip", self.ip)
        return request(method, path, body, token=self.token, **kw)

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        if body is None and "raw" not in kw:
            body = {}
        return self.call("POST", path, body, **kw)

    def delete(self, path, **kw):
        return self.call("DELETE", path, **kw)

    def sign_in(self, **extra):
        """POST /token with this account's address and password."""
        return request("POST", "token", dict({"email": self.email, "password": self.password}, **extra), ip=self.ip)


def account_of_type(method, start):
    """An account with one cycle, which starts on `start` and has this type (a key of TYPES)."""
    a = Account()
    made = a.post("cycle", {"startDate": start, **TYPES[method]})
    assert made.status == 201, made
    return a


def totp_on():
    """An account with two-factor on, and its secret."""
    a = Account()
    secret = a.post("totp").data["initSecret"]
    code = fixture("totp", secret=secret)["code"]
    assert a.post("totp/confirm", {"code": code, "password": a.password}).status == 200
    return a, secret


class ApiTest(unittest.TestCase):
    maxDiff = None

    def assertStatus(self, r, status):
        self.assertEqual(r.status, status, repr(r))

    def assertError(self, r, status, code):
        """A failure in the envelope of the contract: {"error": {"code", "message"}}."""
        self.assertEqual((r.status, (r.json or {}).get("error", {}).get("code")), (status, code), repr(r))
        self.assertIn("message", r.error)

    def assertIssues(self, r, *fields):
        """A 400 validation_failed whose issues name exactly these fields."""
        self.assertError(r, 400, "validation_failed")
        self.assertEqual(sorted(i["field"] for i in r.error["details"]["issues"]), sorted(fields), repr(r))
