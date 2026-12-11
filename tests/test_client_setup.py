"""Failures while *building* the HTTP client must be typed errors, not tracebacks.

httpx parses the proxy variables when the client is created and raises
``httpx.InvalidURL`` for entries it cannot read. Measured with httpx 0.28: a
bracketed IPv6 host in ``NO_PROXY`` (``[::1]``, a form curl accepts) is enough,
even with no proxy configured, because httpx wraps IPv6 hosts in brackets
itself. Found on 2026-12-11 on a VM whose ``NO_PROXY`` contains ``[::1]``:
``inei ubigeo departments`` died with a raw ``httpx.InvalidURL`` traceback and
exit status 1, outside the CLI's error contract.

These tests build a real ``httpx.AsyncClient`` (no mock transport, because a
mock transport makes httpx skip the proxy variables). No request is ever sent:
construction is what fails. ``INEI_BASE_URL`` points at a closed local port
anyway, so a future httpx that accepts the entry cannot reach the network.
"""

from __future__ import annotations

import json

import anyio
import pytest

from inei_mcp.cache import NullCache
from inei_mcp.client import INEIClient
from inei_mcp.config import get_settings
from inei_mcp.exceptions import INEINetworkError

PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


@pytest.fixture
def bare_ipv6_no_proxy(monkeypatch):
    for name in PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv("NO_PROXY", "localhost,[::1]")
    monkeypatch.setenv("INEI_BASE_URL", "http://127.0.0.1:9/api/v1")


def test_client_setup_failure_is_a_typed_network_error(bare_ipv6_no_proxy):
    async def scenario():
        async with INEIClient(get_settings(), cache=NullCache()):
            pass

    with pytest.raises(INEINetworkError) as info:
        anyio.run(scenario)
    assert "NO_PROXY" in info.value.hint
    assert "not [::1]" in info.value.hint


def test_the_cli_reports_it_inside_the_error_contract(bare_ipv6_no_proxy, run_cli):
    result = run_cli("ubigeo", "departments", "-f", "json")
    assert result.exit_code == 6
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "network"
    assert "NO_PROXY" in payload["error"]["hint"]
