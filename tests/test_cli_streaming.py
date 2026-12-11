"""`--all -f csv` streams page by page; every page must use the first header.

The old writer rebuilt a header from each later page's own keys and threw that
header line away, so a page whose dicts were ordered differently (or lacked a
key) wrote its cells under the wrong columns, silently.
"""

from __future__ import annotations

import csv
import io

from inei_mcp.cli import commands

from .conftest import forbidden

PAGE_1 = [
    {"id_indicador": 1, "nombre": "Poblacion total", "ruta": "Demografia", "id_tema": 10},
    {"id_indicador": 2, "nombre": "Poblacion urbana", "ruta": "Demografia", "id_tema": 10},
]
# Same fields, different order, one missing: the shapes that used to misalign.
PAGE_2 = [
    {"ruta": "Vivienda", "id_tema": 20, "nombre": "Agua potable", "id_indicador": 3},
    {"nombre": "Desague", "id_indicador": 4, "id_tema": 20},
]


def fake_pages(client, query, page_size, max_rows, offset):  # noqa: ARG001 - signature match
    async def gen():
        yield PAGE_1
        yield PAGE_2

    return gen()


def test_csv_stream_keeps_every_cell_under_its_own_column(monkeypatch, fake_api, run_cli):
    fake_api(forbidden)  # the pages are faked: no request may reach the API
    monkeypatch.setattr(commands.indicators_core, "iter_indicators", fake_pages)
    result = run_cli("indicators", "search", "x", "--all", "-q", "-f", "csv")
    assert result.exit_code == 0, result.output

    lines = result.stdout.splitlines()
    assert lines[0] == "id_indicador,nombre,ruta,id_tema"
    assert sum(line.startswith("id_indicador") for line in lines) == 1  # one header

    rows = list(csv.DictReader(io.StringIO(result.stdout)))
    assert rows == [
        {"id_indicador": "1", "nombre": "Poblacion total", "ruta": "Demografia", "id_tema": "10"},
        {"id_indicador": "2", "nombre": "Poblacion urbana", "ruta": "Demografia", "id_tema": "10"},
        {"id_indicador": "3", "nombre": "Agua potable", "ruta": "Vivienda", "id_tema": "20"},
        {"id_indicador": "4", "nombre": "Desague", "ruta": "", "id_tema": "20"},
    ]
