"""The fixed content of the backend-bridge project (``make_backend_project`` of conftest.py) that tests refer to.

Tests import it with ``from backend_data import ...``: in prepend mode pytest puts this folder on ``sys.path`` (the same way
``tests/context`` gets ``ctx_helpers``), and conftest.py cannot be imported by name because the folders above have one too.
"""
from __future__ import annotations

REPO = "ba-back-end"
SLICE = "ba-back-end:it.demo.job"  # the slice the project selects: a Java job, its crontab and its script
JAVA_PATH = "src/main/java/it/demo/job/NightlyBilling.java"
JAVA = f"@{REPO}/{JAVA_PATH}"
CRONTAB = f"@{REPO}/ops/crontab"
SCRIPT = f"@{REPO}/ops/run-nightly.sh"
OTHER_JAVA = f"@{REPO}/src/main/java/it/demo/a/A.java"  # a Java file of another slice of the same repo
EMAIL = "ops-alerts@example.com"
CRON_EMAIL = "cron-owner@example.com"

JAVA_SRC = (
    "// Rif. ultima modifica: TKT-100\n"
    "package it.demo.job;\n"
    "\n"
    "public class NightlyBilling {\n"
    f'    private static final String ALERT_TO = "{EMAIL}";\n'
    "    private static final long DAILY_LIMIT = 5000;\n"
    "\n"
    "    public static void main(String[] args) {\n"
    "        long amount = Long.parseLong(args[0]);\n"
    "        if (amount > DAILY_LIMIT) {\n"
    '            throw new IllegalStateException("amount above the daily limit");\n'
    "        }\n"
    '        System.out.println("billed " + amount + " to " + ALERT_TO);\n'
    "    }\n"
    "}\n"
)
CRONTAB_SRC = (
    "# Rif. ultima modifica: TKT-100\n"
    f"MAILTO={CRON_EMAIL}\n"
    "0 23 * * * /opt/app/ops/run-nightly.sh\n"
)
SCRIPT_SRC = (
    "# Rif. ultima modifica: TKT-100\n"
    "#!/bin/sh\n"
    'exec java it.demo.job.NightlyBilling "$1"\n'
)
