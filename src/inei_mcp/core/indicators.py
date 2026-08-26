import unicodedata
from typing import AsyncIterator

from ..client import INEIClient
from ..formatters import (
    format_geography_profile,
    format_indicator_search,
    format_thematic_tree,
)


def _norm(text: str) -> str:
    """Lowercase + strip accents for accent-insensitive search."""
    return unicodedata.normalize("NFD", text.lower()).encode("ascii", "ignore").decode()


async def search_indicators(
    client: INEIClient,
    query: str,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    # Use /thematics/ (1977 items, all leaf indicators) for broader search coverage
    raw = await client.get("/thematics/")
    items = raw if isinstance(raw, list) else raw.get("results", [])
    kw = _norm(query)
    matching = [
        t for t in items
        if t.get("tipo") == 2 and t.get("idIndicador")
        and (
            kw in _norm(t.get("descripTema") or "")
            or kw in _norm(t.get("descripTemaIndicador") or "")
        )
    ]
    page = matching[offset: offset + limit]
    return format_indicator_search(page, total=len(matching))


async def iter_indicators(
    client: INEIClient,
    query: str,
    page_size: int = 100,
    max_rows: int = 1000,
    offset: int = 0,
) -> AsyncIterator[list[dict]]:
    """Page through every indicator matching ``query``, yielding one page at a time.

    /thematics/ is an unpaginated collection, so paging happens on the offset
    the search already accepts; the client cache means the underlying fetch
    happens once per run. Terminates on a short page, on an empty page, or
    when ``max_rows`` rows have been yielded — never loops forever.
    """
    emitted = 0
    while emitted < max_rows:
        size = min(page_size, max_rows - emitted)
        result = await search_indicators(client, query, limit=size, offset=offset)
        page = result.get("indicators") or []
        if not page:
            return
        yield page
        emitted += len(page)
        offset += len(page)
        total = result.get("total")
        if len(page) < size or (total is not None and offset >= total):
            return


async def get_indicator_data(client: INEIClient, id_indicador: int, id_geografia: int) -> dict:
    # indicator-specific filter endpoints are currently unavailable;
    # datos_popup returns the full census profile for the geography
    raw = await client.get(f"/cpv/indicator/datos_popup/{id_geografia}/")
    profile = format_geography_profile(raw)
    return {
        "id_indicador": id_indicador,
        "id_geografia": id_geografia,
        "note": (
            "Indicator-specific filter endpoints are currently unavailable. "
            "Returning the full census profile for this geography; "
            "find your indicator in seccion1 (summary) or seccion2 (detailed)."
        ),
        **profile,
    }


async def browse_topics(
    client: INEIClient,
    root_id: int | None = None,
    only_indicators: bool = False,
) -> dict:
    raw = await client.get("/thematics/")
    items = format_thematic_tree(raw)

    if root_id is not None:
        items = [i for i in items if i.get("id_tema_padre") == root_id]

    if only_indicators:
        items = [i for i in items if i.get("tipo") == 2 and i.get("id_indicador")]

    return {
        "count": len(items),
        "topics": items,
        "tip": "Filter by root_id to get sub-topics. Use id_indicador with get_indicator_data.",
    }
