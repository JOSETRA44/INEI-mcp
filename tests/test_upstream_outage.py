"""What the tool says when the INEI API itself is gone, not just an ID.

Measured on 2026-12-11: every path under ``https://estadistapi.inei.gob.pe``
answers ``404`` with nginx's HTML page, and ``https://estadist.inei.gob.pe``
shows "Sistema de Información Distrital en mantenimiento". The API's own
"unknown ID" answer is a JSON 404 (``{"detail": "Not found."}``).

Before this fix both cases produced the same "check the identifier with
`inei ubigeo departments`" hint, which sends users in a circle when that very
command is failing too. The exit code (3, ``not_found``) is part of the CLI
contract and stays the same; the message and hint must tell the truth.
"""

from __future__ import annotations

import json

import anyio
import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from inei_mcp.cache import NullCache
from inei_mcp.client import INEIClient
from inei_mcp.config import get_settings
from inei_mcp.core import census
from inei_mcp.exceptions import (
    INEIEndpointUnavailableError,
    INEINotFoundError,
    error_code_for,
    exit_code_for,
)
from inei_mcp.tools.ubigeo import register_ubigeo_tools

from .conftest import status

NGINX_404 = (
    "<html>\r\n<head><title>404 Not Found</title></head>\r\n<body>\r\n"
    "<center><h1>404 Not Found</h1></center>\r\n<hr><center>nginx</center>\r\n"
    "</body>\r\n</html>\r\n"
)


def nginx_404(request: httpx.Request) -> httpx.Response:
    """The live upstream's current answer to every path."""
    return httpx.Response(
        404, text=NGINX_404, headers={"content-type": "text/html; charset=utf-8"}
    )


class TestClientTellsTheTwo404sApart:
    def test_an_html_404_is_an_unavailable_endpoint(self, api_client):
        async def scenario():
            async with api_client(nginx_404) as client:
                await client.get("/ubigeo/")

        with pytest.raises(INEIEndpointUnavailableError) as info:
            anyio.run(scenario)
        assert "not available" in str(info.value)
        assert "estadist.inei.gob.pe" in info.value.hint

    def test_a_json_404_is_still_a_plain_not_found(self, api_client):
        async def scenario():
            async with api_client(status(404, {"detail": "Not found."})) as client:
                await client.get("/cpv/indicator/datos_popup/999/")

        with pytest.raises(INEINotFoundError) as info:
            anyio.run(scenario)
        assert not isinstance(info.value, INEIEndpointUnavailableError)

    def test_the_cli_contract_is_unchanged(self):
        # Same error code and exit status as any not-found: only the words differ.
        exc = INEIEndpointUnavailableError("x", status_code=404)
        assert isinstance(exc, INEINotFoundError)
        assert error_code_for(exc) == "not_found"
        assert exit_code_for(exc) == 3


class TestNobodyBlamesTheIdentifier:
    def test_the_census_profile_does_not_claim_the_geography_is_unknown(self, api_client):
        async def scenario():
            async with api_client(nginx_404) as client:
                await census.get_geography_profile(client, 2150000)

        with pytest.raises(INEIEndpointUnavailableError) as info:
            anyio.run(scenario)
        assert "id_geografia=2150000 not found" not in str(info.value)

    def test_the_cli_hint_points_at_the_service_not_at_another_lookup(self, fake_api, run_cli):
        fake_api(nginx_404)
        result = run_cli("ubigeo", "departments", "-f", "json")
        assert result.exit_code == 3
        payload = json.loads(result.stdout)
        assert payload["error"]["code"] == "not_found"
        assert "estadist.inei.gob.pe" in payload["error"]["hint"]
        assert "inei ubigeo departments" not in payload["error"]["hint"]

    def test_the_mcp_tool_error_carries_the_hint(self, fake_api):
        fake_api(nginx_404)

        async def scenario():
            mcp = FastMCP("test")
            client = INEIClient(get_settings(), cache=NullCache())
            register_ubigeo_tools(mcp, client)
            async with client:
                await mcp.call_tool("inei_get_departments", {})

        with pytest.raises(ToolError) as info:
            anyio.run(scenario)
        assert "Hint:" in str(info.value)
        assert "estadist.inei.gob.pe" in str(info.value)
