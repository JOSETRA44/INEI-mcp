"""Row projections: the nested payload a core function returns -> flat rows.

``data`` is what the MCP tool returns, unchanged. ``rows`` is the tabular view
of it that feeds table/csv/jsonl/md and the envelope's ``count``. Keeping the
projection here means the core layer stays shared with the MCP server.
"""

from __future__ import annotations

from typing import Any

SectionRow = dict[str, Any]


def _profile_rows(data: dict) -> list[SectionRow]:
    """Flatten a census profile (`seccion1..seccion4`) into label/value rows."""
    rows: list[SectionRow] = []
    for key in sorted(k for k in data if k.startswith("seccion")):
        for item in data.get(key) or []:
            rows.append(
                {
                    "seccion": key,
                    "label": item.get("label"),
                    "valor": item.get("valor"),
                    "porcentaje": item.get("porcentaje"),
                }
            )
    return rows


# -- ubigeo ----------------------------------------------------------------

def departments_rows(data: dict) -> list[SectionRow]:
    return list(data.get("departments") or [])


def provinces_rows(data: dict) -> list[SectionRow]:
    department = data.get("department")
    return [department] if department else []


def districts_rows(data: dict) -> list[SectionRow]:
    return list(data.get("departments") or [])


# -- indicators ------------------------------------------------------------

def indicators_rows(data: dict) -> list[SectionRow]:
    return list(data.get("indicators") or [])


def topics_rows(data: dict) -> list[SectionRow]:
    return list(data.get("topics") or [])


def indicator_data_rows(data: dict) -> list[SectionRow]:
    rows = _profile_rows(data)
    for row in rows:
        row["id_indicador"] = data.get("id_indicador")
        row["id_geografia"] = data.get("id_geografia")
    return rows


# -- census ----------------------------------------------------------------

def profile_rows(data: dict) -> list[SectionRow]:
    rows = _profile_rows(data)
    for row in rows:
        row["id_geografia"] = data.get("id_geografia")
    return rows


def dashboard_rows(data: dict) -> list[SectionRow]:
    rows: list[SectionRow] = [
        {
            "seccion": "resumen_nacional",
            "label": item.get("indicador"),
            "valor": item.get("valor"),
            "porcentaje": None,
        }
        for item in data.get("resumen_nacional") or []
    ]
    for key in ("grafico1", "grafico2", "grafico3", "grafico4"):
        for item in data.get(key) or []:
            rows.append(
                {
                    "seccion": key,
                    "label": item.get("label"),
                    "valor": item.get("valor"),
                    "porcentaje": item.get("porcentaje"),
                }
            )
    return rows


def sources_rows(data: dict) -> list[SectionRow]:
    return list(data.get("sources") or [])


# -- meta builders ---------------------------------------------------------

def search_meta(limit: int, offset: int) -> Any:
    """Pagination meta for `indicators search`, closed over the flags used."""

    def _meta(data: dict) -> dict:
        total = data.get("total")
        return {
            "limit": limit,
            "offset": offset,
            "total": total,
            "has_more": bool(total is not None and offset + limit < total),
        }

    return _meta


def count_meta(data: dict) -> dict:
    return {"total": data.get("count")}
