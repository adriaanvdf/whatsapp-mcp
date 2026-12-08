"""Side-effect-free helpers for MCP server configuration env vars."""

# Accepted WHATSAPP_MCP_TRANSPORT values mapped to FastMCP transport names.
# "http" is a friendly alias for the spec's current "streamable-http" transport.
TRANSPORT_ALIASES = {
    "stdio": "stdio",
    "http": "streamable-http",
    "streamable-http": "streamable-http",
    "streamable_http": "streamable-http",
    "sse": "sse",
}
DEFAULT_MCP_HOST = "127.0.0.1"
DEFAULT_MCP_PORT = 8000


def resolve_transport(value: str | None) -> str:
    """Map a WHATSAPP_MCP_TRANSPORT value to a FastMCP transport name.

    Unset or whitespace-only values default to "stdio".
    Raises ValueError for unrecognized values.
    """
    normalized = (value or "").strip().lower() or "stdio"
    try:
        return TRANSPORT_ALIASES[normalized]
    except KeyError:
        accepted = ", ".join(sorted(TRANSPORT_ALIASES))
        raise ValueError(
            f"Invalid WHATSAPP_MCP_TRANSPORT={value!r}; recommended values: stdio, http, sse "
            f"(http maps to the spec's streamable-http transport; all accepted inputs: {accepted})"
        ) from None


def resolve_host(value: str | None) -> str:
    """Parse WHATSAPP_MCP_HOST, defaulting to DEFAULT_MCP_HOST."""
    return (value or "").strip() or DEFAULT_MCP_HOST


def resolve_port(value: str | None) -> int:
    """Parse WHATSAPP_MCP_PORT, defaulting to DEFAULT_MCP_PORT.

    Unset or whitespace-only values default to DEFAULT_MCP_PORT.
    Raises ValueError for non-integer or out-of-range values.
    """
    value = (value or "").strip()
    if not value:
        return DEFAULT_MCP_PORT
    try:
        port = int(value)
    except ValueError:
        raise ValueError(f"Invalid WHATSAPP_MCP_PORT={value!r}; must be an integer") from None
    if not 1 <= port <= 65535:
        raise ValueError(f"Invalid WHATSAPP_MCP_PORT={value!r}; must be between 1 and 65535") from None
    return port


LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def check_network_auth(transport: str, host: str, consumers: dict) -> None:
    """Refuse a network transport off loopback without WHATSAPP_MCP_CONSUMERS.

    Token checks exist only on streamable-http, so consumers with any other
    network transport are refused too. Raises ValueError.
    """
    if transport == "stdio":
        return
    if consumers and transport != "streamable-http":
        raise ValueError("WHATSAPP_MCP_CONSUMERS needs WHATSAPP_MCP_TRANSPORT=http")
    if not consumers and host not in LOOPBACK_HOSTS:
        raise ValueError(f"WHATSAPP_MCP_HOST={host!r} is off loopback; set WHATSAPP_MCP_CONSUMERS to require tokens")


def resolve_allowed_hosts(value: str | None) -> list[str]:
    """Parse WHATSAPP_MCP_ALLOWED_HOSTS (comma-separated Host values) for DNS-rebinding protection.

    Loopback hosts are always allowed, for a health check from inside the container.
    """
    extra = [h.strip() for h in (value or "").split(",") if h.strip()]
    return [*extra, "127.0.0.1:*", "localhost:*", "[::1]:*"]
