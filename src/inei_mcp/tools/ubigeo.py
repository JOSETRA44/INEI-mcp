from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from ..client import INEIClient
from ..core import ubigeo as core
from ._errors import domain_errors


def register_ubigeo_tools(mcp: FastMCP, client: INEIClient) -> None:

    @mcp.tool(
        name="inei_get_departments",
        description=(
            "List all 25 departments (regions) of Peru with their geography IDs and ubigeo codes.\n\n"
            "Returns id_geografia (used in other tools), ubigeo (6-digit code), ccdd (2-digit dept code),\n"
            "and department name.\n\n"
            "**Use this first** to get the id_geografia or ccdd needed by other tools."
        ),
    )
    async def inei_get_departments() -> dict:
        with domain_errors():
            return await core.get_departments(client)

    @mcp.tool(
        name="inei_get_provinces",
        description=(
            "Look up a Peruvian department by its 2-digit code (ccdd).\n\n"
            "Provide `ccdd` — e.g. '15' for Lima, '01' for Amazonas. "
            "Get ccdd from `inei_get_departments`.\n\n"
            "Note: the INEI Estadist API only exposes department-level geography, "
            "so this returns the department record (id_geografia, ubigeo, nombre, ccdd), "
            "not a province list."
        ),
    )
    async def inei_get_provinces(
        ccdd: Annotated[
            str,
            Field(
                description="2-digit department code. E.g. '15' for Lima, '08' for Cusco, '04' for Arequipa.",
                min_length=1,
                max_length=2,
            ),
        ],
    ) -> dict:
        with domain_errors():
            return await core.get_provinces(client, ccdd)

    @mcp.tool(
        name="inei_get_districts",
        description=(
            "Returns all 25 Peruvian departments (province/district data not available via current API).\n\n"
            "Note: The INEI Estadist API currently only exposes department-level geography. "
            "Use id_geografia from the results with inei_get_geography_profile for census data."
        ),
    )
    async def inei_get_districts(
        ccdd: Annotated[
            str | None,
            Field(default=None, description="Department code (optional filter)"),
        ] = None,
        ccpp: Annotated[
            str | None,
            Field(default=None, description="Province code (not used, API not available)"),
        ] = None,
        search: Annotated[
            str | None,
            Field(default=None, description="Search term (client-side filter on department names)"),
        ] = None,
    ) -> dict:
        with domain_errors():
            return await core.get_districts(client, ccdd=ccdd, ccpp=ccpp, search=search)
