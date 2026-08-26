"""Command-line interface for inei-mcp.

Architecture (scalable by design):
    core/<domain>.py   -> pure async logic, one module per domain
    tools/<domain>.py  -> MCP tool wrappers around core/<domain>.py
    cli/commands.py    -> `inei <domain> <command>` groups around core/<domain>.py
    cli/render.py      -> the five output formats + the JSON envelope
    cli/context.py     -> global flags, run loop, exception -> exit code
    cli/describe.py    -> the agent-readable manifest, walked out of the parser

Adding a new capability means adding one function to core/, then wiring it up
in both tools/ and cli/commands.py — each wiring is a few lines.
"""

from __future__ import annotations

import sys

import click
from dotenv import load_dotenv

from .. import __version__
from ..exceptions import INEIUsageError
from . import commands as domain_commands
from . import describe as describe_mod
from . import render as R
from .context import (
    CLIContext,
    _ctx,
    fail,
    global_options,
    global_options_no_json,
    meta,
)


@click.group()
@click.version_option(version=__version__, prog_name="inei")
@global_options
@click.pass_context
def cli(ctx: click.Context) -> None:
    """inei - CLI for INEI Peru statistics (Census 2017, indicators, geography).

    Talks to the same public INEI Estadist API, through the same client and
    core functions, as the `inei-mcp` MCP server. Use `inei mcp` to start the
    MCP server itself, and `inei describe --json` to learn every command.

    \b
    Examples:
      inei describe --json
      inei ubigeo departments -f csv -o departments.csv
      inei indicators search "agua potable" -f json
      inei indicators search poblacion --all --max 500 -f jsonl
      inei census profile --id-geografia 2150000
      inei cache stats
    """
    ctx.ensure_object(CLIContext)
    load_dotenv()


domain_commands.register(cli)


# --------------------------------------------------------------------------
# describe — agent discovery
# --------------------------------------------------------------------------

@cli.command("describe")
@click.argument("command", required=False)
@click.option("--json", "as_json", is_flag=True, help="Emit the machine-readable manifest.")
@global_options_no_json
@meta(
    row_fields=["name", "summary", "supports_all"],
    examples=["inei describe", "inei describe --json", "inei describe 'indicators search' --json"],
)
def describe(command: str | None, as_json: bool) -> None:
    """Describe this CLI: commands, options, formats, exit codes."""
    state = _ctx()
    manifest = describe_mod.build_manifest(cli)

    if command:
        entry = next((c for c in manifest["commands"] if c["name"] == command), None)
        if entry is None:
            entry = next(
                (c for c in manifest["commands"] if c["name"].split()[-1] == command), None
            )
        if entry is None:
            fail(
                INEIUsageError(
                    f"unknown command: {command}",
                    hint="Run `inei describe --json` for the list of commands.",
                ),
                "describe",
            )
            return
        manifest = {**manifest, "commands": [entry]}

    if as_json or state.fmt in ("json", "jsonl"):
        R.emit(R.to_json(manifest), state.output)
        return
    if state.fmt in ("csv", "md", "table"):
        rows = [
            {
                "name": c["name"],
                "summary": c["summary"],
                "supports_all": c["supports_all"],
                "examples": len(c["examples"]),
            }
            for c in manifest["commands"]
        ]
        if state.fmt == "table":
            R.emit(describe_mod.render_human(manifest), state.output)
        else:
            R.emit(R.render(state.fmt, {}, rows, color=state.color), state.output)


# --------------------------------------------------------------------------
# cache — the cross-process disk cache
# --------------------------------------------------------------------------

@cli.group("cache")
@global_options
def cache_group() -> None:
    """Inspect or clear the persistent response cache."""


@cache_group.command("stats")
@global_options
@meta(
    row_fields=["backend", "location", "entries", "expired", "bytes"],
    examples=["inei cache stats", "inei cache stats -f json"],
)
def cache_stats() -> None:
    """Entry counts and size of the disk cache."""
    state = _ctx()
    stats = state.build_cache().stats()
    payload = R.envelope("cache stats", stats, [stats], cached=False)
    R.emit(R.render(state.fmt, payload, [stats], title="Cache", color=state.color), state.output)


@cache_group.command("clear")
@global_options
@meta(row_fields=["removed", "location"], examples=["inei cache clear"])
def cache_clear() -> None:
    """Delete every cached response."""
    state = _ctx()
    backend = state.build_cache()
    removed = backend.clear()
    row = {"removed": removed, "location": backend.location}
    payload = R.envelope("cache clear", row, [row], cached=False)
    R.emit(R.render(state.fmt, payload, [row], title="Cache cleared", color=state.color), state.output)


@cache_group.command("path")
@global_options
@meta(row_fields=["location"], examples=["inei cache path"])
def cache_path() -> None:
    """Print the cache directory."""
    state = _ctx()
    row = {"location": state.build_cache().location}
    payload = R.envelope("cache path", row, [row], cached=False)
    if state.fmt == "table":
        R.emit(row["location"], state.output)
        return
    R.emit(R.render(state.fmt, payload, [row], title="Cache path", color=state.color), state.output)


# --------------------------------------------------------------------------
# mcp — run the MCP stdio server from the same executable
# --------------------------------------------------------------------------

@cli.command("mcp")
@meta(row_fields=[], examples=["inei mcp"])
def mcp_serve() -> None:
    """Start the MCP stdio server (same as running `inei-mcp` directly)."""
    from ..server import main as server_main

    server_main()


def _argv_format() -> str:
    """Best-effort format detection for failures that happen during parsing."""
    argv = sys.argv[1:]
    if "--json" in argv:
        return "json"
    for i, arg in enumerate(argv):
        if arg in ("-f", "--format") and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--format="):
            return arg.split("=", 1)[1]
    return "table"


def main() -> None:
    """Entry point: run click, then translate failures into spec exit codes."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):  # pragma: no cover - exotic streams
            pass
    try:
        cli.main(standalone_mode=False)
    except click.exceptions.Exit as exc:  # --help / --version
        sys.exit(exc.exit_code)
    except click.exceptions.Abort:  # pragma: no cover - interactive only
        sys.exit(130)
    except click.UsageError as exc:
        command = exc.ctx.command_path if exc.ctx else "inei"
        payload = R.error_envelope(
            command.replace("inei ", "", 1),
            "usage",
            exc.format_message(),
            "Run `inei describe --json` to see valid commands and options.",
        )
        if _argv_format() in ("json", "jsonl"):
            R.emit(R.to_json(payload), None)
        print(f"error [usage]: {exc.format_message()}", file=sys.stderr)
        if exc.ctx is not None:
            print(exc.ctx.get_usage(), file=sys.stderr)
        sys.exit(2)
    except click.ClickException as exc:  # pragma: no cover - defensive
        print(f"error [usage]: {exc.format_message()}", file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
