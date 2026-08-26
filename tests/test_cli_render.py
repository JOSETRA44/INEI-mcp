"""Rendering layer: five formats, the envelope, and UTF-8 — no network.

Arsenal spec section 1 (output contract), section 6.1/6.2 (format + envelope
tests) and section 9 (Windows console encoding).
"""

from __future__ import annotations

import csv
import io
import json
import sys

import pytest

from inei_mcp.cli import render as R
from inei_mcp.cli.main import main
from inei_mcp.exceptions import INEINotFoundError, hint_for

# Accented Peruvian place names on purpose: section 9 exists because these die
# on a cp1252 console.
ROWS = [
    {"ubigeo": "020000", "nombre": "Áncash", "poblacion": 1180638},
    {"ubigeo": "100000", "nombre": "Huánuco", "poblacion": 721047},
]

#: Second row has a key the first lacks and lacks one the first has.
RAGGED = [
    {"ubigeo": "150000", "nombre": "Lima"},
    {"nombre": "Cañete", "provincia": "Cañete", "poblacion": 226000},
]


def env(rows: list[dict], command: str = "ubigeo departments") -> dict:
    return R.envelope(command, {"departments": rows}, rows)


# ---------------------------------------------------------------------------
# 6.1 every format renders the same rows
# ---------------------------------------------------------------------------

class TestEveryFormatRendersTheSameRows:
    @pytest.mark.parametrize("fmt", R.FORMATS)
    def test_every_format_contains_every_row_name(self, fmt):
        out = R.render(fmt, env(ROWS), ROWS, color=False)
        assert "Áncash" in out
        assert "Huánuco" in out

    def test_json_envelope_carries_the_rows_verbatim(self):
        payload = json.loads(R.render("json", env(ROWS), ROWS, color=False))
        assert payload["rows"] == ROWS

    def test_jsonl_emits_one_object_per_row(self):
        lines = R.render("jsonl", env(ROWS), ROWS, color=False).splitlines()
        assert [json.loads(line) for line in lines] == ROWS

    def test_csv_header_lists_every_column(self):
        reader = csv.reader(io.StringIO(R.rows_to_csv(ROWS)))
        assert next(reader) == ["ubigeo", "nombre", "poblacion"]

    def test_csv_body_has_one_line_per_row(self):
        rows = list(csv.DictReader(io.StringIO(R.rows_to_csv(ROWS))))
        assert len(rows) == 2
        assert rows[0]["ubigeo"] == "020000"

    def test_md_has_header_separator_and_one_line_per_row(self):
        lines = R.rows_to_md(ROWS).strip().splitlines()
        assert lines[0].startswith("| ubigeo |")
        assert set(lines[1].replace("|", "").split()) == {"---"}
        assert len(lines) == 4  # header + separator + 2 rows

    def test_table_has_a_line_per_row_plus_title_header_rule(self):
        lines = R.rows_to_table(ROWS, title="Departments", color=False).strip().splitlines()
        assert lines[0] == "Departments"
        assert lines[1].split() == ["ubigeo", "nombre", "poblacion"]
        assert len(lines) == 5

    def test_table_without_color_emits_no_ansi_escapes(self):
        assert "\033[" not in R.rows_to_table(ROWS, title="Departments", color=False)

    def test_table_with_color_emits_ansi_escapes(self):
        assert "\033[1;36m" in R.rows_to_table(ROWS, title="Departments", color=True)


class TestEmptyRowsRenderInEveryFormat:
    @pytest.mark.parametrize("fmt", R.FORMATS)
    def test_no_format_raises_on_an_empty_result_set(self, fmt):
        # An empty result set is success (spec section 2), so every writer has
        # to survive it rather than blowing up on rows[0].
        R.render(fmt, env([]), [], color=False)

    def test_json_envelope_reports_zero_count(self):
        payload = json.loads(R.render("json", env([]), [], color=False))
        assert payload["count"] == 0
        assert payload["rows"] == []
        assert payload["ok"] is True

    def test_jsonl_of_no_rows_is_the_empty_string(self):
        assert R.rows_to_jsonl([]) == ""

    def test_csv_of_no_rows_is_the_empty_string(self):
        assert R.rows_to_csv([]) == ""

    def test_md_of_no_rows_says_so(self):
        assert R.rows_to_md([]) == "_(no rows)_\n"

    def test_table_of_no_rows_says_so_under_its_title(self):
        assert R.rows_to_table([], title="Departments", color=False) == "Departments: no rows.\n"

    def test_untitled_table_of_no_rows_still_says_so(self):
        assert R.rows_to_table([], color=False) == "no rows.\n"


class TestRaggedRows:
    def test_columns_are_the_union_of_keys_in_first_seen_order(self):
        assert R._columns(RAGGED) == ["ubigeo", "nombre", "provincia", "poblacion"]

    def test_csv_pads_a_missing_cell_with_the_empty_string(self):
        rows = list(csv.DictReader(io.StringIO(R.rows_to_csv(RAGGED))))
        assert rows[1]["ubigeo"] == ""
        assert rows[0]["poblacion"] == ""

    def test_md_row_has_one_cell_per_column_even_when_the_row_is_short(self):
        body = R.rows_to_md(RAGGED).strip().splitlines()[2:]
        assert all(line.count("|") == 5 for line in body)

    def test_table_columns_stay_aligned_across_ragged_rows(self):
        lines = R.rows_to_table(RAGGED, color=False).splitlines()
        # Header, rule and every data line share one width: a short row is
        # padded, not shifted. (No .strip() — the padding is the point.)
        assert len({len(line) for line in lines}) == 1

    def test_jsonl_keeps_each_row_exactly_as_authored(self):
        # jsonl is the streaming format: it must not invent padded keys.
        lines = R.rows_to_jsonl(RAGGED).splitlines()
        assert json.loads(lines[0]) == RAGGED[0]
        assert "ubigeo" not in json.loads(lines[1])

    @pytest.mark.parametrize("fmt", R.FORMATS)
    def test_no_format_raises_on_ragged_rows(self, fmt):
        R.render(fmt, env(RAGGED), RAGGED, color=False)


class TestCellFormatting:
    def test_none_becomes_an_empty_cell(self):
        assert R._cell(None) == ""

    def test_bool_is_lowercase_json_style(self):
        assert R._cell(True) == "true"
        assert R._cell(False) == "false"

    def test_float_gets_four_significant_digits(self):
        assert R._cell(79.3456) == "79.35"

    def test_nested_value_is_json_not_a_python_repr(self):
        assert R._cell({"a": 1}) == '{"a": 1}'

    def test_long_table_cell_is_truncated(self):
        long = "x" * 200
        out = R.rows_to_table([{"c": long}], color=False)
        assert ("x" * R._MAX_CELL) in out
        assert ("x" * (R._MAX_CELL + 1)) not in out

    def test_pipe_in_a_cell_is_escaped_so_the_md_table_survives(self):
        assert r"a\|b" in R.rows_to_md([{"c": "a|b"}])

    def test_newline_in_a_cell_is_flattened_in_md(self):
        assert "a b" in R.rows_to_md([{"c": "a\nb"}])


# ---------------------------------------------------------------------------
# 6.2 envelope shape
# ---------------------------------------------------------------------------

REQUIRED_KEYS = (
    "ok", "command", "source", "fetched_at", "cached", "count", "meta", "data", "rows",
)


class TestSuccessEnvelope:
    def test_has_every_key_the_spec_requires(self):
        payload = R.envelope("ubigeo departments", {"a": 1}, ROWS)
        assert set(REQUIRED_KEYS) <= set(payload)

    @pytest.mark.parametrize("n", [0, 1, 2, 25])
    def test_count_always_equals_len_rows(self, n):
        rows = [{"i": i} for i in range(n)]
        assert R.envelope("c", {}, rows)["count"] == len(rows) == n

    def test_ok_is_true(self):
        assert R.envelope("c", {}, [])["ok"] is True

    def test_source_identifies_the_tool(self):
        assert R.envelope("c", {}, [])["source"] == "inei"

    def test_cached_defaults_to_false_and_is_reported_when_set(self):
        assert R.envelope("c", {}, [])["cached"] is False
        assert R.envelope("c", {}, [], cached=True)["cached"] is True

    def test_meta_defaults_to_an_empty_dict_never_none(self):
        assert R.envelope("c", {}, [])["meta"] == {}

    def test_meta_is_carried_through(self):
        assert R.envelope("c", {}, [], meta={"total": 9})["meta"] == {"total": 9}

    def test_data_keeps_the_full_nested_payload(self):
        data = {"departments": ROWS, "tip": "..."}
        assert R.envelope("c", data, ROWS)["data"] == data

    def test_fetched_at_is_utc_iso_with_a_z_suffix(self):
        stamp = R.envelope("c", {}, [])["fetched_at"]
        assert stamp.endswith("Z")
        assert "+00:00" not in stamp
        assert len(stamp) == len("2026-08-20T14:03:11Z")


class TestErrorEnvelope:
    def _payload(self) -> dict:
        exc = INEINotFoundError("Resource not found: /cpv/fuente/", status_code=404)
        return R.error_envelope("census sources", "not_found", str(exc), hint_for(exc))

    def test_ok_is_false(self):
        assert self._payload()["ok"] is False

    def test_names_the_failing_command(self):
        assert self._payload()["command"] == "census sources"

    def test_carries_source_so_a_fanned_out_failure_is_attributable(self):
        # Spec section 1: an error that cannot say which tool produced it is
        # not actionable for an agent querying several tools at once.
        assert self._payload()["source"] == "inei"

    def test_has_fetched_at(self):
        assert self._payload()["fetched_at"].endswith("Z")

    def test_error_block_has_code_message_and_hint(self):
        assert set(self._payload()["error"]) == {"code", "message", "hint"}

    def test_hint_is_actionable_not_boilerplate(self):
        hint = self._payload()["error"]["hint"]
        assert hint
        # The not-found hint must point at the command that lists valid ids.
        assert "inei ubigeo departments" in hint

    def test_message_keeps_the_upstream_detail(self):
        assert "/cpv/fuente/" in self._payload()["error"]["message"]


# ---------------------------------------------------------------------------
# emission
# ---------------------------------------------------------------------------

class TestEmit:
    def test_writes_to_a_file_when_given_one(self, tmp_path):
        target = tmp_path / "out" / "departments.csv"
        R.emit(R.rows_to_csv(ROWS), target)
        assert "Áncash" in target.read_text(encoding="utf-8")

    def test_creates_missing_parent_directories(self, tmp_path):
        target = tmp_path / "deep" / "deeper" / "x.json"
        R.emit("{}", target)
        assert target.exists()

    def test_writes_to_the_given_stream_when_there_is_no_file(self):
        buf = io.StringIO()
        R.emit("hello", None, stream=buf)
        assert buf.getvalue() == "hello\n"

    def test_does_not_double_the_trailing_newline(self):
        buf = io.StringIO()
        R.emit("hello\n", None, stream=buf)
        assert buf.getvalue() == "hello\n"


class TestNotesGoToStderr:
    def test_note_writes_to_stderr(self, capsys):
        R.note("fetched 100 rows...", quiet=False, color=False)
        captured = capsys.readouterr()
        assert captured.out == ""  # stdout must stay pipeable
        assert "fetched 100 rows..." in captured.err

    def test_quiet_silences_the_note(self, capsys):
        R.note("fetched 100 rows...", quiet=True, color=False)
        assert capsys.readouterr().err == ""


class TestColorEnabled:
    def test_no_color_flag_disables_ansi(self, monkeypatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        assert R.color_enabled(no_color=True) is False

    def test_no_color_env_disables_ansi(self, monkeypatch):
        monkeypatch.setenv("NO_COLOR", "1")
        assert R.color_enabled(no_color=False) is False

    def test_redirected_stdout_disables_ansi(self, monkeypatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setattr(sys, "stdout", io.StringIO())  # not a tty
        assert R.color_enabled(no_color=False) is False


# ---------------------------------------------------------------------------
# section 9: UTF-8
# ---------------------------------------------------------------------------

ACCENTED = [
    {"ubigeo": "020000", "nombre": "Áncash"},
    {"ubigeo": "100000", "nombre": "Huánuco"},
    {"ubigeo": "150500", "nombre": "Cañete"},
]
NAMES = ["Áncash", "Huánuco", "Cañete"]


class TestUtf8RoundTrip:
    @pytest.mark.parametrize("fmt", R.FORMATS)
    def test_accented_place_names_survive_every_format(self, fmt):
        out = R.render(fmt, env(ACCENTED), ACCENTED, color=False)
        assert all(name in out for name in NAMES)

    def test_json_does_not_escape_non_ascii(self):
        # ensure_ascii=False: an agent piping to jq should see "Áncash", not
        # "Áncash".
        out = R.render("json", env(ACCENTED), ACCENTED, color=False)
        assert "\\u00c1" not in out
        assert json.loads(out)["rows"] == ACCENTED

    def test_jsonl_round_trips_back_to_the_same_rows(self):
        lines = R.rows_to_jsonl(ACCENTED).splitlines()
        assert [json.loads(line) for line in lines] == ACCENTED

    def test_csv_round_trips_back_to_the_same_rows(self):
        parsed = list(csv.DictReader(io.StringIO(R.rows_to_csv(ACCENTED))))
        assert [dict(row) for row in parsed] == ACCENTED

    def test_accents_survive_a_file_round_trip(self, tmp_path):
        target = tmp_path / "acentos.jsonl"
        R.emit(R.rows_to_jsonl(ACCENTED), target)
        back = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
        assert back == ACCENTED

    def test_accents_survive_a_note_on_stderr(self, capsys):
        R.note("descargando Huánuco...", quiet=False, color=False)
        assert "Huánuco" in capsys.readouterr().err


class _RecordingStream(io.StringIO):
    """A stdout stand-in that remembers how it was reconfigured."""

    def __init__(self) -> None:
        super().__init__()
        self.reconfigured: list[tuple] = []

    def reconfigure(self, *, encoding=None, errors=None, **kwargs):  # type: ignore[override]
        self.reconfigured.append((encoding, errors))

    def isatty(self) -> bool:
        return False


def test_main_forces_utf8_on_stdout_and_stderr(monkeypatch):
    """Spec section 9: without this, printing 'Áncash' dies on a cp1252 console."""
    out, err = _RecordingStream(), _RecordingStream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "argv", ["inei", "--version"])

    with pytest.raises(SystemExit) as excinfo:
        main()

    assert excinfo.value.code == 0
    assert out.reconfigured == [("utf-8", "replace")]
    assert err.reconfigured == [("utf-8", "replace")]


def test_main_survives_a_stream_that_cannot_be_reconfigured(monkeypatch):
    """Pytest/CI wrap stdout in objects without reconfigure(); that must not crash."""
    plain = io.StringIO()
    monkeypatch.setattr(sys, "stdout", plain)
    monkeypatch.setattr(sys, "stderr", plain)
    monkeypatch.setattr(sys, "argv", ["inei", "--version"])

    with pytest.raises(SystemExit) as excinfo:
        main()

    assert excinfo.value.code == 0
