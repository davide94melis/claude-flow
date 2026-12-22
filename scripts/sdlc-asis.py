#!/usr/bin/env python3
"""Launcher of the as-is tooling (package ``sdlc_asis``).

    python plugins/sdlc-suite/scripts/sdlc-asis.py validate <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py apply <project_root> --proposals PATH --by NAME [--accept all|none|ID,ID]
    python plugins/sdlc-suite/scripts/sdlc-asis.py repos <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py scan <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-extract <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py select <project_root> --slices ID[,ID] --by NAME [--ranking A|B]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-prepare <project_root> [--slices ID[,ID]] [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-ingest <project_root> --result PATH [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]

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
