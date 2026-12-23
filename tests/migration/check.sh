#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Replays the migration from an older release on the TEST database, and checks it three ways:
#
#   tests/migration/check.sh [vN]        vN: the git tag to migrate from (default v16, the previous release; it needs tests/migration/seed_vN.php)
#
#   1. the old schema (git show vN:www_data/script/db/schema.sql) is loaded with the rows of seed_vN.php, script/auto_upgrade.php runs;
#   2. the version is set back and it runs again: a second run finishes a half-run one, so it must change nothing;
#   3. the database is rebuilt from schema.sql: SHOW CREATE TABLE must be the same, table by table (AUTO_INCREMENT counters aside).
#
# It prints the rows of the migrated database to read (ids, settings, FertilityCare columns, cycles) only with -v. Exit 0 = all three held.
# Needs the dev container (the code and the DB host) and the test database test_db_moncycle (MONCYCLE_TEST_DB, a name starting with test_), which
# tests/run.sh also uses: do not run both at once. The dev database is never touched.
set -eu
cd "$(dirname "$0")/../.."
C="${MONCYCLE_DEV_CONTAINER:-macbook_moncycle_app}"
DB="${MONCYCLE_TEST_DB:-test_db_moncycle}"
FROM=v16
VERBOSE=0
for a in "$@"; do
	case "$a" in -v) VERBOSE=1 ;; v[0-9]*) FROM="$a" ;; *) echo "usage: tests/migration/check.sh [-v] [vN]" >&2; exit 2 ;; esac
done
case "$DB" in test_*) ;; *) echo "MONCYCLE_TEST_DB must start with test_ (got $DB)" >&2; exit 2 ;; esac
SEED="tests/migration/seed_$FROM.php"
[ -f "$SEED" ] || { echo "no $SEED: the rows to migrate from $FROM are not written" >&2; exit 2; }
docker inspect "$C" >/dev/null 2>&1 || { echo "DOCKER_NOT_RUNNING (or no container $C)" >&2; exit 3; }
if docker ps --format '{{.Names}}' | grep -qx moncycle_test; then echo "moncycle_test is up on $DB (tests/run.sh, or a web app e2e run): stop it first" >&2; exit 2; fi

DSN=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$C" | grep '^DB_DSN=' | cut -d= -f2- | sed -E "s/dbname=[^;]*/dbname=$DB/")
[ -n "$DSN" ] || { echo "No DB_DSN in the environment of $C" >&2; exit 2; }
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# php code on stdin, run inside the dev container against the test database (open_basedir off: stdin has no directory)
in_php() { docker exec -i -e "DB_DSN=$DSN" -e DEMO_ENABLED=false "$C" php -d open_basedir= "$@"; }
upgrade() { docker exec -e "DB_DSN=$DSN" "$C" php /var/www/html/script/auto_upgrade.php; }

dump_php() { cat <<'EOF'
<?php
require "/var/www/html/config.php"; require "/var/www/html/lib/db_ops.php";
$db = db_ops_connect([PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
if (!str_starts_with(strval($db->query("SELECT DATABASE()")->fetchColumn()), "test_")) exit("refused\n");
$what = getenv("DUMP");
$tables = $db->query("SHOW TABLES")->fetchAll(PDO::FETCH_COLUMN); sort($tables);
foreach ($tables as $table) {
    if ($what === "schema") { echo preg_replace('/ AUTO_INCREMENT=\d+/', '', $db->query("SHOW CREATE TABLE `$table`")->fetch(PDO::FETCH_NUM)[1]), "\n\n"; continue; }
    echo "== $table\n";
    foreach ($db->query("SELECT * FROM `$table` ORDER BY 1, 2")->fetchAll(PDO::FETCH_ASSOC) as $row) echo json_encode($row, JSON_UNESCAPED_UNICODE), "\n";
}
EOF
}
dump() { dump_php | docker exec -i -e "DB_DSN=$DSN" -e "DUMP=$1" "$C" php -d open_basedir=; }

echo "== $FROM: old schema and rows"
{ echo '<?php $schema = <<<'"'SQL'"; git show "$FROM:www_data/script/db/schema.sql"; echo 'SQL;'; tail -n +2 "$SEED"; } | in_php
OLD_VERSION=$(echo "$FROM" | tr -d v)

echo "== migration"
upgrade > "$WORK/run1.txt" 2>&1 || { tail -20 "$WORK/run1.txt"; echo "FAIL: the migration failed" >&2; exit 1; }
grep -E "rows (before|after)|deleted|split|DONE|cut to" "$WORK/run1.txt" | cut -c1-240
dump schema > "$WORK/schema_migrated.txt"
dump data > "$WORK/data_1.txt"
status=0
# a seed that knows what its rows must become checks them when asked to (CHECK_ROWS)
if grep -q CHECK_ROWS "$SEED"; then
	echo "== rows against what the seed expects"
	{ echo '<?php'; tail -n +2 "$SEED"; } | docker exec -i -e "DB_DSN=$DSN" -e CHECK_ROWS=1 "$C" php -d open_basedir= || status=1
fi

echo "== second run (the version set back to $OLD_VERSION)"
in_php <<EOF
<?php
require "/var/www/html/config.php"; require "/var/www/html/lib/db_ops.php";
db_ops_connect([PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION])->exec("UPDATE key_value SET value = $OLD_VERSION WHERE \`key\` = 'schema_version'");
EOF
upgrade > "$WORK/run2.txt" 2>&1 || { tail -20 "$WORK/run2.txt"; echo "FAIL: the second run failed" >&2; exit 1; }
dump data > "$WORK/data_2.txt"
dump schema > "$WORK/schema_2.txt"
same=1
diff "$WORK/schema_migrated.txt" "$WORK/schema_2.txt" > "$WORK/d.txt" || { echo "FAIL: the second run changed the schema"; head -20 "$WORK/d.txt"; same=0; status=1; }
diff "$WORK/data_1.txt" "$WORK/data_2.txt" > "$WORK/d.txt" || { echo "FAIL: the second run changed the rows"; head -20 "$WORK/d.txt"; same=0; status=1; }
[ $same = 0 ] || echo "ok: nothing changed"

echo "== schema of the migrated database against schema.sql"
in_php <<'EOF'
<?php
require "/var/www/html/config.php"; require "/var/www/html/lib/db_ops.php";
$db = db_ops_connect([PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
if (!str_starts_with(strval($db->query("SELECT DATABASE()")->fetchColumn()), "test_")) exit("refused\n");
$db->exec("SET FOREIGN_KEY_CHECKS = 0");
foreach ($db->query("SHOW TABLES")->fetchAll(PDO::FETCH_COLUMN) as $table) $db->exec("DROP TABLE `$table`");
EOF
docker exec -e "DB_DSN=$DSN" -e DEMO_ENABLED=false "$C" sh -c 'cd /var/www/html/script && php -d open_basedir= db_init.php' >/dev/null
dump schema > "$WORK/schema_fresh.txt"
if diff "$WORK/schema_migrated.txt" "$WORK/schema_fresh.txt" > "$WORK/d.txt"; then echo "ok: the same $(grep -c 'CREATE TABLE' "$WORK/schema_fresh.txt") tables"; else echo "FAIL: the migrated schema is not schema.sql's"; head -30 "$WORK/d.txt"; status=1; fi

[ $VERBOSE = 0 ] || { echo "== rows after the migration"; cat "$WORK/data_1.txt" | cut -c1-240; }
[ $status = 0 ] && echo "ALL GREEN: $FROM migrates" || echo "FAILED"
exit $status
