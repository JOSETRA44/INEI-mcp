"""Smoke test for an *installed* inei-mcp, the way a user gets it.

The unit tests run against the locked development environment, so they cannot
see packaging mistakes: a dependency imported but not declared, a console
script missing from ``[project.scripts]``, or an unpinned dependency whose new
major release breaks the import. All three happened in this repo (``mcp`` 2.x
removed ``FastMCP``; ``platformdirs`` and ``click`` were imported but not
declared; the ``inei`` command was not installed).

CI builds the wheel, installs it into an empty virtualenv with a fresh
dependency resolution, and runs this script with that virtualenv's Python in
isolated mode (``python -I``), so ``src/`` can never shadow the installed
package. It needs no network: listing tools does not call the INEI API.

    python -I scripts/smoke_installed.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import get_default_environment, stdio_client

EXPECTED_TOOLS = {
    "inei_get_departments",
    "inei_get_provinces",
    "inei_get_districts",
    "inei_search_indicators",
    "inei_get_indicator_data",
    "inei_browse_topics",
    "inei_get_geography_profile",
    "inei_get_census_dashboard",
    "inei_get_data_sources",
}


def console_script(name: str) -> str:
    """Path of a console script installed next to this interpreter."""
    bindir = os.path.dirname(sys.executable)
    found = shutil.which(name, path=bindir)
    if not found:
        raise SystemExit(f"FAIL: console script {name!r} is not installed in {bindir}")
    return found


def check_cli() -> None:
    inei = console_script("inei")
    out = subprocess.run([inei, "--version"], capture_output=True, text=True, check=True)
    print(f"ok   inei --version -> {out.stdout.strip()}")
    out = subprocess.run([inei, "describe", "--json"], capture_output=True, text=True, check=True)
    assert '"commands"' in out.stdout, out.stdout[:200]
    print("ok   inei describe --json")


async def check_mcp_server() -> None:
    params = StdioServerParameters(
        command=console_script("inei-mcp"),
        args=[],
        # Only the safe defaults (PATH, HOME, ...): no proxy variables, no .env.
        env=get_default_environment(),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"ok   initialize -> server {init.serverInfo.name!r}")
            tools = {tool.name for tool in (await session.list_tools()).tools}
            if tools != EXPECTED_TOOLS:
                raise SystemExit(
                    f"FAIL: tools/list mismatch\n  missing: {sorted(EXPECTED_TOOLS - tools)}"
                    f"\n  unexpected: {sorted(tools - EXPECTED_TOOLS)}"
                )
            print(f"ok   tools/list -> {len(tools)} tools")
            prompts = (await session.list_prompts()).prompts
            resources = (await session.list_resources()).resources
            print(f"ok   prompts/list -> {len(prompts)}, resources/list -> {len(resources)}")


def main() -> None:
    import inei_mcp

    location = os.path.dirname(inei_mcp.__file__)
    if "site-packages" not in location:
        raise SystemExit(f"FAIL: testing {location}, not an installed package")
    print(f"ok   inei_mcp {inei_mcp.__version__} imported from {location}")
    check_cli()
    anyio.run(check_mcp_server)
    print("smoke test passed")


if __name__ == "__main__":
    main()
