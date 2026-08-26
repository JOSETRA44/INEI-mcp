"""Exception -> exit code, one test per code (Arsenal spec sections 2 and 6.3).

Everything is driven through the real exception types in ``exceptions.py`` and,
where a real HTTP status produces them, through the real CLI over a mock
transport. The 404 case is not hypothetical: ``estadistapi.inei.gob.pe`` is
answering 404 for every path right now, so exit 3 is what the tool actually
returns today, and it must still be a well-formed envelope.
"""

from __future__ import annotations

import json

import httpx
import pytest

from inei_mcp import exceptions as E
from inei_mcp.exceptions import (
    EXIT_CODES,
    INEIAPIError,
    INEIAuthError,
    INEIError,
    INEINetworkError,
    INEINotFoundError,
    INEIRateLimitError,
    INEITimeoutError,
    INEIUsageError,
    error_code_for,
    exit_code_for,
    hint_for,
)

from .conftest import always, raises, status

DEPARTMENTS = [
    {
        "idGeografia": 2020000,
        "ubigeo": "020000",
        "ccdd": "02",
        "ccpp": "00",
        "ccdi": "00",
        "departamento": "ÁNCASH",
        "provincia": "",
        "distrito": "",
        "nombre": "ÁNCASH",
    }
]


# ---------------------------------------------------------------------------
# the mapping itself
# ---------------------------------------------------------------------------

class TestExceptionToExitCode:
    @pytest.mark.parametrize(
        "exc, expected",
        [
            (INEIAPIError("upstream said no"), 1),
            (INEIError("something internal"), 1),
            (INEIUsageError("unknown format 'yaml'"), 2),
            (INEINotFoundError("no such geography"), 3),
            (INEIAuthError("proxy refused"), 4),
            (INEIRateLimitError("slow down"), 5),
            (INEINetworkError("dns failure"), 6),
            (INEITimeoutError("took too long"), 6),
        ],
    )
    def test_each_exception_type_maps_to_its_documented_exit_code(self, exc, expected):
        assert exit_code_for(exc) == expected

    @pytest.mark.parametrize(
        "exc, expected",
        [
            (INEIAPIError("x"), "api"),
            (INEIError("x"), "internal"),
            (INEIUsageError("x"), "usage"),
            (INEINotFoundError("x"), "not_found"),
            (INEIAuthError("x"), "auth"),
            (INEIRateLimitError("x"), "rate_limit"),
            (INEINetworkError("x"), "network"),
            (INEITimeoutError("x"), "network"),
        ],
    )
    def test_each_exception_type_maps_to_its_envelope_code(self, exc, expected):
        assert error_code_for(exc) == expected

    def test_error_code_and_exit_code_agree_with_the_published_table(self):
        for exc in (
            INEIAPIError("x"), INEIUsageError("x"), INEINotFoundError("x"),
            INEIAuthError("x"), INEIRateLimitError("x"), INEINetworkError("x"),
        ):
            assert EXIT_CODES[error_code_for(exc)] == exit_code_for(exc)

    def test_an_unknown_exception_falls_back_to_exit_1(self):
        assert exit_code_for(ValueError("not ours")) == 1
        assert error_code_for(ValueError("not ours")) == "internal"

    @pytest.mark.parametrize(
        "exc",
        [
            INEIError("x"), INEIAPIError("x"), INEIUsageError("x"),
            INEINotFoundError("x"), INEIAuthError("x"), INEIRateLimitError("x"),
            INEINetworkError("x"), INEITimeoutError("x"),
        ],
    )
    def test_every_exception_type_carries_an_actionable_hint(self, exc):
        assert len(hint_for(exc)) > 20

    def test_a_caller_supplied_hint_overrides_the_default(self):
        exc = INEIUsageError("bad id", hint="Use `inei ubigeo departments`.")
        assert hint_for(exc) == "Use `inei ubigeo departments`."

    def test_timeout_is_still_a_network_failure_and_still_an_api_error(self):
        # Backwards compatibility: code that used to catch INEIAPIError for
        # timeouts must keep working.
        assert isinstance(INEITimeoutError("x"), INEINetworkError)
        assert isinstance(INEITimeoutError("x"), INEIAPIError)

    def test_every_code_in_the_spec_table_is_reachable_from_a_real_exception(self):
        reachable = {
            error_code_for(cls("x"))
            for cls in (
                INEIError, INEIAPIError, INEIUsageError, INEINotFoundError,
                INEIAuthError, INEIRateLimitError, INEINetworkError,
            )
        }
        assert reachable == set(EXIT_CODES) - {"ok"}

    def test_the_spec_table_covers_exit_codes_zero_through_six(self):
        assert set(EXIT_CODES.values()) == {0, 1, 2, 3, 4, 5, 6}

    def test_exception_module_exposes_the_hierarchy_root(self):
        assert issubclass(E.INEIAPIError, E.INEIError)


# ---------------------------------------------------------------------------
# through the CLI, one test per exit code
# ---------------------------------------------------------------------------

class TestExitCodesThroughTheCli:
    def test_exit_0_on_success(self, fake_api, run_cli):
        fake_api(always(DEPARTMENTS))
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 0
        assert json.loads(result.stdout)["ok"] is True

    def test_exit_0_on_an_empty_result_set(self, fake_api, run_cli):
        # Spec section 2: empty is not an error.
        fake_api(always([]))
        result = run_cli("ubigeo", "departments", "-f", "json")
        payload = json.loads(result.stdout)
        assert result.exit_code == 0
        assert payload["count"] == 0
        assert payload["rows"] == []

    def test_exit_1_when_the_api_returns_500(self, fake_api, run_cli):
        fake_api(status(500))
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 1
        assert json.loads(result.stdout)["error"]["code"] == "api"

    def test_exit_1_on_an_unexpected_status(self, fake_api, run_cli):
        fake_api(status(418))
        assert run_cli("ubigeo", "departments").exit_code == 1

    def test_exit_1_when_a_200_is_not_json(self, fake_api, run_cli):
        # An INEI maintenance page returns 200 text/html; that is an api error,
        # not a crash.
        def html(request):
            return httpx.Response(200, text="<html>mantenimiento</html>")

        fake_api(html)
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 1
        assert json.loads(result.stdout)["error"]["code"] == "api"

    def test_exit_2_on_a_usage_error(self, run_cli):
        # Raised as INEIUsageError by `describe` for an unknown command name.
        result = run_cli("describe", "no-such-command")
        assert result.exit_code == 2
        assert "error [usage]" in result.stderr

    def test_exit_2_on_an_unknown_format(self, run_cli):
        assert run_cli("ubigeo", "departments", "-f", "yaml").exit_code == 2

    def test_exit_2_on_a_missing_required_option(self, run_cli):
        assert run_cli("ubigeo", "provinces").exit_code == 2

    def test_exit_3_when_the_upstream_404s(self, fake_api, run_cli):
        # The real, currently-reachable failure: the whole API 404s today.
        fake_api(status(404))
        result = run_cli("census", "profile", "--id-geografia", "2150000", "-f", "json")
        assert result.exit_code == 3

    def test_the_404_error_envelope_is_well_formed(self, fake_api, run_cli):
        fake_api(status(404))
        result = run_cli("census", "profile", "--id-geografia", "2150000", "-f", "json")
        payload = json.loads(result.stdout)
        assert payload["ok"] is False
        assert payload["command"] == "census profile"
        assert payload["source"] == "inei"
        assert payload["fetched_at"].endswith("Z")
        assert payload["error"]["code"] == "not_found"
        assert payload["error"]["hint"]
        assert "2150000" in payload["error"]["message"]

    def test_exit_4_on_401(self, fake_api, run_cli):
        fake_api(status(401))
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 4
        assert json.loads(result.stdout)["error"]["code"] == "auth"

    def test_exit_4_on_403(self, fake_api, run_cli):
        fake_api(status(403))
        assert run_cli("ubigeo", "departments").exit_code == 4

    def test_exit_5_when_rate_limited(self, fake_api, run_cli):
        fake_api(status(429))
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 5
        assert json.loads(result.stdout)["error"]["code"] == "rate_limit"

    def test_exit_6_when_the_connection_fails(self, fake_api, run_cli):
        fake_api(raises(httpx.ConnectError("no route to host")))
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 6
        assert json.loads(result.stdout)["error"]["code"] == "network"

    def test_exit_6_on_a_timeout(self, fake_api, run_cli):
        fake_api(raises(httpx.ReadTimeout("timed out")))
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 6
        assert "INEI_TIMEOUT" in json.loads(result.stdout)["error"]["hint"]


class TestFailureOutputStreams:
    """stdout stays machine-parseable, stderr carries the human message."""

    def test_json_mode_prints_the_error_envelope_on_stdout(self, fake_api, run_cli):
        fake_api(status(404))
        result = run_cli("census", "sources", "-f", "json")
        assert json.loads(result.stdout)["ok"] is False

    def test_json_mode_also_prints_a_one_line_message_on_stderr(self, fake_api, run_cli):
        fake_api(status(404))
        result = run_cli("census", "sources", "-f", "json")
        assert result.stderr.startswith("error [not_found]:")

    def test_table_mode_keeps_json_off_stdout(self, fake_api, run_cli):
        # Human mode must not dump an envelope into a terminal.
        fake_api(status(404))
        result = run_cli("census", "sources")
        assert result.stdout.strip() == ""
        assert "error [not_found]" in result.stderr

    def test_the_hint_is_printed_for_a_human(self, fake_api, run_cli):
        fake_api(status(404))
        result = run_cli("census", "sources")
        assert "hint:" in result.stderr

    def test_quiet_suppresses_the_hint_but_not_the_error(self, fake_api, run_cli):
        fake_api(status(404))
        result = run_cli("census", "sources", "--quiet")
        assert "hint:" not in result.stderr
        assert "error [not_found]" in result.stderr
