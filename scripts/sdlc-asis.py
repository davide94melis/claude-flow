#!/usr/bin/env python3
"""Launcher of the as-is tooling (package ``sdlc_asis``).

    python plugins/sdlc-suite/scripts/sdlc-asis.py --help
    python plugins/sdlc-suite/scripts/sdlc-asis.py <command> --help

``--help`` lists the commands and ``<command> --help`` their options (``apply --accept all|none|ID,ID``, for one).
Each command is registered by a module ``sdlc_asis/cli_<name>.py``, which describes it; this file does not list them.

The folder that holds this file is put at the head of ``sys.path`` so that ``sdlc_asis`` is
found from any working directory. Nothing else is added: the interpreter decides where the
dependencies (PyYAML, jsonschema) come from.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sdlc_asis.__main__ import main  # noqa: E402  (needs the sys.path entry above)

if __name__ == "__main__":
    sys.exit(main())
