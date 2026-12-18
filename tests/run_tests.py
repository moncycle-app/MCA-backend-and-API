# SPDX-License-Identifier: AGPL-3.0-or-later
"""Runs tests/api/test_*.py, the tests side by side, and prints one line per file (or per test with -v), and the detail of failures only.

  python3 tests/run_tests.py [-v] [filter ...]      (tests/run.sh starts the server first)
"""
import os
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "api"))

import moncycle   # noqa: E402  (after the path is set)

# Before anything: the server must be a test server (the fixtures of tests/support/router.php) on a test_* database.
# The dev app (port 8003) is neither, and the tests must never run against it.
try:
    probe = moncycle.request("POST", "/_test/sql", {"sql": "SELECT DATABASE() AS d", "params": []})
    database = (probe.json or {}).get("rows", [{}])[0].get("d", "") if probe.status == 200 else None
except Exception as e:
    sys.exit("No test server at %s (%s).\nRun plain `tests/run.sh`: it starts one." % (moncycle.BASE, e))
if not database or not database.startswith("test_"):
    sys.exit("%s is not a test server (no /_test/ fixtures, or not a test_* database: %s).\n"
             "Run plain `tests/run.sh` (no MONCYCLE_TEST_URL): it starts one. For your own server see tests/README.md." % (moncycle.BASE, database))

verbose = "-v" in sys.argv
filters = [a for a in sys.argv[1:] if not a.startswith("-")]
files = sorted(f[:-3] for f in os.listdir(os.path.join(HERE, "api")) if f.startswith("test_") and f.endswith(".py"))
files = [f for f in files if not filters or any(x in f for x in filters)]
if not files:
    sys.exit("no test file matches %s" % filters)


class Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.lines = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.lines.append("      ok   " + test.id().split(".", 1)[1])

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.lines.append("      FAIL " + test.id().split(".", 1)[1])

    def addError(self, test, err):
        super().addError(test, err)
        self.lines.append("      ERR  " + test.id().split(".", 1)[1])

    def addSubTest(self, test, subtest, err):
        # a test whose failures are all in subtests gets neither addFailure nor addSuccess: its line is written at its first one
        super().addSubTest(test, subtest, err)
        line = "      FAIL " + test.id().split(".", 1)[1]
        if err is not None and line not in self.lines:
            self.lines.append(line)

    def failed_tests(self):
        """The tests that failed, each once however many of its subtests did."""
        return {getattr(failing, "test_case", failing).id() for failing, _ in self.failures + self.errors}


def tests_of(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from tests_of(item)
        else:
            yield item


def pieces_of(name):
    """The tests of a file, and what runs as one piece: a class that sets itself up once (setUpClass) stays whole, any other test
    is a piece of its own. Each test makes its own accounts and shares nothing with the others, so the pieces run side by side."""
    tests = list(tests_of(unittest.defaultTestLoader.loadTestsFromName(name)))
    pieces, whole = [], {}
    for test in tests:
        if type(test).setUpClass.__func__ is unittest.TestCase.setUpClass.__func__:
            pieces.append([test])
        else:
            whole.setdefault(type(test), []).append(test)
    return tests, pieces + list(whole.values())


def run_piece(tests):
    result = Result()
    t0 = time.time()
    unittest.TestSuite(tests).run(result)   # the suite is what calls setUpClass and tearDownClass
    return result, time.time() - t0


# The test server answers with 8 workers, and a sign-in costs an Argon2id hash: more threads than that only queue up.
JOBS = int(os.environ.get("MONCYCLE_TEST_JOBS", "10"))
tests_by_file, pieces_by_file = {}, {}
for name in files:
    tests_by_file[name], pieces_by_file[name] = pieces_of(name)
queue = [(name, piece) for name in files for piece in pieces_by_file[name]]
queue.sort(key=lambda item: -len(item[1]))   # the long pieces first, so that none is left alone at the end

total = failed = 0
started = time.time()
details = []
with ThreadPoolExecutor(JOBS) as pool:
    outcomes = list(pool.map(lambda item: (item[0], run_piece(item[1])), queue))

for name in files:
    mine = [outcome for owner, outcome in outcomes if owner == name]
    seconds = sum(took for _, took in mine)
    bad = sum(len(result.failed_tests()) for result, _ in mine)
    total, failed = total + len(tests_by_file[name]), failed + bad
    print("%-4s %-28s %3d tests  %.1fs" % ("FAIL" if bad else "ok", name, len(tests_by_file[name]), seconds))
    if verbose:
        print("\n".join(line for result, _ in mine for line in result.lines))
    for result, _ in mine:
        for failing, trace in result.failures + result.errors:
            # the last lines of the traceback hold the assertion and the answer; the frames above are noise
            details.append("--- %s\n%s" % (failing.id(), "\n".join(trace.strip().splitlines()[-6:])))

if details:
    print("\n" + "\n".join(details))
print("\n%s: %d tests, %d failed, %.1fs" % ("FAILED" if failed else "ALL GREEN", total, failed, time.time() - started))
sys.exit(1 if failed else 0)
