"""The commands of phase 6 (capabilities): none yet.

``scripts/new-asis-skill.py`` generated this module so that the phase exists in the plugin from the first commit of
the plan that implements it. ``register`` adds the subcommands of the phase to ``commands`` (the subparsers action of
``sdlc-asis.py``) and returns their handlers by name. If the phase renders files after ``apply``, a ``RENDERERS``
dict maps ``"capabilities"`` to the function that writes them and returns the paths it wrote. The contract is described
in ``cli_registry``; no other file changes to add a command.
"""
from __future__ import annotations

import argparse

from .cli_registry import Handler


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    return {}
