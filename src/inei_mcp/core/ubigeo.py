from ..client import INEIClient
from ..exceptions import INEINotFoundError
from ..formatters import format_geography_list


async def get_departments(client: INEIClient) -> dict:
    raw = await client.get("/ubigeo/")
    departments = format_geography_list(raw)
    return {
        "count": len(departments),
        "departments": departments,
        "tip": (
            "Use ccdd (2-digit code) with get_provinces. "
            "Use id_geografia with get_geography_profile."
        ),
    }


async def get_provinces(client: INEIClient, ccdd: str) -> dict:
    raw = await client.get("/ubigeo/")
    all_depts = format_geography_list(raw)
    code = ccdd.zfill(2)
    match = [d for d in all_depts if d.get("ccdd") == code]
    if not match:
        raise INEINotFoundError(f"Department ccdd='{code}' not found. Use get_departments for valid codes.")
    return {
        "ccdd": code,
        "department": match[0],
        "note": (
            "The current INEI Estadist API only exposes department-level geography. "
            "Use id_geografia with get_geography_profile for census data."
        ),
    }


async def get_districts(
    client: INEIClient,
    ccdd: str | None = None,
    ccpp: str | None = None,
    search: str | None = None,
) -> dict:
    raw = await client.get("/ubigeo/")
    all_depts = format_geography_list(raw)
    filtered = all_depts
    if ccdd:
        filtered = [d for d in all_depts if d.get("ccdd") == ccdd.zfill(2)]
    if search:
        kw = search.lower()
        filtered = [d for d in filtered if kw in (d.get("nombre") or "").lower()]
    return {
        "available_data": "departments_only",
        "count": len(filtered),
        "departments": filtered,
        "note": (
            "Province and district endpoints are not available in the current INEI API. "
            "Use get_geography_profile with a department id_geografia for census profile data."
        ),
    }
