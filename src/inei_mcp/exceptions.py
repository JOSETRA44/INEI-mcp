"""Domain exceptions, each carrying the machine-readable failure contract.

Every exception knows three things the CLI needs and the MCP server ignores:

    ``code``      the error envelope's ``error.code`` (Arsenal spec §1)
    ``exit_code`` the process exit status (Arsenal spec §2)
    ``hint``      what the caller should do next

The hierarchy is deliberately shallow and backwards compatible: everything the
old code caught as ``INEIAPIError`` (including timeouts) still is one.
"""

from __future__ import annotations


class INEIError(Exception):
    """Base for every INEI domain failure. Maps to exit code 1 / ``api``."""

    code: str = "internal"
    exit_code: int = 1
    default_hint: str = "Retry; if it persists, report the failing command."

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint or self.default_hint


class INEIAPIError(INEIError):
    """The INEI API answered with an error or an unexpected payload."""

    code = "api"
    exit_code = 1
    default_hint = (
        "The INEI Estadist API returned an unexpected response. "
        "Retry in a few seconds; the platform is intermittently unavailable."
    )

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        *,
        hint: str | None = None,
    ) -> None:
        super().__init__(message, hint=hint)
        self.status_code = status_code


class INEIUsageError(INEIError):
    """Bad flag, bad argument value, unknown format — the caller's mistake."""

    code = "usage"
    exit_code = 2
    default_hint = "Run `inei describe --json` to see valid commands and options."


class INEINotFoundError(INEIAPIError):
    """A geography, indicator or dashboard that does not exist."""

    code = "not_found"
    exit_code = 3
    default_hint = (
        "Check the identifier with `inei ubigeo departments` (id_geografia) "
        "or `inei indicators search <keyword>` (id_indicador)."
    )


class INEIEndpointUnavailableError(INEINotFoundError):
    """The endpoint itself is missing, not the identifier that was asked for.

    Raised when a 404 arrives without a JSON body, i.e. from the web server in
    front of the API rather than from the API. It keeps the ``not_found`` code
    and exit status 3 of its parent so the CLI contract does not change; only
    the message and hint differ, because pointing the user at another lookup
    command is useless when every endpoint is down.
    """

    default_hint = (
        "The INEI Estadist API did not answer this endpoint (non-JSON 404). "
        "The service may be offline, under maintenance or moved; check "
        "https://estadist.inei.gob.pe and retry later. INEI_BASE_URL overrides "
        "the API address if INEI publishes a new one."
    )


class INEIAuthError(INEIAPIError):
    """Authentication/authorization failure (401/403).

    The public Estadist API needs no key, so this only fires when a proxy or a
    future gated endpoint rejects the request.
    """

    code = "auth"
    exit_code = 4
    default_hint = (
        "The INEI Estadist API is public and needs no key — a 401/403 usually "
        "means a corporate proxy or firewall is intercepting the request."
    )


class INEIRateLimitError(INEIAPIError):
    """429 / quota exhausted."""

    code = "rate_limit"
    exit_code = 5
    default_hint = "Slow down: wait a minute, then retry (cached results are free)."


class INEINetworkError(INEIAPIError):
    """DNS failure, refused connection, TLS error — nothing was received."""

    code = "network"
    exit_code = 6
    default_hint = (
        "Check connectivity to estadistapi.inei.gob.pe; the INEI platform "
        "goes offline for maintenance fairly often."
    )


class INEITimeoutError(INEINetworkError):
    """The request exceeded ``INEI_TIMEOUT`` seconds."""

    default_hint = (
        "Some INEI endpoints take >10s. Raise INEI_TIMEOUT, or narrow the query."
    )


#: ``error.code`` -> process exit status, exactly as in Arsenal spec §2.
EXIT_CODES: dict[str, int] = {
    "ok": 0,
    "api": 1,
    "usage": 2,
    "not_found": 3,
    "auth": 4,
    "rate_limit": 5,
    "network": 6,
    "internal": 1,
}


def exit_code_for(exc: BaseException) -> int:
    """Process exit status for ``exc`` (1 for anything unrecognised)."""
    return getattr(exc, "exit_code", 1)


def error_code_for(exc: BaseException) -> str:
    """Envelope ``error.code`` for ``exc`` (``internal`` for anything else)."""
    return getattr(exc, "code", "internal")


def hint_for(exc: BaseException) -> str:
    """Actionable next step for ``exc``."""
    return getattr(exc, "hint", INEIError.default_hint)
