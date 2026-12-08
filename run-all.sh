#!/bin/bash
# Runs the bridge and the MCP server in one container, sharing loopback and the
# store. When either exits, the other is stopped and the container exits with
# its status, so the container's restart policy restarts both together.
set -u
cd /app/whatsapp-bridge
/app/whatsapp-bridge/whatsapp-bridge &
/app/whatsapp-mcp-server/.venv/bin/python /app/whatsapp-mcp-server/main.py &
stop() { kill -TERM $(jobs -p) 2>/dev/null; wait; exit 143; }
trap stop TERM INT
wait -n
status=$?
# Neither process should stop on its own: a clean exit still counts as a failure, so any restart policy restarts both.
[ "$status" -eq 0 ] && status=1
kill -TERM $(jobs -p) 2>/dev/null
wait
exit "$status"
