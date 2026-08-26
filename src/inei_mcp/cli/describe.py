"""`inei describe` — the manifest an agent reads instead of documentation.

Nothing here is hand-written: the command list is walked out of
``click.Group.commands`` and each command's ``params``, so a new subcommand
shows up in the manifest the moment it is registered.
"""

from __future__ import annotations

import shlex
from typing import Any, Iterator

import click

from .. import __version__
from ..config import DEFAULT_BASE_URL
from ..exceptions import EXIT_CODES
from . import render as R
from .context import GLOBAL_OPTION_NAMES

EXIT_CODE_MEANINGS = {
    "0": "success (an empty result set is still success)",
    "1": "API returned an error or an unexpected response",
    "2": "usage error (bad flag, bad argument, unknown format)",
    "3": "resource not found",
    "4": "auth or configuration error",
    "5": "rate limited or quota exhausted",
    "6": "network failure or timeout",
}


def _type_name(param: click.Parameter) -> str:
    """click type -> a JSON-schema-ish name an agent can act on."""
    ptype = param.type
    if isinstance(ptype, click.Choice):
        return "enum[" + "|".join(str(c) for c in ptype.choices) + "]"
    if isinstance(ptype, click.IntRange):
        return "integer"
    if getattr(param, "is_flag", False):
        return "boolean"
    return {"text": "string", "integer": "integer", "float": "number"}.get(
        ptype.name, ptype.name
    )


def _is_global(param: click.Parameter) -> bool:
    return any(opt in GLOBAL_OPTION_NAMES for opt in getattr(param, "opts", []))


def _json_default(value: Any) -> Any:
    """click's UNSET sentinel (and anything exotic) -> null."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return None if str(value).startswith("Sentinel.") else value
    if isinstance(value, (list, tuple)):
        return [_json_default(v) for v in value]
    return None


def _describe_param(param: click.Parameter) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": param.opts[0] if param.opts else param.name,
        "type": _type_name(param),
        "required": bool(param.required),
        "default": _json_default(param.default),
        "help": (getattr(param, "help", "") or "").strip(),
    }
    if isinstance(param, click.Option):
        entry["repeatable"] = bool(param.multiple)
    return entry


def walk(group: click.Group, prefix: str = "") -> Iterator[tuple[str, click.Command]]:
    """Yield ``(path, command)`` for every leaf command under ``group``."""
    for name, command in sorted(group.commands.items()):
        path = f"{prefix} {name}".strip()
        if isinstance(command, click.Group):
            yield from walk(command, path)
        else:
            yield path, command


def _command_meta(command: click.Command) -> dict[str, Any]:
    return dict(getattr(command.callback, "__cli_meta__", {}) or {})


def describe_command(path: str, command: click.Command) -> dict[str, Any]:
    """One manifest entry, derived from the command's own params."""
    extra = _command_meta(command)
    options = [
        _describe_param(p)
        for p in command.params
        if isinstance(p, click.Option) and not _is_global(p) and not p.hidden
    ]
    arguments = [
        _describe_param(p) for p in command.params if isinstance(p, click.Argument)
    ]
    return {
        "name": path,
        "summary": (command.short_help or command.help or "").strip().split("\n")[0],
        "arguments": arguments,
        "options": options,
        "row_fields": extra.get("row_fields", []),
        "supports_all": any("--all" in p.opts for p in command.params),
        "examples": extra.get("examples", []),
    }


def build_manifest(root: click.Group) -> dict[str, Any]:
    """The full machine-readable manifest (Arsenal spec §4)."""
    return {
        "name": "inei",
        "version": __version__,
        "source": {
            "api": R.API_NAME,
            "base_url": DEFAULT_BASE_URL,
            "auth": "none",
        },
        "formats": list(R.FORMATS),
        "exit_codes": {k: EXIT_CODE_MEANINGS[k] for k in sorted(EXIT_CODE_MEANINGS)},
        "error_codes": sorted(EXIT_CODES),
        "global_options": list(GLOBAL_OPTION_NAMES),
        "cache": {
            "backend": "disk",
            "ttl_seconds": {
                "/cpv/*, /ubigeo/* (Census 2017, department list)": 60 * 60 * 24 * 30,
                "/thematics/* (indicator tree)": 60 * 60 * 6,
            },
            "subcommand": "inei cache stats|clear|path",
        },
        "commands": [describe_command(path, cmd) for path, cmd in walk(root)],
    }


def render_human(manifest: dict[str, Any]) -> str:
    """The `describe` (no --json) summary."""
    lines = [
        f"{manifest['name']} {manifest['version']} - {manifest['source']['api']} "
        f"({manifest['source']['base_url']}, auth: {manifest['source']['auth']})",
        "",
        "formats: " + ", ".join(manifest["formats"]),
        "global:  " + " ".join(manifest["global_options"]),
        "",
        "commands:",
    ]
    width = max((len(c["name"]) for c in manifest["commands"]), default=0)
    for command in manifest["commands"]:
        flag = " [--all]" if command["supports_all"] else ""
        lines.append(f"  {command['name'].ljust(width)}  {command['summary']}{flag}")
    lines += ["", "exit codes:"]
    for code, meaning in manifest["exit_codes"].items():
        lines.append(f"  {code}  {meaning}")
    lines += ["", "Run `inei describe --json` for the machine-readable manifest."]
    return "\n".join(lines) + "\n"


def find_command(root: click.Group, path: str) -> click.Command | None:
    """Resolve ``'indicators search'`` (or ``'search'``) to its Command."""
    for cmd_path, command in walk(root):
        if cmd_path == path or cmd_path.split()[-1] == path:
            return command
    return None


def parse_example(root: click.Group, example: str) -> None:
    """Parse (never run) a documented example; raises on an invalid example.

    Examples may be shell pipelines (``... -f json | jq ...``); only the part
    this CLI actually sees is parsed.
    """
    argv = shlex.split(example.split("|")[0].strip())
    if argv and argv[0] == "inei":
        argv = argv[1:]
    command: click.Command = root
    parent: click.Context | None = None
    while argv and isinstance(command, click.Group):
        name = argv[0]
        sub = command.get_command(click.Context(command, parent=parent), name)
        if sub is None:
            raise click.UsageError(f"unknown command: {name}")
        parent = click.Context(command, info_name=name, parent=parent)
        command, argv = sub, argv[1:]
    ctx = click.Context(command, info_name=command.name, parent=parent)
    command.parse_args(ctx, list(argv))
