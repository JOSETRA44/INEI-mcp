"""Output rendering for the CLI — one layer, five formats.

A command computes two things: ``data`` (the full nested payload, what the MCP
tool returns) and ``rows`` (a flat list of dicts). ``table``/``csv``/``md``/
``jsonl`` project the rows; ``json`` wraps everything in the Arsenal envelope.

Data goes to stdout, notes and warnings go to stderr — always, in every format,
so ``inei ... -f jsonl | jq`` never sees decoration.
"""

from __future__ import annotations

import csv
import io
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, TextIO

FORMATS = ("table", "json", "jsonl", "csv", "md")

SOURCE = "inei"
API_NAME = "INEI Estadist"

_MAX_CELL = 48  # table cells are truncated; use -f json/csv for full values


# ---------------------------------------------------------------------------
# envelopes
# ---------------------------------------------------------------------------

def utcnow_iso() -> str:
    """``2026-08-20T14:03:11Z`` — the envelope's ``fetched_at``."""
    return (
        datetime.now(tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def envelope(
    command: str,
    data: Any,
    rows: list[dict],
    cached: bool = False,
    meta: dict | None = None,
) -> dict[str, Any]:
    """Build the success envelope (Arsenal spec §1)."""
    return {
        "ok": True,
        "command": command,
        "source": SOURCE,
        "fetched_at": utcnow_iso(),
        "cached": cached,
        "count": len(rows),
        "meta": meta or {},
        "data": data,
        "rows": rows,
    }


def error_envelope(command: str, code: str, message: str, hint: str) -> dict[str, Any]:
    """Build the failure envelope (Arsenal spec §1)."""
    return {
        "ok": False,
        "command": command,
        "source": SOURCE,
        "fetched_at": utcnow_iso(),
        "error": {"code": code, "message": message, "hint": hint},
    }


# ---------------------------------------------------------------------------
# format writers
# ---------------------------------------------------------------------------

def to_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _columns(rows: Iterable[dict]) -> list[str]:
    """Union of keys, first-seen order — keeps ragged rows renderable."""
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    return columns


csv_columns = _columns


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:,.4g}"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def rows_to_csv(
    rows: list[dict],
    fieldnames: list[str] | None = None,
    header: bool = True,
) -> str:
    """CSV for ``rows``.

    Streaming writers pass the ``fieldnames`` fixed by the first page and
    ``header=False`` for later pages, so every row lands under the right column
    even if a later page's dicts are ordered or shaped differently.
    """
    if not rows:
        return ""
    fieldnames = fieldnames or _columns(rows)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
    if header:
        writer.writeheader()
    for row in rows:
        writer.writerow({k: _cell(row.get(k)) for k in fieldnames})
    return buf.getvalue()


def rows_to_jsonl(rows: list[dict]) -> str:
    return "".join(
        json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in rows
    )


def rows_to_md(rows: list[dict]) -> str:
    """GitHub-flavoured Markdown table."""
    if not rows:
        return "_(no rows)_\n"
    columns = _columns(rows)
    lines = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for row in rows:
        cells = [_cell(row.get(c)).replace("|", "\\|").replace("\n", " ") for c in columns]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def rows_to_table(rows: list[dict], title: str = "", color: bool = True) -> str:
    """Fixed-width text table. No dependency on rich — ANSI is opt-out."""
    if not rows:
        return f"{title}: no rows.\n" if title else "no rows.\n"

    columns = _columns(rows)
    cells = [[_cell(row.get(c))[:_MAX_CELL] for c in columns] for row in rows]
    widths = [
        max(len(str(col)), *(len(r[i]) for r in cells)) if cells else len(str(col))
        for i, col in enumerate(columns)
    ]

    def _bold(text: str) -> str:
        return f"\033[1;36m{text}\033[0m" if color else text

    out: list[str] = []
    if title:
        out.append(_bold(title))
    header = "  ".join(str(c).ljust(w) for c, w in zip(columns, widths, strict=True))
    out.append(_bold(header))
    out.append("  ".join("-" * w for w in widths))
    for row_cells in cells:
        out.append("  ".join(c.ljust(w) for c, w in zip(row_cells, widths, strict=True)))
    return "\n".join(out) + "\n"


def render(
    fmt: str,
    payload: dict,
    rows: list[dict],
    title: str = "",
    color: bool = True,
) -> str:
    """Serialize an already-built envelope in ``fmt``."""
    if fmt == "json":
        return to_json(payload)
    if fmt == "jsonl":
        return rows_to_jsonl(rows)
    if fmt == "csv":
        return rows_to_csv(rows)
    if fmt == "md":
        return rows_to_md(rows)
    return rows_to_table(rows, title=title, color=color)


# ---------------------------------------------------------------------------
# emission
# ---------------------------------------------------------------------------

def emit(text: str, output: Path | None, stream: TextIO | None = None) -> None:
    """Write ``text`` to ``output`` (a file) or to stdout."""
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
        return
    out = stream or sys.stdout
    out.write(text)
    if text and not text.endswith("\n"):
        out.write("\n")


def note(message: str, quiet: bool = False, color: bool = True) -> None:
    """Progress/warning line — stderr only, silenced by ``--quiet``."""
    if quiet:
        return
    text = f"\033[33m{message}\033[0m" if color else message
    print(text, file=sys.stderr)


def color_enabled(no_color: bool) -> bool:
    """ANSI on, unless ``--no-color``, ``NO_COLOR``, or a redirected stdout."""
    if no_color or os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()
