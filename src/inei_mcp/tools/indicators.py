from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from ..client import INEIClient
from ..core import indicators as core
from ..exceptions import INEIAPIError, INEINotFoundError, INEITimeoutError


def register_indicator_tools(mcp: FastMCP, client: INEIClient) -> None:

    @mcp.tool(
        name="inei_search_indicators",
        description=(
            "Search INEI thematic statistical indicators by keyword.\n\n"
            "The INEI Estadist database contains indicators from the National Census 2017 and "
            "other official surveys. Search by keyword to find indicators on population, "
            "education, housing, health, employment, poverty, and more.\n\n"
            "Returns indicator ID (id_indicador), name, and hierarchical path (ruta).\n"
            "Use id_indicador with `inei_get_indicator_data` to retrieve actual values.\n\n"
            "**Example searches:** 'poblacion', 'educacion', 'vivienda', 'salud', 'empleo', "
            "'pobreza', 'analfabetismo', 'electricidad', 'agua', 'desague'"
        ),
    )
    async def inei_search_indicators(
        query: Annotated[
            str,
            Field(description="Keyword to search. E.g. 'poblacion urbana', 'educacion', 'agua potable'"),
        ],
        limit: Annotated[
            int,
            Field(default=20, ge=1, le=100, description="Max results (1-100). Default: 20."),
        ] = 20,
        offset: Annotated[
            int,
            Field(default=0, ge=0, description="Skip first N results for pagination. Default: 0."),
        ] = 0,
    ) -> dict:
        try:
            return await core.search_indicators(client, query, limit=limit, offset=offset)
        except INEITimeoutError as exc:
            raise ToolError(str(exc)) from exc
        except (INEINotFoundError, INEIAPIError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(
        name="inei_get_indicator_data",
        description=(
            "Get census data for a geography, referencing a specific indicator ID.\n\n"
            "**Requires both** id_indicador (from inei_search_indicators) and id_geografia "
            "(from inei_get_departments). Returns the full census profile for that geography "
            "including population totals, housing, education, and economic indicators.\n\n"
            "Note: due to API changes, returns all available census data for the geography "
            "rather than a single filtered indicator. Scan seccion1/seccion2 for your indicator.\n\n"
            "**Common indicator IDs (Census 2017):**\n"
            "- 516654: Población Total\n"
            "- 262215: Población Censada\n"
            "- 262218: Población Censada Urbana\n"
            "- 262221: Población Censada Rural"
        ),
    )
    async def inei_get_indicator_data(
        id_indicador: Annotated[
            int,
            Field(description="Indicator ID from inei_search_indicators. E.g. 516654 for Población Total."),
        ],
        id_geografia: Annotated[
            int | None,
            Field(
                default=None,
                description=(
                    "Optional geography ID (from inei_get_departments) to filter and compare. "
                    "E.g. 2150000 for Lima."
                ),
            ),
        ] = None,
    ) -> dict:
        if id_geografia is None:
            raise ToolError(
                "id_geografia is required. "
                "Use inei_get_departments to find id_geografia values, "
                "then call inei_get_geography_profile or pass id_geografia here."
            )
        try:
            return await core.get_indicator_data(client, id_indicador, id_geografia)
        except INEITimeoutError as exc:
            raise ToolError(str(exc)) from exc
        except (INEINotFoundError, INEIAPIError) as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(
        name="inei_browse_topics",
        description=(
            "Browse the INEI thematic indicator tree — all categories and sub-categories.\n\n"
            "Returns the hierarchical topic tree with ~1977 entries from the Census 2017 database.\n"
            "Nodes with tipo=1 are categories; tipo=2 are leaf indicators with an id_indicador.\n\n"
            "Use id_indicador (only on tipo=2 nodes) with inei_get_indicator_data (requires id_geografia).\n\n"
            "Top-level categories include DEMOGRAFICO, SOCIAL, ECONOMICO, VIVIENDA, HOGARES, "
            "EDUCACION, SALUD, EMPLEO."
        ),
    )
    async def inei_browse_topics(
        root_id: Annotated[
            int | None,
            Field(
                default=None,
                description=(
                    "Filter to children of a specific topic node by id_tema. "
                    "Omit to get all topics (1977 items — large response)."
                ),
            ),
        ] = None,
        only_indicators: Annotated[
            bool,
            Field(
                default=False,
                description="If true, return only leaf indicators (tipo=2) that have an id_indicador.",
            ),
        ] = False,
    ) -> dict:
        try:
            return await core.browse_topics(client, root_id=root_id, only_indicators=only_indicators)
        except INEITimeoutError as exc:
            raise ToolError(str(exc)) from exc
        except (INEINotFoundError, INEIAPIError) as exc:
            raise ToolError(str(exc)) from exc
