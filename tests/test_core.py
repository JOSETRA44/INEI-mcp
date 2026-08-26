"""Direct tests for the ``core/`` layer, which had none.

``core/`` is where a raw INEI payload becomes the shape every caller relies on —
the CLI, the MCP server, and anything joining these rows to another dataset. The
upstream is 404-ing every path right now, so these mocked tests are currently the
only evidence this layer works at all.

Ubigeo gets the most attention on purpose: it is Peru's geographic key, and every
other Peruvian dataset joins on it. A code silently losing its leading zero turns
Amazonas (``01``) into something that matches nothing.
"""

from __future__ import annotations

import anyio
import pytest

from inei_mcp.core import census, indicators, ubigeo
from inei_mcp.exceptions import INEINotFoundError

from .conftest import always, json_routes

# --- fixtures ---------------------------------------------------------------

#: Two departments, one with a leading-zero code. Shaped like the real payload.
DEPARTMENTS = [
    {
        "idGeografia": 1,
        "ubigeo": "010000",
        "nombre": "Amazonas",
        "departamento": "Amazonas",
        "ccdd": "01",
    },
    {
        "idGeografia": 2,
        "ubigeo": "150000",
        "nombre": "Lima",
        "departamento": "Lima",
        "ccdd": "15",
    },
    {
        "idGeografia": 3,
        "ubigeo": "020000",
        "nombre": "Áncash",
        "departamento": "Áncash",
        "ccdd": "02",
    },
]

THEMATICS = [
    {"idIndicador": 11, "tipo": 2, "descripTema": "Población total", "descripTemaIndicador": "Demografía > Población", "idTema": 1},
    {"idIndicador": 12, "tipo": 2, "descripTema": "Población urbana", "descripTemaIndicador": "Demografía > Población", "idTema": 1},
    {"idIndicador": 13, "tipo": 2, "descripTema": "Tasa de analfabetismo", "descripTemaIndicador": "Educación", "idTema": 2},
    # tipo != 2 is a branch node, not a leaf indicator: it must never be returned.
    {"idIndicador": None, "tipo": 1, "descripTema": "Población (rama)", "descripTemaIndicador": "", "idTema": 1},
]


def run(coro_fn, *args, **kwargs):
    """Run one core coroutine against a fake upstream, synchronously."""
    return anyio.run(lambda: coro_fn(*args, **kwargs))


# --- ubigeo -----------------------------------------------------------------


class TestDepartments:
    def test_lists_every_department_with_its_count(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_departments(client)

        result = anyio.run(scenario)
        assert result["count"] == 3
        assert [d["nombre"] for d in result["departments"]] == ["Amazonas", "Lima", "Áncash"]

    def test_accented_names_survive_the_formatter(self, api_client):
        # "Áncash", "Huánuco", "Cañete" are real department/province names; losing
        # the accent breaks any join against another dataset that kept it.
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_departments(client)

        names = [d["nombre"] for d in anyio.run(scenario)["departments"]]
        assert "Áncash" in names

    def test_an_empty_upstream_list_is_an_empty_result_not_a_crash(self, api_client):
        async def scenario():
            async with api_client(always([])) as client:
                return await ubigeo.get_departments(client)

        result = anyio.run(scenario)
        assert result["count"] == 0
        assert result["departments"] == []

    def test_a_record_missing_optional_fields_still_yields_a_row(self, api_client):
        async def scenario():
            async with api_client(always([{"idGeografia": 9}])) as client:
                return await ubigeo.get_departments(client)

        result = anyio.run(scenario)
        assert result["count"] == 1
        assert result["departments"][0]["id_geografia"] == 9


class TestProvinces:
    def test_a_one_digit_code_is_padded_to_two(self, api_client):
        # `inei ubigeo provinces 1` must find Amazonas ("01"). Without zfill the
        # lookup silently returns nothing for every single-digit department.
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_provinces(client, "1")

        result = anyio.run(scenario)
        assert result["ccdd"] == "01"
        assert result["department"]["nombre"] == "Amazonas"

    def test_an_already_padded_code_is_unchanged(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_provinces(client, "15")

        assert anyio.run(scenario)["department"]["nombre"] == "Lima"

    def test_an_unknown_code_raises_not_found_with_a_usable_hint(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_provinces(client, "99")

        with pytest.raises(INEINotFoundError) as excinfo:
            anyio.run(scenario)
        # The message has to say what to do next, not just that it failed.
        assert "get_departments" in str(excinfo.value)

    def test_the_result_says_the_api_is_department_level_only(self, api_client):
        # Callers will otherwise assume an empty province list means "no provinces".
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_provinces(client, "15")

        assert "department-level" in anyio.run(scenario)["note"]


class TestDistricts:
    def test_without_filters_every_department_comes_back(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_districts(client)

        assert anyio.run(scenario)["count"] == 3

    def test_filtering_by_code_pads_it_too(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_districts(client, ccdd="2")

        result = anyio.run(scenario)
        assert result["count"] == 1
        assert result["departments"][0]["nombre"] == "Áncash"

    def test_search_is_case_insensitive(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_districts(client, search="LIMA")

        assert anyio.run(scenario)["count"] == 1

    def test_a_search_matching_nothing_is_empty_not_an_error(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_districts(client, search="zzzz")

        result = anyio.run(scenario)
        assert result["count"] == 0
        assert result["departments"] == []

    def test_code_and_search_filters_compose(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_districts(client, ccdd="15", search="lima")

        assert anyio.run(scenario)["count"] == 1

    def test_a_code_and_a_search_that_disagree_yield_nothing(self, api_client):
        async def scenario():
            async with api_client(always(DEPARTMENTS)) as client:
                return await ubigeo.get_districts(client, ccdd="15", search="amazonas")

        assert anyio.run(scenario)["count"] == 0


# --- indicators -------------------------------------------------------------


class TestSearchIndicators:
    def test_matches_on_the_indicator_name(self, api_client):
        async def scenario():
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                return await indicators.search_indicators(client, "urbana")

        result = anyio.run(scenario)
        assert result["count"] == 1
        assert result["indicators"][0]["id_indicador"] == 12

    def test_search_ignores_accents_in_both_directions(self, api_client):
        # "poblacion" must find "Población" — nobody types the accent in a shell.
        async def scenario(query):
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                return await indicators.search_indicators(client, query)

        assert anyio.run(lambda: scenario("poblacion"))["count"] == 2
        assert anyio.run(lambda: scenario("Población"))["count"] == 2

    def test_branch_nodes_are_never_returned_as_indicators(self, api_client):
        # tipo != 2 has no idIndicador, so returning it would hand the caller a
        # code that cannot be used to fetch anything.
        async def scenario():
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                return await indicators.search_indicators(client, "rama")

        assert anyio.run(scenario)["count"] == 0

    def test_total_counts_all_matches_while_count_counts_the_page(self, api_client):
        async def scenario():
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                return await indicators.search_indicators(client, "poblacion", limit=1)

        result = anyio.run(scenario)
        assert result["total"] == 2
        assert result["count"] == 1

    def test_offset_moves_the_window(self, api_client):
        async def scenario(offset):
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                return await indicators.search_indicators(client, "poblacion", limit=1, offset=offset)

        first = anyio.run(lambda: scenario(0))["indicators"][0]["id_indicador"]
        second = anyio.run(lambda: scenario(1))["indicators"][0]["id_indicador"]
        assert first != second

    def test_an_offset_past_the_end_is_empty_not_an_error(self, api_client):
        async def scenario():
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                return await indicators.search_indicators(client, "poblacion", offset=99)

        assert anyio.run(scenario)["count"] == 0

    def test_a_dict_payload_is_read_from_results(self, api_client):
        # The endpoint has returned both a bare list and a {"results": [...]} envelope.
        async def scenario():
            async with api_client(json_routes({"/thematics/": {"results": THEMATICS}})) as client:
                return await indicators.search_indicators(client, "urbana")

        assert anyio.run(scenario)["count"] == 1


class TestIterIndicators:
    def test_paging_terminates_and_never_repeats_a_row(self, api_client):
        async def scenario():
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                seen = []
                async for page in indicators.iter_indicators(client, "poblacion", page_size=1):
                    seen.extend(row["id_indicador"] for row in page)
                return seen

        seen = anyio.run(scenario)
        assert seen == [11, 12]
        assert len(seen) == len(set(seen)), "a page was emitted twice"

    def test_max_rows_caps_the_harvest(self, api_client):
        async def scenario():
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                seen = []
                async for page in indicators.iter_indicators(
                    client, "poblacion", page_size=1, max_rows=1
                ):
                    seen.extend(page)
                return seen

        assert len(anyio.run(scenario)) == 1

    def test_no_matches_yields_nothing_rather_than_looping(self, api_client):
        async def scenario():
            async with api_client(json_routes({"/thematics/": THEMATICS})) as client:
                return [page async for page in indicators.iter_indicators(client, "zzzz")]

        assert anyio.run(scenario) == []


# --- census -----------------------------------------------------------------


#: `datos_popup` returns an object, not a list — matching the real shape here is
#: the whole point of the fixture.
PROFILE = {
    "idGeografia": 15,
    "titulo": "Lima",
    "cuerpo1": [{"label": "Población total", "vAbsoluto": 9674755, "vPorcentaje": None}],
}

DASHBOARD = {
    "subtitulos": [{"label": "Población censada", "value": "31 237 385"}],
    "grafico1": [{"label": "Urbana", "value": 79.3}],
}


class TestCensus:
    def test_a_geography_profile_comes_back_shaped(self, api_client):
        async def scenario():
            async with api_client(always(PROFILE)) as client:
                return await census.get_geography_profile(client, 15)

        result = anyio.run(scenario)
        assert result["id_geografia"] == 15
        assert result["titulo"] == "Lima"
        # Every census figure must carry its source; a number without one is
        # unusable in anything citable.
        assert result["fuente"]

    def test_an_unknown_geography_surfaces_as_not_found(self, api_client):
        # The live API 404s; the core layer must let that reach the caller as a
        # typed error rather than an empty success.
        async def scenario():
            async with api_client(json_routes({"/nothing/": []})) as client:
                return await census.get_geography_profile(client, 999)

        with pytest.raises(INEINotFoundError):
            anyio.run(scenario)

    @pytest.mark.parametrize("tipo", ["demografico", "social"])
    def test_both_dashboard_types_are_accepted(self, api_client, tipo):
        async def scenario():
            async with api_client(always(DASHBOARD)) as client:
                return await census.get_census_dashboard(client, tipo)

        result = anyio.run(scenario)
        assert result["tipo"] == tipo
        assert result["resumen_nacional"][0]["indicador"] == "Población censada"

    def test_the_requested_dashboard_type_is_the_one_fetched(self, api_client, fake_api):
        # A silently-ignored `tipo` would hand back demographic figures to
        # someone who asked for social ones.
        upstream = fake_api(always(DASHBOARD))

        async def scenario():
            from inei_mcp.cache import NullCache
            from inei_mcp.client import INEIClient
            from inei_mcp.config import get_settings

            async with INEIClient(get_settings(), cache=NullCache()) as client:
                return await census.get_census_dashboard(client, "social")

        anyio.run(scenario)
        assert any("/social/" in path for path in upstream.paths)

    def test_an_empty_dashboard_payload_yields_no_sections(self, api_client):
        async def scenario():
            async with api_client(always({})) as client:
                return await census.get_census_dashboard(client, "demografico")

        result = anyio.run(scenario)
        assert "resumen_nacional" not in result

    def test_data_sources_survives_an_empty_upstream(self, api_client):
        async def scenario():
            async with api_client(always([])) as client:
                return await census.get_data_sources(client)

        assert anyio.run(scenario) is not None
