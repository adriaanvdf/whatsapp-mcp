"""Bearer-token check and per-token tool allow-list for the HTTP transport.

WHATSAPP_MCP_CONSUMERS maps the SHA-256 hex digest of each accepted token to a
label and the tools that token may call:

    {"<sha256 hex>": {"label": "litellm-whatsapp-read", "tools": ["list_chats"]}}

Only digests are configured, never a token. A request without a known token gets
401; a `tools/call` for a tool outside the token's list gets 403 before it reaches
the server, so a read credential cannot send even if the caller's own filter fails.
"""

import hashlib
import hmac
import json
import re

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
MAX_BODY_BYTES = 4 * 1024 * 1024


def load_consumers(value: str | None) -> dict[str, dict]:
    """Parse WHATSAPP_MCP_CONSUMERS. Empty means none; anything malformed raises ValueError."""
    value = (value or "").strip()
    if not value:
        return {}
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        raise ValueError("WHATSAPP_MCP_CONSUMERS is not valid JSON") from None
    if not isinstance(data, dict) or not data:
        raise ValueError("WHATSAPP_MCP_CONSUMERS must be a non-empty JSON object")
    consumers = {}
    for digest, entry in data.items():
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            raise ValueError("WHATSAPP_MCP_CONSUMERS keys must be lowercase SHA-256 hex digests")
        if not isinstance(entry, dict):
            raise ValueError(f"WHATSAPP_MCP_CONSUMERS entry {digest[:8]}… must be an object")
        label, tools = entry.get("label"), entry.get("tools")
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"WHATSAPP_MCP_CONSUMERS entry {digest[:8]}… needs a label")
        if not isinstance(tools, list) or not tools or not all(isinstance(t, str) and t for t in tools):
            raise ValueError(f"WHATSAPP_MCP_CONSUMERS entry {label} needs a non-empty list of tool names")
        consumers[digest] = {"label": label, "tools": frozenset(tools)}
    return consumers


def find_consumer(consumers: dict[str, dict], authorization: str | None) -> dict | None:
    """Return the consumer whose token is in a `Bearer <token>` header, else None."""
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    found = None
    for known, consumer in consumers.items():
        # Compare against every entry, so timing does not reveal which one matched.
        if hmac.compare_digest(known, digest):
            found = consumer
    return found


class UncheckableBodyError(ValueError):
    """A body this check cannot read the same way the server would."""


def _no_duplicate_keys(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise UncheckableBodyError("duplicate key")
    return dict(pairs)


def refused_tool(body: bytes, allowed: frozenset) -> str | None:
    """Name the first tools/call in a JSON-RPC body (single or batch) outside `allowed`.

    Raises UncheckableBodyError when the body is not a JSON object or array, or has a duplicate key anywhere, so a body
    the server's own parser might read differently is refused rather than passed through unchecked.
    """
    try:
        message = json.loads(body, object_pairs_hook=_no_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise UncheckableBodyError(type(error).__name__) from None
    if not isinstance(message, (dict, list)):
        raise UncheckableBodyError("not a JSON object or array")
    for item in message if isinstance(message, list) else [message]:
        if isinstance(item, dict) and item.get("method") == "tools/call":
            params = item.get("params")
            name = params.get("name") if isinstance(params, dict) else None
            if not isinstance(name, str) or name not in allowed:
                return str(name)
    return None


class ConsumerAuthMiddleware:
    """ASGI middleware enforcing load_consumers' map on every HTTP request."""

    def __init__(self, app, consumers: dict[str, dict]):
        self.app = app
        self.consumers = consumers

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        consumer = find_consumer(self.consumers, authorization)
        if consumer is None:
            await _reply(send, 401, "missing or unknown bearer token")
            return
        # Only methods that carry no JSON-RPC call skip the body check; any other method string, whatever its case,
        # is checked rather than trusting the server to refuse it.
        if str(scope.get("method", "")).upper() in ("GET", "DELETE", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        body = b""
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > MAX_BODY_BYTES:
                await _reply(send, 413, "request body too large")
                return
        try:
            tool = refused_tool(body, consumer["tools"])
        except UncheckableBodyError:
            await _reply(send, 400, "request body must be a JSON-RPC object or array without duplicate keys")
            return
        if tool is not None:
            await _reply(send, 403, f"tool {tool} is not allowed for {consumer['label']}")
            return
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


async def _reply(send, status: int, error: str) -> None:
    payload = json.dumps({"error": error}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": payload})
