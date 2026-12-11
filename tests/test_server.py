"""The MCP server as a client sees it, and the README's promises about it.

The README used to announce "Available Tools (7)" above a table of nine. These
tests read the README tables and the live registry of a real ``create_app()``
and require them to match, so the documentation cannot drift again.
"""

from __future__ import annotations

import re
from pathlib import Path

import anyio
import pytest

from inei_mcp.server import create_app

README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def registry() -> dict:
    app = create_app()

    async def collect() -> dict:
        return {
            "tools": await app.list_tools(),
            "prompts": await app.list_prompts(),
            "resources": await app.list_resources(),
        }

    return anyio.run(collect)


def readme_first_column(prefix: str) -> set[str]:
    """Backticked names in the first column of README table rows."""
    return set(re.findall(rf"^\| `({re.escape(prefix)}[^`]+)` \|", README, re.M))


def test_every_registered_tool_is_documented_and_vice_versa(registry: dict) -> None:
    assert readme_first_column("inei_") == {t.name for t in registry["tools"]}


def test_every_registered_prompt_is_documented_and_vice_versa(registry: dict) -> None:
    documented = {
        name
        for name in re.findall(r"^\| `([a-z_]+)` \|", README, re.M)
        if not name.startswith("inei_")
    }
    assert documented == {p.name for p in registry["prompts"]}


def test_every_registered_resource_is_documented_and_vice_versa(registry: dict) -> None:
    assert readme_first_column("inei://") == {str(r.uri) for r in registry["resources"]}


def test_indicator_data_declares_id_geografia_as_required(registry: dict) -> None:
    # It used to be advertised as optional and then rejected at call time, so
    # an agent following the schema always failed on its first try.
    tool = next(t for t in registry["tools"] if t.name == "inei_get_indicator_data")
    assert set(tool.inputSchema["required"]) == {"id_indicador", "id_geografia"}


def test_every_tool_has_a_description(registry: dict) -> None:
    for tool in registry["tools"]:
        assert tool.description and tool.description.strip(), tool.name
