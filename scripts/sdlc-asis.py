#!/usr/bin/env python3
"""Launcher of the as-is tooling (package ``sdlc_asis``).

    python -I sdlc-asis.py validate <project_root> [--sdlc-local PATH]

Isolated mode (``-I``) leaves the script folder, the current directory, PYTHONPATH and the user
site-packages out of ``sys.path``. The folder that holds this file is therefore put there
explicitly before the package is imported.
"""
import importlib.util
import site
import sys
from pathlib import Path

DEPENDENCIES = ("yaml", "jsonschema")


def _fall_back_to_user_site() -> None:
    """Make dependencies installed with ``pip install --user`` importable under ``-I``.

    On some machines PyYAML lives only in the user site-packages, which ``-I`` hides. Only when a
    dependency is missing is that folder appended, and at the END of ``sys.path``: nothing there
    can shadow the standard library, the package or a dependency found in the normal install.
    """
    if all(importlib.util.find_spec(name) is not None for name in DEPENDENCIES):
        return
    user_site = site.getusersitepackages()
    if Path(user_site).is_dir() and user_site not in sys.path:
        sys.path.append(user_site)


sys.path.insert(0, str(Path(__file__).resolve().parent))
_fall_back_to_user_site()

from sdlc_asis.__main__ import main  # noqa: E402  (needs the sys.path entries above)

if __name__ == "__main__":
    sys.exit(main())
