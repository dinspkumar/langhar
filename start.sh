#!/usr/bin/env bash
# Langhar — start backend (:8000) + frontend (:4200) using local SQLite (langhar.db).
#
# Usage:
#   ./start.sh             start backend + frontend (Ctrl+C stops all)
#   NO_OPEN=1 ./start.sh   start without opening the browser
#
# Logs: /tmp/langhar/backend.log, /tmp/langhar/frontend.log
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
LOG_DIR="${LOG_DIR:-/tmp/langhar}"
BACKEND_LOG="$LOG_DIR/backend.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"
BACKEND_HEALTH_URL="http://127.0.0.1:8000/api/health"
FRONTEND_URL="http://localhost:4200"

mkdir -p "$LOG_DIR"
PIDS=()

cleanup() {
    echo ""
    echo "Stopping Langhar..."
    for pid in "${PIDS[@]:-}"; do
        [ -n "$pid" ] && kill -INT "$pid" 2>/dev/null || true
    done
    for pid in "${PIDS[@]:-}"; do
        [ -n "$pid" ] && wait "$pid" 2>/dev/null || true
    done
}
trap cleanup INT TERM

port_in_use() {
    lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
}

backend_healthy() {
    curl -fsS "$BACKEND_HEALTH_URL" >/dev/null 2>&1
}

frontend_ok() {
    curl -fsS "$FRONTEND_URL" >/dev/null 2>&1
}

wait_for() { # description url attempts interval check_fn [pid]
    local desc="$1" url="$2" attempts="$3" interval="$4" fn="$5" pid="${6:-}"
    echo "Waiting for $desc ($url) ..."
    for ((i = 1; i <= attempts; i++)); do
        if "$fn"; then
            echo "$desc is up."
            return 0
        fi
        if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then
            echo "ERROR: $desc exited early. Last log lines:" >&2
            tail -n 30 "$BACKEND_LOG" "$FRONTEND_LOG" >&2 2>/dev/null || true
            return 1
        fi
        sleep "$interval"
    done
    echo "ERROR: $desc did not come up. Last log lines:" >&2
    tail -n 30 "$BACKEND_LOG" "$FRONTEND_LOG" >&2 2>/dev/null || true
    return 1
}

# --- Already running? -------------------------------------------------------
if backend_healthy && frontend_ok; then
    echo "Langhar is already running: $FRONTEND_URL"
    exit 0
fi
if port_in_use 8000 && ! backend_healthy; then
    echo "ERROR: port 8000 is in use by another process. Stop it first, e.g.:" >&2
    echo "  lsof -tiTCP:8000 -sTCP:LISTEN | xargs kill" >&2
    exit 1
fi
if port_in_use 4200 && ! frontend_ok; then
    echo "ERROR: port 4200 is in use by another process. Stop it first, e.g.:" >&2
    echo "  lsof -tiTCP:4200 -sTCP:LISTEN | xargs kill" >&2
    exit 1
fi

# --- Dependencies (only installed when missing) ------------------------------
if [ ! -x "$BACKEND_DIR/.venv/bin/uvicorn" ]; then
    echo "Setting up backend (python3.12 venv + pip install)..."
    command -v python3.12 >/dev/null 2>&1 || {
        echo "ERROR: python3.12 not found. Install it, e.g. 'brew install python@3.12'." >&2
        exit 1
    }
    (cd "$BACKEND_DIR" && python3.12 -m venv .venv && .venv/bin/pip install -q -e ".[dev]")
fi

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
    echo "Setting up frontend (npm install)..."
    command -v npm >/dev/null 2>&1 || {
        echo "ERROR: npm not found. Install Node 22/24/26+ first." >&2
        exit 1
    }
    (cd "$FRONTEND_DIR" && npm install)
fi

# --- Start servers -----------------------------------------------------------
# Note: use uvicorn directly; the `fastapi dev` CLI needs fastapi[standard],
# which is not in pyproject.toml.
echo "Starting backend on http://127.0.0.1:8000 (log: $BACKEND_LOG)"
(cd "$BACKEND_DIR" && exec .venv/bin/uvicorn app.main:app --reload --reload-dir app --port 8000) >"$BACKEND_LOG" 2>&1 &
BACKEND_PID=$!
PIDS+=($BACKEND_PID)

if ! backend_healthy; then
    wait_for "backend" "$BACKEND_HEALTH_URL" 30 1 backend_healthy "$BACKEND_PID" || exit 1
fi

echo "Starting frontend on $FRONTEND_URL (log: $FRONTEND_LOG)"
(cd "$FRONTEND_DIR" && exec npm start) >"$FRONTEND_LOG" 2>&1 &
FRONTEND_PID=$!
PIDS+=($FRONTEND_PID)

if ! frontend_ok; then
    wait_for "frontend" "$FRONTEND_URL" 60 1 frontend_ok "$FRONTEND_PID" || exit 1
fi

echo ""
echo "Langhar is running:"
echo "  Frontend:  $FRONTEND_URL"
echo "  Backend:   http://127.0.0.1:8000  (docs: http://127.0.0.1:8000/docs)"
echo "Press Ctrl+C to stop all servers."
echo ""

if [ "${NO_OPEN:-}" != "1" ] && command -v open >/dev/null 2>&1; then
    open "$FRONTEND_URL" >/dev/null 2>&1 || true
fi

# Exit when either server exits; the trap then stops the other one.
wait "${PIDS[@]}" 2>/dev/null || true
