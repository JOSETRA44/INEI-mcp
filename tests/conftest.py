"""Shared fixtures — every test in this suite is hermetic.

Two rules hold for the whole suite:

* **No network.** Every INEI request is answered by an ``httpx.MockTransport``
  installed over :class:`httpx.AsyncClient`. The real upstream
  (``estadistapi.inei.gob.pe``) is currently 404-ing every path, so a test that
  reached out would not just be slow — it would be wrong.
* **No user state.** ``INEI_CACHE_DIR`` is redirected into ``tmp_path`` for
  every test, so nothing ever reads or writes the developer's real cache.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Callable

import httpx
import pytest
from click.testing import CliRunner

from inei_mcp import client as client_module
from inei_mcp import config as config_module
from inei_mcp.cache import NullCache
from inei_mcp.cli.main import cli
from inei_mcp.client import INEIClient
from inei_mcp.config import get_settings

#: Captured at import time, before any test can monkeypatch it, so installing
#: the fake transport twice inside one test never wraps a previous wrapper.
_REAL_ASYNC_CLIENT = httpx.AsyncClient


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """Point every knob the CLI reads at throwaway state."""
    monkeypatch.setenv("INEI_CACHE_DIR", str(tmp_path / "cache"))
    # Retries back off exponentially (2s, then 4s). Zero keeps the suite fast
    # *and* makes "exactly one upstream request" assertions exact.
    monkeypatch.setenv("INEI_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")
    # INEISettings is a process-wide singleton; drop it so the env above wins.
    monkeypatch.setattr(config_module, "_settings", None)


@pytest.fixture
def cache_dir(tmp_path) -> Any:
    """The directory ``isolated_env`` pointed ``INEI_CACHE_DIR`` at."""
    return tmp_path / "cache"


# ---------------------------------------------------------------------------
# fake upstream
# ---------------------------------------------------------------------------

class FakeUpstream:
    """Answers requests from ``handler`` and records every one of them."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self._handler = handler
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._handler(request)

    @property
    def call_count(self) -> int:
        return len(self.requests)

    @property
    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


def json_routes(routes: dict[str, Any], status: int = 200) -> Callable:
    """Serve ``routes`` (path suffix -> payload); anything unrouted 404s.

    404-by-default mirrors the live API's present behaviour, so a test that
    mistypes a path fails loudly instead of quietly passing.
    """

    def _handler(request: httpx.Request) -> httpx.Response:
        for suffix, payload in routes.items():
            if request.url.path.endswith(suffix):
                return httpx.Response(status, json=payload)
        return httpx.Response(404, json={"detail": "Not found."})

    return _handler


def always(payload: Any, status: int = 200) -> Callable:
    """Answer every path with the same payload."""

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    return _handler


def status(code: int, payload: Any = None) -> Callable:
    """Answer every path with HTTP ``code``."""

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(code, json=payload if payload is not None else {"detail": "no"})

    return _handler


def raises(exc: Exception) -> Callable:
    """Transport-level failure (connect error, timeout) instead of a response."""

    def _handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return _handler


def forbidden(request: httpx.Request) -> httpx.Response:  # pragma: no cover - guard
    """Handler for tests that must not touch the network at all."""
    raise AssertionError(f"unexpected upstream request: {request.url}")


@pytest.fixture
def fake_api(monkeypatch) -> Callable[[Callable], FakeUpstream]:
    """Install a mock transport; returns the recorder for assertions."""

    def install(handler: Callable[[httpx.Request], httpx.Response]) -> FakeUpstream:
        upstream = FakeUpstream(handler)

        def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
            kwargs["transport"] = httpx.MockTransport(upstream)
            return _REAL_ASYNC_CLIENT(*args, **kwargs)

        monkeypatch.setattr(client_module.httpx, "AsyncClient", factory)
        return upstream

    return install


@pytest.fixture
def api_client(fake_api):
    """Async context manager yielding an INEIClient wired to a fake upstream."""

    @asynccontextmanager
    async def _open(handler: Callable, cache: Any = None, refresh: bool = False):
        fake_api(handler)
        async with INEIClient(get_settings(), cache=cache or NullCache(), refresh=refresh) as client:
            yield client

    return _open


# ---------------------------------------------------------------------------
# CLI driving
# ---------------------------------------------------------------------------

@pytest.fixture
def run_cli():
    """Invoke the real click app; ``result.stdout``/``result.stderr`` stay split."""
    runner = CliRunner()

    def _run(*args: str):
        return runner.invoke(cli, list(args))

    return _run
