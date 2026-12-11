"""The domain subcommands: ubigeo, indicators, census.

Every callback is a thin wrapper around ``inei_mcp.core`` — the exact same
async functions the MCP server registers as tools in ``tools/``. The CLI and
the MCP server never diverge because they share one implementation layer.
"""

from __future__ import annotations

import click

from ..core import census as census_core
from ..core import indicators as indicators_core
from ..core import ubigeo as ubigeo_core
from . import views
from .context import DEFAULT_MAX_ROWS, global_options, meta, run_command, run_stream

PROFILE_FIELDS = ["seccion", "label", "valor", "porcentaje", "id_geografia"]


# --------------------------------------------------------------------------
# ubigeo — geography lookups
# --------------------------------------------------------------------------

@click.group()
@global_options
def ubigeo() -> None:
    """Geography lookups: departments, provinces, districts."""


@ubigeo.command("departments")
@global_options
@meta(
    row_fields=["id_geografia", "ubigeo", "nombre", "departamento", "ccdd"],
    examples=[
        "inei ubigeo departments",
        "inei ubigeo departments -f csv -o departments.csv",
    ],
)
def ubigeo_departments() -> None:
    """List all 25 departments of Peru with ubigeo codes and geography IDs."""
    run_command(
        "ubigeo departments",
        lambda client: ubigeo_core.get_departments(client),
        views.departments_rows,
        views.count_meta,
        title="Departments of Peru",
    )


@ubigeo.command("provinces")
@click.option("--ccdd", required=True, help="2-digit department code, e.g. '15' for Lima.")
@global_options
@meta(
    row_fields=["id_geografia", "ubigeo", "nombre", "departamento", "ccdd"],
    examples=["inei ubigeo provinces --ccdd 15 -f json"],
)
def ubigeo_provinces(ccdd: str) -> None:
    """Look up a department by ccdd code (the API has no province-level data)."""
    run_command(
        "ubigeo provinces",
        lambda client: ubigeo_core.get_provinces(client, ccdd),
        views.provinces_rows,
        title=f"Department {ccdd}",
    )


@ubigeo.command("districts")
@click.option("--ccdd", default=None, help="Filter by department code.")
@click.option("--search", default=None, help="Filter by name (case-insensitive substring).")
@global_options
@meta(
    row_fields=["id_geografia", "ubigeo", "nombre", "departamento", "ccdd"],
    examples=[
        "inei ubigeo districts --search lima",
        "inei ubigeo districts --ccdd 08 -f jsonl",
    ],
)
def ubigeo_districts(ccdd: str | None, search: str | None) -> None:
    """List/search districts (currently department-level only; see API note in output)."""
    run_command(
        "ubigeo districts",
        lambda client: ubigeo_core.get_districts(client, ccdd=ccdd, search=search),
        views.districts_rows,
        views.count_meta,
        title="Geographies",
    )


# --------------------------------------------------------------------------
# indicators — thematic indicator search & data
# --------------------------------------------------------------------------

@click.group()
@global_options
def indicators() -> None:
    """Search and browse INEI's ~1977 thematic statistical indicators."""


@indicators.command("search")
@click.argument("query")
@click.option("--limit", default=20, show_default=True, type=click.IntRange(1, 100), help="Max results per page.")
@click.option("--offset", default=0, show_default=True, type=click.IntRange(min=0), help="Pagination offset.")
@click.option("--all", "fetch_all", is_flag=True, help="Page until the result set is exhausted.")
@click.option(
    "--max",
    "max_rows",
    default=DEFAULT_MAX_ROWS,
    show_default=True,
    type=click.IntRange(min=1),
    help="Hard ceiling on rows harvested with --all.",
)
@global_options
@meta(
    row_fields=["id_indicador", "nombre", "ruta", "id_tema"],
    examples=[
        "inei indicators search poblacion",
        "inei indicators search 'agua potable' --limit 10 -f json",
        "inei indicators search poblacion --all --max 500 -f jsonl",
    ],
)
def indicators_search(query: str, limit: int, offset: int, fetch_all: bool, max_rows: int) -> None:
    """Search indicators by keyword, e.g. 'poblacion', 'educacion', 'agua potable'."""
    if fetch_all:
        run_stream(
            "indicators search",
            lambda client: indicators_core.iter_indicators(
                client, query, page_size=limit, max_rows=max_rows, offset=offset
            ),
            max_rows=max_rows,
            title=f"Indicators matching {query!r}",
            data_of=lambda rows: {"query": query, "count": len(rows), "indicators": rows},
        )
        return
    run_command(
        "indicators search",
        lambda client: indicators_core.search_indicators(client, query, limit=limit, offset=offset),
        views.indicators_rows,
        views.search_meta(limit, offset),
        title=f"Indicators matching {query!r}",
    )


@indicators.command("data")
@click.option("--id-indicador", required=True, type=int, help="Indicator ID from `inei indicators search`.")
@click.option("--id-geografia", required=True, type=int, help="Geography ID from `inei ubigeo departments`.")
@global_options
@meta(
    row_fields=["seccion", "label", "valor", "porcentaje", "id_indicador", "id_geografia"],
    examples=["inei indicators data --id-indicador 516654 --id-geografia 2150000 -f json"],
)
def indicators_data(id_indicador: int, id_geografia: int) -> None:
    """Get census data for a geography, scoped to an indicator ID."""
    run_command(
        "indicators data",
        lambda client: indicators_core.get_indicator_data(client, id_indicador, id_geografia),
        views.indicator_data_rows,
        title=f"Indicator {id_indicador} @ geography {id_geografia}",
    )


@indicators.command("topics")
@click.option("--root-id", default=None, type=int, help="Filter to children of this topic node (id_tema).")
@click.option("--only-indicators", is_flag=True, help="Return only leaf indicators (tipo=2).")
@global_options
@meta(
    row_fields=["id_tema", "descripcion", "tipo", "id_indicador", "id_tema_padre", "ruta"],
    examples=[
        "inei indicators topics --only-indicators -f csv -o topics.csv",
        "inei indicators topics --root-id 1 -f md",
    ],
)
def indicators_topics(root_id: int | None, only_indicators: bool) -> None:
    """Browse the full thematic indicator tree."""
    run_command(
        "indicators topics",
        lambda client: indicators_core.browse_topics(
            client, root_id=root_id, only_indicators=only_indicators
        ),
        views.topics_rows,
        views.count_meta,
        title="Thematic tree",
    )


# --------------------------------------------------------------------------
# census — CPV 2017 profiles, dashboards, sources
# --------------------------------------------------------------------------

@click.group()
@global_options
def census() -> None:
    """Census 2017 (CPV) profiles, national dashboards, and data sources."""


@census.command("profile")
@click.option("--id-geografia", required=True, type=int, help="Geography ID, e.g. 2150000 for Lima.")
@global_options
@meta(
    row_fields=PROFILE_FIELDS,
    examples=[
        "inei census profile --id-geografia 2150000",
        "inei census profile --id-geografia 2080000 -f csv -o cusco.csv",
    ],
)
def census_profile(id_geografia: int) -> None:
    """Census 2017 population profile for a specific geography."""
    run_command(
        "census profile",
        lambda client: census_core.get_geography_profile(client, id_geografia),
        views.profile_rows,
        title=f"Census 2017 profile — geography {id_geografia}",
    )


@census.command("dashboard")
@click.option(
    "--tipo",
    type=click.Choice(["demografico", "social"]),
    default="demografico",
    show_default=True,
    help="Dashboard type.",
)
@global_options
@meta(
    row_fields=["seccion", "label", "valor", "porcentaje"],
    examples=["inei census dashboard --tipo social -f md"],
)
def census_dashboard(tipo: str) -> None:
    """National Census 2017 summary dashboard."""
    run_command(
        "census dashboard",
        lambda client: census_core.get_census_dashboard(client, tipo),  # type: ignore[arg-type]
        views.dashboard_rows,
        title=f"Census 2017 dashboard ({tipo})",
    )


@census.command("sources")
@global_options
@meta(
    row_fields=["id_fuente", "nombre", "descripcion"],
    examples=["inei census sources -f json | jq '.rows[].nombre'"],
)
def census_sources() -> None:
    """List official INEI data sources (Census, MINSA, RENIEC, MEF, SEAS)."""
    run_command(
        "census sources",
        lambda client: census_core.get_data_sources(client),
        views.sources_rows,
        views.count_meta,
        title="INEI data sources",
    )


def register(group: click.Group) -> None:
    """Attach every domain group to the root CLI."""
    group.add_command(ubigeo)
    group.add_command(indicators)
    group.add_command(census)
