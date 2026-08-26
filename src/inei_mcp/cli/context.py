"""Global flags, the run loop, and the exception -> exit-code bridge.

The same six global options are attached to the group *and* to every
subcommand (Arsenal spec §1: "parsed before the subcommand, and also accepted
after it"). They never reach a command callback — each one's callback stores
the value on a shared :class:`CLIContext`, so command signatures stay clean.
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

import click

from ..cache import CacheBackend, build_cache, default_cache_dir
from ..client import INEIClient
from ..config import get_settings
from ..exceptions import (
    INEIError,
    INEIUsageError,
    error_code_for,
    exit_code_for,
    hint_for,
)
from . import render as R

#: Legacy `-o pretty|json` selected a format, not a file. Kept working.
LEGACY_OUTPUT_VALUES = {"pretty": "json", "json": "json"}

DEFAULT_MAX_ROWS = 1000


@dataclass
class CLIContext:
    """Everything the global flags configure, resolved once per invocation."""

    fmt: str = "table"
    output: Path | None = None
    quiet: bool = False
    no_color: bool = False
    refresh: bool = False
    no_cache: bool = False
    cache_dir: Path = field(default_factory=default_cache_dir)

    @property
    def color(self) -> bool:
        return R.color_enabled(self.no_color)

    def note(self, message: str) -> None:
        R.note(message, quiet=self.quiet, color=self.color)

    def build_cache(self) -> CacheBackend:
        return build_cache("none" if self.no_cache else "disk", self.cache_dir)


def _ctx() -> CLIContext:
    """The CLIContext for this invocation, creating it on first touch."""
    click_ctx = click.get_current_context(silent=True)
    if click_ctx is None:  # pragma: no cover - only when called outside click
        return CLIContext()
    return click_ctx.ensure_object(CLIContext)


def _store(attr: str) -> Callable[[click.Context, click.Parameter, Any], Any]:
    """Build a click callback that stores a non-None value on the CLIContext."""

    def _cb(click_ctx: click.Context, param: click.Parameter, value: Any) -> Any:
        if value is None or value is False:
            return value
        state = click_ctx.ensure_object(CLIContext)
        setattr(state, attr, value)
        return value

    return _cb


def _store_output(click_ctx: click.Context, param: click.Parameter, value: Any) -> Any:
    """`-o FILE`, with the pre-Arsenal `-o pretty|json` spelling still honoured."""
    if value is None:
        return value
    state = click_ctx.ensure_object(CLIContext)
    legacy = LEGACY_OUTPUT_VALUES.get(str(value).lower())
    if legacy is not None:
        state.fmt = legacy
        R.note(
            f"note: '-o {value}' is the legacy format flag; use '--format {legacy}'.",
            quiet=state.quiet,
            color=state.color,
        )
        return None
    state.output = Path(value)
    return value


def _store_json_alias(click_ctx: click.Context, param: click.Parameter, value: Any) -> Any:
    """Hidden `--json` alias for `--format json` (spec §8 compatibility)."""
    if value:
        click_ctx.ensure_object(CLIContext).fmt = "json"
    return value


#: The global options, in the order `describe` reports them.
GLOBAL_OPTION_NAMES = (
    "--format",
    "--output",
    "--quiet",
    "--no-color",
    "--refresh",
    "--no-cache",
)


def _global_option_list(include_json: bool) -> list[Callable]:
    """The spec's global flags, as click option decorators."""
    options = [
        click.option(
            "-f",
            "--format",
            "fmt",
            type=click.Choice(R.FORMATS),
            default=None,
            expose_value=False,
            callback=_store("fmt"),
            help="Output format: table (default), json, jsonl, csv, md.",
        ),
        click.option(
            "-o",
            "--output",
            "output",
            default=None,
            expose_value=False,
            callback=_store_output,
            help="Write to FILE instead of stdout.",
        ),
        click.option(
            "-q",
            "--quiet",
            is_flag=True,
            default=None,
            expose_value=False,
            callback=_store("quiet"),
            help="Suppress notes and progress on stderr.",
        ),
        click.option(
            "--no-color",
            is_flag=True,
            default=None,
            expose_value=False,
            callback=_store("no_color"),
            help="Disable ANSI colour (also honours NO_COLOR).",
        ),
        click.option(
            "--refresh",
            is_flag=True,
            default=None,
            expose_value=False,
            callback=_store("refresh"),
            help="Ignore the cached response, refetch, rewrite the cache.",
        ),
        click.option(
            "--no-cache",
            is_flag=True,
            default=None,
            expose_value=False,
            callback=_store("no_cache"),
            help="Neither read nor write the disk cache.",
        ),
        click.option(
            "--json",
            "json_alias",
            is_flag=True,
            default=None,
            hidden=True,
            expose_value=False,
            callback=_store_json_alias,
            help="Alias for --format json.",
        ),
    ]
    if not include_json:
        options.pop()
    return options


def global_options(f: Callable) -> Callable:
    """Attach the spec's global flags (plus the hidden --json alias)."""
    for option in reversed(_global_option_list(include_json=True)):
        f = option(f)
    return f


def global_options_no_json(f: Callable) -> Callable:
    """Same, minus --json — for commands that define their own --json flag."""
    for option in reversed(_global_option_list(include_json=False)):
        f = option(f)
    return f


def meta(**kwargs: Any) -> Callable:
    """Annotate a command callback with manifest extras (`describe` reads these)."""

    def _decorator(f: Callable) -> Callable:
        f.__cli_meta__ = kwargs  # type: ignore[attr-defined]
        return f

    return _decorator


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------

def fail(exc: BaseException, command: str) -> None:
    """Print the error envelope (stdout) + a human line (stderr), then exit."""
    state = _ctx()
    code = error_code_for(exc)
    payload = R.error_envelope(command, code, str(exc), hint_for(exc))
    if state.fmt in ("json", "jsonl"):
        R.emit(R.to_json(payload), None)
    print(f"error [{code}]: {exc}", file=sys.stderr)
    if not state.quiet:
        print(f"hint: {payload['error']['hint']}", file=sys.stderr)
    sys.exit(exit_code_for(exc))


def run_command(
    command: str,
    call: Callable[[INEIClient], Awaitable[Any]],
    rows_of: Callable[[Any], list[dict]],
    meta_of: Callable[[Any], dict] | None = None,
    title: str | None = None,
) -> None:
    """Run one core call, render it, and map any failure onto an exit code."""
    state = _ctx()
    cache = state.build_cache()

    async def _runner() -> tuple[Any, bool]:
        async with INEIClient(get_settings(), cache=cache, refresh=state.refresh) as client:
            data = await call(client)
            return data, client.served_from_cache

    try:
        data, cached = asyncio.run(_runner())
    except INEIError as exc:  # domain failures -> spec exit codes
        fail(exc, command)
        return
    except KeyboardInterrupt:  # pragma: no cover - interactive only
        sys.exit(130)

    rows = rows_of(data)
    payload = R.envelope(
        command, data, rows, cached=cached, meta=meta_of(data) if meta_of else {}
    )
    text = R.render(state.fmt, payload, rows, title=title or command, color=state.color)
    R.emit(text, state.output)
    if state.output is not None:
        state.note(f"wrote {len(rows)} rows -> {state.output}")


def run_stream(
    command: str,
    pages: Callable[[INEIClient], AsyncIterator[list[dict]]],
    max_rows: int = DEFAULT_MAX_ROWS,
    title: str | None = None,
    data_of: Callable[[list[dict]], Any] | None = None,
) -> None:
    """Bulk variant: consume an async page generator, streaming in jsonl/csv.

    ``jsonl`` and ``csv`` write each page as it arrives (constant memory);
    ``table``/``md``/``json`` buffer, because they need every row to lay out.
    """
    state = _ctx()
    cache = state.build_cache()
    streaming = state.fmt in ("jsonl", "csv") and state.output is None
    collected: list[dict] = []
    header_written = False
    fieldnames: list[str] = []
    total = 0

    async def _runner() -> bool:
        nonlocal header_written, fieldnames, total
        async with INEIClient(get_settings(), cache=cache, refresh=state.refresh) as client:
            async for page in pages(client):
                if not page:
                    continue
                if total >= max_rows:
                    break
                page = page[: max_rows - total]
                total += len(page)
                if streaming:
                    if state.fmt == "jsonl":
                        sys.stdout.write(R.rows_to_jsonl(page))
                    else:
                        if not header_written:
                            fieldnames = list(page[0].keys())
                            header_written = True
                            sys.stdout.write(R.rows_to_csv(page))
                        else:
                            body = R.rows_to_csv(page).split("\n", 1)[1]
                            sys.stdout.write(body)
                    sys.stdout.flush()
                else:
                    collected.extend(page)
                state.note(f"fetched {total} rows...")
            return client.served_from_cache

    try:
        cached = asyncio.run(_runner())
    except INEIError as exc:
        fail(exc, command)
        return
    except KeyboardInterrupt:  # pragma: no cover - interactive only
        sys.exit(130)

    if streaming:
        state.note(f"done: {total} rows.")
        return

    rows = collected
    data = data_of(rows) if data_of else {"rows": rows}
    payload = R.envelope(
        command, data, rows, cached=cached, meta={"max": max_rows, "truncated": total >= max_rows}
    )
    text = R.render(state.fmt, payload, rows, title=title or command, color=state.color)
    R.emit(text, state.output)
    if state.output is not None:
        state.note(f"wrote {len(rows)} rows -> {state.output}")


def usage_error(message: str, hint: str | None = None) -> None:
    """Raise a spec-shaped usage failure (exit 2)."""
    raise INEIUsageError(message, hint=hint)
