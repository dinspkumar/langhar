#!/usr/bin/env bash
# Langhar — stop backend (:8000) + frontend (:4200), wherever they were started.
#
# Usage:
#   ./stop.sh          stop both servers (SIGTERM, then SIGKILL after ~5s)
#
# Only processes listening on ports 8000/4200 are touched. Safe to run when
# nothing is running.
set -euo pipefail

BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-4200}"
FIRESTORE_PORT="${FIRESTORE_PORT:-8080}"
EMULATOR_UI_PORT="${EMULATOR_UI_PORT:-4000}"

pids_on() {
    lsof -nP -tiTCP:"$1" -sTCP:LISTEN 2>/dev/null || true
}

stop_port() {
    local port="$1" label="$2" sig="${3:-TERM}"
    local pids
    pids="$(pids_on "$port")"
    if [ -z "$pids" ]; then
        echo "$label (:$port) is not running."
        return 0
    fi
    echo "Stopping $label (:$port) — PID(s): $(echo $pids | tr '\n' ' ')"
    kill "-$sig" $pids 2>/dev/null || true
    for _ in 1 2 3 4 5; do
        [ -z "$(pids_on "$port")" ] && break
        sleep 1
    done
    pids="$(pids_on "$port")"
    if [ -n "$pids" ]; then
        echo "$label did not exit on SIG${sig}, sending SIGKILL..."
        kill -9 $pids 2>/dev/null || true
        sleep 1
    fi
    if [ -n "$(pids_on "$port")" ]; then
        echo "ERROR: $label (:$port) is still listening." >&2
        return 1
    fi
    echo "$label stopped."
}

# Stop order mirrors start.sh teardown: frontend, backend, then emulator.
stop_port "$FRONTEND_PORT" "Frontend"
stop_port "$BACKEND_PORT" "Backend"
stop_port "$FIRESTORE_PORT" "Firestore emulator" INT
stop_port "$EMULATOR_UI_PORT" "Firestore emulator UI" INT
echo "Langhar stopped."
