"""Tests for the HTTP transport's bearer-token and tool allow-list."""

import asyncio
import hashlib
import json

import pytest

from http_auth import ConsumerAuthMiddleware, UncheckableBodyError, find_consumer, load_consumers, refused_tool

READ = "read-token-0123456789abcdef0123456789"
SEND = "send-token-0123456789abcdef0123456789"


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


CONSUMERS_JSON = json.dumps(
    {
        _digest(READ): {"label": "reader", "tools": ["list_chats", "list_messages"]},
        _digest(SEND): {"label": "sender", "tools": ["send_message"]},
    }
)


class TestLoadConsumers:
    def test_empty_means_none(self):
        assert load_consumers(None) == {}
        assert load_consumers("  ") == {}

    def test_parses_entries(self):
        consumers = load_consumers(CONSUMERS_JSON)
        assert consumers[_digest(READ)]["tools"] == frozenset({"list_chats", "list_messages"})

    @pytest.mark.parametrize(
        "value",
        [
            "not json",
            "[]",
            "{}",
            json.dumps({"ABC": {"label": "x", "tools": ["a"]}}),
            json.dumps({_digest(READ).upper(): {"label": "x", "tools": ["a"]}}),
            json.dumps({_digest(READ): {"label": "", "tools": ["a"]}}),
            json.dumps({_digest(READ): {"label": "x", "tools": []}}),
            json.dumps({_digest(READ): {"label": "x", "tools": "list_chats"}}),
            json.dumps({_digest(READ): ["x"]}),
            json.dumps({_digest(READ) + "\n": {"label": "x", "tools": ["a"]}}),
        ],
    )
    def test_rejects_malformed(self, value):
        with pytest.raises(ValueError, match="WHATSAPP_MCP_CONSUMERS"):
            load_consumers(value)


class TestFindConsumer:
    consumers = load_consumers(CONSUMERS_JSON)

    def test_known_token(self):
        assert find_consumer(self.consumers, f"Bearer {READ}")["label"] == "reader"
        assert find_consumer(self.consumers, f"bearer  {SEND}")["label"] == "sender"

    @pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer ", f"Basic {READ}", READ, "Bearer wrong"])
    def test_unknown_or_missing(self, header):
        assert find_consumer(self.consumers, header) is None


class TestRefusedTool:
    allowed = frozenset({"list_chats"})

    def _call(self, name):
        return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}}

    def test_allowed_call_passes(self):
        assert refused_tool(json.dumps(self._call("list_chats")).encode(), self.allowed) is None

    def test_other_methods_pass(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
        assert refused_tool(body, self.allowed) is None

    def test_refuses_outside_list(self):
        assert refused_tool(json.dumps(self._call("send_message")).encode(), self.allowed) == "send_message"

    def test_refuses_inside_batch(self):
        body = json.dumps([self._call("list_chats"), self._call("send_message")]).encode()
        assert refused_tool(body, self.allowed) == "send_message"

    @pytest.mark.parametrize(
        "body",
        [
            b"not json",
            b"\xff\xfe",
            b"42",
            b'"tools/call"',
            b'{"method": "tools/list", "method": "tools/call", "params": {"name": "send_message"}}',
            b'{"method": "tools/call", "params": {"name": "list_chats", "name": "send_message"}}',
            b"[" * 100000 + b"]" * 100000,
        ],
    )
    def test_uncheckable_body_raises(self, body):
        with pytest.raises(UncheckableBodyError):
            refused_tool(body, self.allowed)

    def test_refuses_call_without_name(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {}}).encode()
        assert refused_tool(body, self.allowed) == "None"


def _run(middleware, method="POST", headers=(), body=b""):
    """Drive the middleware once; return (status, the body the inner app saw or None)."""
    seen = {}

    async def app(scope, receive, send):
        message = await receive()
        seen["body"] = message.get("body", b"")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    sent = []
    chunks = [body[:5], body[5:]]

    async def receive():
        chunk = chunks.pop(0)
        return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}

    async def send(message):
        sent.append(message)

    middleware.app = app
    scope = {"type": "http", "method": method, "headers": list(headers)}
    asyncio.run(middleware(scope, receive, send))
    return sent[0]["status"], seen.get("body")


class TestMiddleware:
    def _mw(self):
        return ConsumerAuthMiddleware(None, load_consumers(CONSUMERS_JSON))

    def _auth(self, token):
        return [(b"authorization", f"Bearer {token}".encode())]

    def test_no_token_is_401(self):
        status, seen = _run(self._mw(), body=b"{}")
        assert (status, seen) == (401, None)

    def test_read_token_cannot_send(self):
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "send_message"}}
        status, seen = _run(self._mw(), headers=self._auth(READ), body=json.dumps(call).encode())
        assert (status, seen) == (403, None)

    def test_send_token_can_send_and_body_is_replayed_whole(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "send_message"}})
        status, seen = _run(self._mw(), headers=self._auth(SEND), body=body.encode())
        assert (status, seen) == (200, body.encode())

    def test_get_with_token_passes(self):
        status, _ = _run(self._mw(), method="GET", headers=self._auth(READ))
        assert status == 200

    def test_duplicate_keys_are_400_and_never_forwarded(self):
        body = b'{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_chats", "name": "send_message"}}'
        status, seen = _run(self._mw(), headers=self._auth(READ), body=body)
        assert (status, seen) == (400, None)

    def test_lowercase_post_is_still_checked(self):
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "send_message"}}
        status, seen = _run(self._mw(), method="post", headers=self._auth(READ), body=json.dumps(call).encode())
        assert (status, seen) == (403, None)
