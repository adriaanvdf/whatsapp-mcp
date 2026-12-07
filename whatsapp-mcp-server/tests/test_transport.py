"""Tests for MCP transport selection."""

import pytest

from mcp_config import check_network_auth, resolve_allowed_hosts, resolve_host, resolve_port, resolve_transport


class TestResolveTransport:
    """Tests for resolve_transport()."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, "stdio"),
            ("", "stdio"),
            ("   ", "stdio"),
            ("\t\n", "stdio"),
            ("  STDIO ", "stdio"),
            ("http", "streamable-http"),
            ("Http", "streamable-http"),
            ("streamable-http", "streamable-http"),
            ("streamable_http", "streamable-http"),
            ("sse", "sse"),
        ],
    )
    def test_valid_values(self, value, expected):
        assert resolve_transport(value) == expected

    def test_invalid_value_raises(self):
        with pytest.raises(ValueError, match="Invalid WHATSAPP_MCP_TRANSPORT"):
            resolve_transport("websocket")


class TestResolveHost:
    """Tests for resolve_host()."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, "127.0.0.1"),
            ("", "127.0.0.1"),
            ("   ", "127.0.0.1"),
            ("\t\n", "127.0.0.1"),
            (" 127.0.0.1 ", "127.0.0.1"),
            ("0.0.0.0", "0.0.0.0"),
        ],
    )
    def test_values(self, value, expected):
        assert resolve_host(value) == expected


class TestResolvePort:
    """Tests for resolve_port()."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, 8000),
            ("", 8000),
            ("   ", 8000),
            ("\t\n", 8000),
            ("9000", 9000),
            (" 9000 ", 9000),
            ("1", 1),
            ("65535", 65535),
        ],
    )
    def test_valid_values(self, value, expected):
        assert resolve_port(value) == expected

    def test_non_integer_raises(self):
        with pytest.raises(ValueError, match="Invalid WHATSAPP_MCP_PORT"):
            resolve_port("not-a-number")

    def test_out_of_range_raises(self):
        for value in ("0", "-1", "65536"):
            with pytest.raises(ValueError, match="Invalid WHATSAPP_MCP_PORT"):
                resolve_port(value)


class TestCheckNetworkAuth:
    """Tests for check_network_auth()."""

    def test_stdio_needs_nothing(self):
        check_network_auth("stdio", "0.0.0.0", {})

    def test_loopback_without_consumers_is_allowed(self):
        check_network_auth("streamable-http", "127.0.0.1", {})

    def test_off_loopback_without_consumers_is_refused(self):
        with pytest.raises(ValueError, match="WHATSAPP_MCP_CONSUMERS"):
            check_network_auth("streamable-http", "0.0.0.0", {})

    def test_off_loopback_with_consumers_is_allowed(self):
        check_network_auth("streamable-http", "0.0.0.0", {"x": {}})

    def test_consumers_on_sse_are_refused(self):
        with pytest.raises(ValueError, match="TRANSPORT=http"):
            check_network_auth("sse", "0.0.0.0", {"x": {}})


def test_allowed_hosts_keep_loopback():
    assert resolve_allowed_hosts(" whatsapp:8000 , ") == ["whatsapp:8000", "127.0.0.1:*", "localhost:*", "[::1]:*"]
    assert resolve_allowed_hosts(None) == ["127.0.0.1:*", "localhost:*", "[::1]:*"]
