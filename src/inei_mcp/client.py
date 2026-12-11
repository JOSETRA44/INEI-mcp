import asyncio
import logging
from typing import Any

import httpx

from . import __version__
from .cache import CacheBackend, build_cache, make_key
from .config import INEISettings
from .exceptions import (
    INEIAPIError,
    INEIAuthError,
    INEIEndpointUnavailableError,
    INEINetworkError,
    INEINotFoundError,
    INEIRateLimitError,
    INEITimeoutError,
)

logger = logging.getLogger(__name__)

USER_AGENT = f"inei-mcp/{__version__} (https://github.com/JOSETRA44/INEI-mcp)"

#: Path prefixes whose payloads never change (Census 2017 is closed, the 25
#: departments are fixed by law) and therefore get the long TTL.
STATIC_PREFIXES = ("/cpv/", "/ubigeo/")


def _is_json(response: httpx.Response) -> bool:
    return "json" in response.headers.get("content-type", "").lower()


class INEIClient:
    """Async INEI Estadist API client with a pluggable cache and retry.

    The API is public (no auth required) — operates over HTTPS only.
    Some endpoints are slow (>10s) or intermittently unavailable; we use
    generous timeouts and expose this in tool descriptions.

    The cache backend is injected: the MCP server keeps the default in-memory
    cache, the CLI hands in a :class:`~inei_mcp.cache.DiskCache` so repeat
    queries are instant across separate process invocations.
    """

    def __init__(
        self,
        settings: INEISettings,
        cache: CacheBackend | None = None,
        refresh: bool = False,
    ) -> None:
        self._settings = settings
        self._cache: CacheBackend = cache or build_cache("memory")
        self._refresh = refresh
        self._http: httpx.AsyncClient | None = None
        self.cache_hits = 0
        self.cache_misses = 0

    @property
    def base_url(self) -> str:
        return self._settings.base_url

    @property
    def cache(self) -> CacheBackend:
        return self._cache

    async def __aenter__(self) -> "INEIClient":
        try:
            self._http = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(self._settings.timeout),
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
                follow_redirects=True,
            )
        except httpx.InvalidURL as exc:
            # httpx reads HTTP(S)_PROXY / ALL_PROXY / NO_PROXY here and rejects
            # entries it cannot parse. Measured with httpx 0.28: a bracketed
            # IPv6 host in NO_PROXY ("[::1]", a form curl accepts) fails even
            # with no proxy set, because httpx adds its own brackets. Without
            # this the CLI died with a raw traceback and the MCP server failed
            # to start with no explanation.
            raise INEINetworkError(
                f"Cannot configure the HTTP client: {exc}",
                hint=(
                    "Check INEI_BASE_URL and the proxy variables HTTP_PROXY, "
                    "HTTPS_PROXY, ALL_PROXY and NO_PROXY. httpx rejects IPv6 "
                    "hosts in NO_PROXY written in brackets: use ::1, not [::1]."
                ),
            ) from exc
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._http:
            await self._http.aclose()
            self._http = None

    # -- caching ------------------------------------------------------------

    def _cache_key(self, path: str, params: dict | None) -> str:
        return make_key(self.base_url, "GET", path, params)

    def ttl_for(self, path: str) -> int:
        """TTL in seconds for ``path``: static census/geography vs. indicators."""
        if path.startswith(STATIC_PREFIXES):
            return self._settings.cache_ttl_census
        return self._settings.cache_ttl

    @property
    def served_from_cache(self) -> bool:
        """True when every request of this run was answered by the cache."""
        return self.cache_hits > 0 and self.cache_misses == 0

    # -- requests -----------------------------------------------------------

    async def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        ttl: int | None = None,
    ) -> Any:
        """GET request with TTL cache and exponential retry."""
        assert self._http is not None, "INEIClient must be used as async context manager"

        key = self._cache_key(path, params)
        if not self._refresh:
            cached = self._cache.get(key)
            if cached is not None:
                logger.debug("Cache hit: %s", path)
                self.cache_hits += 1
                return cached
        self.cache_misses += 1

        last_error: Exception | None = None
        for attempt in range(self._settings.max_retries + 1):
            try:
                response = await self._http.get(path, params=params)
            except httpx.TimeoutException as exc:
                raise INEITimeoutError(
                    f"Request timed out after {self._settings.timeout}s: {path}. "
                    "Some INEI endpoints are slow — try again or use a shorter query."
                ) from exc
            except httpx.ConnectError as exc:
                raise INEINetworkError(f"Cannot connect to INEI API: {exc}") from exc
            except httpx.TransportError as exc:
                raise INEINetworkError(f"Network failure talking to INEI API: {exc}") from exc

            if response.status_code == 200:
                try:
                    data = response.json()
                except Exception as exc:
                    raise INEIAPIError(
                        f"Unexpected response format from INEI API: {response.text[:100]}"
                    ) from exc
                # Only successful responses are ever cached.
                self._cache.set(key, data, ttl if ttl is not None else self.ttl_for(path))
                return data

            if response.status_code == 404:
                if not _is_json(response):
                    # The API itself answers unknown IDs with a JSON body
                    # ({"detail": "Not found."}). A non-JSON 404 comes from the
                    # web server in front of it: the endpoint itself is gone,
                    # so "check your identifier" would send the user in circles.
                    raise INEIEndpointUnavailableError(
                        f"The INEI Estadist API endpoint is not available: {path} "
                        "(the server answered 404 with a non-JSON page)",
                        status_code=404,
                    )
                raise INEINotFoundError(
                    f"Resource not found: {path}",
                    status_code=404,
                )

            if response.status_code in (401, 403):
                raise INEIAuthError(
                    f"INEI API refused the request ({response.status_code}): {path}",
                    status_code=response.status_code,
                )

            if response.status_code in (500, 503, 429):
                wait = 2 ** (attempt + 1)
                logger.warning(
                    "INEI API error %d on %s; retrying in %ds",
                    response.status_code, path, wait,
                )
                error_cls = (
                    INEIRateLimitError if response.status_code == 429 else INEIAPIError
                )
                last_error = error_cls(
                    f"INEI API returned {response.status_code}",
                    status_code=response.status_code,
                )
                if attempt < self._settings.max_retries:
                    await asyncio.sleep(wait)
                    continue
                raise last_error

            raise INEIAPIError(
                f"INEI API error {response.status_code}: {response.text[:200]}",
                status_code=response.status_code,
            )

        raise last_error or INEIAPIError("Request failed after retries")
