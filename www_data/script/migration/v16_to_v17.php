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

if (PHP_SAPI !== "cli") {
    http_response_code(404);
    exit;
}

require_once __DIR__ . "/../../config.php";
require_once __DIR__ . "/../../lib/db_ops.php";
require_once __DIR__ . "/../../lib/upgrade.php";

// The output is short whatever the data: one line per step ("[+1.2s]" = seconds since the line before), lists capped (upgrade_list()),
// and a failure says the step it stopped in (upgrade_failure()).
print("MONCYCLE.APP: DB migration from v16 to v17, run by script/auto_upgrade.php (which checks the version of the database first: DO NOT RUN IT ASIDE).");
print(PHP_EOL);

$db = db_ops_open();
$db->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);

// MariaDB commits at every ALTER TABLE, and the Docker entrypoint runs this script again after a failure: every step looks at what is
// there before it acts, so that a second run finishes the first. A step that moves data goes before upgrade_run_sql(), which sets the
// version last.
try {

    upgrade_step("reading v16_to_v17.sql");
    $v16_to_v17_schema_migration = file_get_contents(__DIR__ . "/v16_to_v17.sql");

    if ($v16_to_v17_schema_migration === false) {
        throw new RuntimeException("cannot read v16_to_v17.sql: nothing has been changed");
    }

    upgrade_run_sql($db, $v16_to_v17_schema_migration);

    print("DONE in " . round(upgrade_elapsed_seconds(), 1) . "s");
    print(PHP_EOL);

} catch (\Throwable $th) {
    $failure = upgrade_failure($db, $th, "v16_to_v17");
    $db = null;

    throw $failure;
}

$db = null;
