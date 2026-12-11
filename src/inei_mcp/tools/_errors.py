"""One place that turns domain errors into MCP tool errors.

Every tool used to repeat its own ``try/except`` ladder and pass only
``str(exc)`` on, which dropped the typed ``hint`` the CLI already shows. The
hint is the part an agent can act on (e.g. "the service is under
maintenance" vs. "check the identifier"), so it travels with the message.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.fastmcp.exceptions import ToolError

from ..exceptions import INEIError


def tool_error_message(exc: INEIError) -> str:
    return f"{exc}\nHint: {exc.hint}"


@contextmanager
def domain_errors() -> Iterator[None]:
    """Re-raise any :class:`INEIError` as a :class:`ToolError` with its hint."""
    try:
        yield
    except INEIError as exc:
        raise ToolError(tool_error_message(exc)) from exc
