"""The registry of the subcommands of ``sdlc-asis``.

A command is added with ONE new file, ``sdlc_asis/cli_<name>.py``, and no line of ``__main__.py`` changes. The
module exposes

* ``register(commands) -> dict[str, Handler]``: it adds its parsers to ``commands`` (the subparsers action of the
  command line) and returns the handler of every command it added, by name; it may register nothing (``{}``);
* ``RENDERERS: dict[str, Renderer]`` (optional): for each phase whose files are written after ``apply``, the function
  that writes them and returns the paths it wrote, relative to the project root. ``apply`` calls the one that is
  registered for the phase of the proposals file it has just applied.

``discover`` imports the ``cli_*`` modules in name order; ``build`` lets each register itself; ``arrange`` fixes the
order in which the commands are listed. A command or a phase registered twice, a module that does not import and a
module without ``register`` stop the construction of the parser with a :class:`RegistryError` that names the module.

``validate`` and ``apply`` are not registered here: they stay in ``__main__.py``. A module can use neither name.
"""
from __future__ import annotations

import argparse
import importlib
import pkgutil
import re
from pathlib import Path
from types import ModuleType
from typing import Callable, Iterable, Sequence

Handler = Callable[[argparse.Namespace], int]
Renderer = Callable[[Path], list[str]]

COMMAND_MODULE_PREFIX = "cli_"
MAIN_MODULE = "sdlc_asis.__main__"
_THIS_MODULE = __name__.rpartition(".")[2]  # ``cli_registry``: it starts with the prefix but is no command module
_CONFLICT = re.compile(r"conflicting subparser: (.+)$")


class RegistryError(ValueError):
    """A command module cannot be imported, has no ``register``, or registers a command or a phase twice."""


def discover(package: str = "sdlc_asis") -> list[ModuleType]:
    """Import the ``cli_<name>.py`` modules of ``package`` in name order (the registry itself is not one of them).

    Raises:
        RegistryError: a module does not import (the message holds the module, the exception and its text), or has
            no ``register`` function.
    """
    folder = importlib.import_module(package)
    names = sorted(
        info.name
        for info in pkgutil.iter_modules(folder.__path__)
        if info.name.startswith(COMMAND_MODULE_PREFIX) and info.name != _THIS_MODULE
    )
    modules = []
    for name in names:
        qualified = f"{package}.{name}"
        try:
            module = importlib.import_module(qualified)
        except Exception as exc:  # any failure of the module: the error must name it, not show a traceback
            raise RegistryError(f"cannot import {qualified}: {type(exc).__name__}: {exc}") from exc
        if not callable(getattr(module, "register", None)):
            raise RegistryError(f"{qualified} has no register(commands) function")
        modules.append(module)
    return modules


def build(
    commands: argparse._SubParsersAction, modules: Iterable[ModuleType], *, owner: str = MAIN_MODULE
) -> tuple[dict[str, Handler], dict[str, Renderer]]:
    """Let each module register itself in ``commands``; return ``(handlers, renderers)`` by command and by phase.

    The commands that ``commands`` already holds belong to ``owner`` (the module that built the parser).

    Raises:
        RegistryError: a command or a phase is registered twice (the message names both modules), a module returns
            handlers that do not match the parsers it added, or ``RENDERERS`` is not a dict.
    """
    command_owners = {name: owner for name in commands.choices}
    phase_owners: dict[str, str] = {}
    handlers: dict[str, Handler] = {}
    renderers: dict[str, Renderer] = {}
    for module in modules:
        label = module.__name__
        known = set(commands.choices)
        try:
            registered = module.register(commands)
        except argparse.ArgumentError as exc:
            raise RegistryError(_argument_error(label, exc, command_owners)) from exc
        added = [name for name in commands.choices if name not in known]
        _check_handlers(label, registered, added, command_owners)
        command_owners.update(dict.fromkeys(added, label))
        handlers.update({name: registered[name] for name in added})
        found = getattr(module, "RENDERERS", {})
        if not isinstance(found, dict):
            raise RegistryError(f"{label}.RENDERERS must be a dict of phase to renderer, not {type(found).__name__}")
        for phase, render in found.items():
            if phase in phase_owners:
                raise RegistryError(_twice("renderer for phase", phase, phase_owners[phase], label))
            phase_owners[phase] = label
            renderers[phase] = render
    return handlers, renderers


def arrange(commands: argparse._SubParsersAction, first: Sequence[str]) -> None:
    """List the commands of ``first`` that are registered first, in that order, and the others after them in the
    order they were registered; build the ``{a,b,c}`` text of the usage line from the result.

    It uses ``_choices_actions``, where argparse keeps the lines of ``--help``: the byte-for-byte test of ``--help``
    (``test_asis_cli_registry.py``) fails if a Python version moves it.
    """
    present = commands.choices
    ordered = list(dict.fromkeys([name for name in first if name in present] + list(present)))
    parsers = {name: present[name] for name in ordered}
    present.clear()
    present.update(parsers)
    position = {name: index for index, name in enumerate(ordered)}
    commands._choices_actions.sort(key=lambda action: position[action.dest])
    commands.metavar = "{" + ",".join(ordered) + "}"


def _twice(kind: str, name: str, first: str, second: str) -> str:
    if first == second:
        return f"{first} registers the {kind} {name!r} twice"
    return f"the {kind} {name!r} is registered by both {first} and {second}"


def _argument_error(label: str, exc: argparse.ArgumentError, owners: dict[str, str]) -> str:
    conflict = _CONFLICT.search(exc.message or "")
    if conflict is None:
        return f"{label} could not register its commands: {exc}"
    name = conflict.group(1)
    return _twice("command", name, owners.get(name, label), label)


def _check_handlers(label: str, registered: object, added: list[str], owners: dict[str, str]) -> None:
    if not isinstance(registered, dict):
        raise RegistryError(f"{label}.register must return a dict of handlers, not {type(registered).__name__}")
    for name in registered:
        if name in owners:
            raise RegistryError(_twice("command", name, owners[name], label))
    without_parser = sorted(set(registered) - set(added))
    without_handler = [name for name in added if name not in registered]
    if without_parser or without_handler:
        raise RegistryError(
            f"{label}.register returned handlers that do not match the parsers it added: "
            f"no parser for {without_parser}, no handler for {without_handler}"
        )
