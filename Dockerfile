# One image for both processes: the Go bridge and the Python MCP server. The
# bridge's REST API listens on 127.0.0.1 only, so both run in one container:
#
#   /app/run-all.sh   starts both; when either exits the container exits, so a
#                     restart policy restarts them together
#   (default command) the bridge alone, for pairing or a stdio setup
#
# The server finds the bridge's databases and its .bridge-token through the
# default ../whatsapp-bridge/store path, so the layout needs no settings. Mount
# the store volume at /app/whatsapp-bridge/store. Off loopback the server
# refuses to start without WHATSAPP_MCP_CONSUMERS (whatsapp-mcp-server/http_auth.py).
# With a read-only root, mount a tmpfs at /tmp: media previews and transcription
# need a temporary directory. No audio tools: ffmpeg is not installed.

FROM golang:1.26-bookworm@sha256:ea47ee45f1284d60f9cc09cb2c3bb4f508c256b640bd8bb30342ff13d1adcb52 AS bridge
WORKDIR /src
COPY whatsapp-bridge/go.mod whatsapp-bridge/go.sum ./
RUN go mod download
COPY whatsapp-bridge/ ./
# go-sqlite3 needs cgo; the runtime image below has the matching glibc.
RUN CGO_ENABLED=1 go build -trimpath -ldflags="-s -w" -o /out/whatsapp-bridge .

FROM ghcr.io/astral-sh/uv:0.9@sha256:538e0b39736e7feae937a65983e49d2ab75e1559d35041f9878b7b7e51de91e4 AS uv

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS server
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app/whatsapp-mcp-server
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY whatsapp-mcp-server/pyproject.toml whatsapp-mcp-server/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY whatsapp-mcp-server/*.py ./

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
RUN groupadd -g 10001 whatsapp && useradd -u 10001 -g 10001 -M -s /usr/sbin/nologin whatsapp
COPY --from=server /app/whatsapp-mcp-server /app/whatsapp-mcp-server
COPY --from=bridge /out/whatsapp-bridge /app/whatsapp-bridge/whatsapp-bridge
COPY run-all.sh /app/run-all.sh
RUN install -d -o 10001 -g 10001 -m 700 /app/whatsapp-bridge/store && install -d -m 755 /app/outbox
# send_file may only read from here; an empty, root-owned folder in the image means no local file can be sent,
# and a read-only root needs no writable ~/.local/share/whatsapp-mcp/outbox.
ENV WHATSAPP_MEDIA_ROOTS=/app/outbox
USER 10001:10001
WORKDIR /app/whatsapp-bridge
CMD ["/app/whatsapp-bridge/whatsapp-bridge"]
