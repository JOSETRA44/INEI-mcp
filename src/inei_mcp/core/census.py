from typing import Literal

from ..client import INEIClient
from ..exceptions import INEIEndpointUnavailableError, INEINotFoundError
from ..formatters import format_census_dashboard, format_geography_profile

FUENTE_CENSO = "Censos Nacionales 2017. XII de Población y VII de Vivienda. INEI."


async def get_geography_profile(client: INEIClient, id_geografia: int) -> dict:
    try:
        raw = await client.get(f"/cpv/indicator/datos_popup/{id_geografia}/")
    except INEIEndpointUnavailableError:
        # The whole endpoint is down; blaming the ID would be wrong.
        raise
    except INEINotFoundError as exc:
        raise INEINotFoundError(
            f"Geography id_geografia={id_geografia} not found. "
            "Use get_departments to get valid IDs."
        ) from exc
    result = format_geography_profile(raw)
    return {**result, "fuente": FUENTE_CENSO}


async def get_census_dashboard(client: INEIClient, tipo: Literal["demografico", "social"] = "demografico") -> dict:
    raw = await client.get(f"/cpv/dashboard/{tipo}/")
    result = format_census_dashboard(raw)
    return {"tipo": tipo, "fuente": FUENTE_CENSO, **result}


async def get_data_sources(client: INEIClient) -> dict:
    raw = await client.get("/cpv/fuente/")
    sources = [
        {
            "id_fuente": s.get("idFuente"),
            "nombre": s.get("fuente"),
            "descripcion": s.get("descripFuente"),
        }
        for s in raw
    ]
    return {"count": len(sources), "sources": sources}
