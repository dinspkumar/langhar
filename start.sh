#!/usr/bin/env bash
# Langhar — start Firestore emulator (local dev), backend (:8000) + frontend (:4200).
#
# Usage:
#   ./start.sh             start emulator + backend + frontend (Ctrl+C stops all)
#   NO_OPEN=1 ./start.sh   start without opening the browser
#
# Cloud mode: if GOOGLE_APPLICATION_CREDENTIALS or USE_CLOUD_FIRESTORE=1 is set
# (and FIRESTORE_EMULATOR_HOST is unset), the local emulator is skipped.
#
# Logs: /tmp/langhar/emulator.log, /tmp/langhar/backend.log, /tmp/langhar/frontend.log
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
LOG_DIR="${LOG_DIR:-/tmp/langhar}"
EMULATOR_LOG="$LOG_DIR/emulator.log"
BACKEND_LOG="$LOG_DIR/backend.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"
EMULATOR_DATA_DIR="${FIRESTORE_EMULATOR_DATA_DIR:-$BACKEND_DIR/data/firestore-emulator}"
EMULATOR_HOST_PORT="${FIRESTORE_EMULATOR_HOST:-127.0.0.1:8080}"
EMULATOR_URL="http://${EMULATOR_HOST_PORT}"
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

emulator_healthy() {
    curl -s -o /dev/null "$EMULATOR_URL" >/dev/null 2>&1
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
            tail -n 30 "$EMULATOR_LOG" "$BACKEND_LOG" "$FRONTEND_LOG" >&2 2>/dev/null || true
            return 1
        fi
        sleep "$interval"
    done
    echo "ERROR: $desc did not come up. Last log lines:" >&2
    tail -n 30 "$EMULATOR_LOG" "$BACKEND_LOG" "$FRONTEND_LOG" >&2 2>/dev/null || true
    return 1
}

# --- Firestore mode (local emulator by default) -----------------------------
USE_EMULATOR=0
if [ -n "${FIRESTORE_EMULATOR_HOST:-}" ]; then
    USE_EMULATOR=1
elif [ -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ] && [ "${USE_CLOUD_FIRESTORE:-0}" != "1" ]; then
    USE_EMULATOR=1
    export FIRESTORE_EMULATOR_HOST="127.0.0.1:8080"
    export FIREBASE_PROJECT_ID="${FIREBASE_PROJECT_ID:-demo-langhar}"
fi
export FIREBASE_PROJECT_ID="${FIREBASE_PROJECT_ID:-demo-langhar}"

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

# --- Start Firestore Emulator (when in emulator mode and not already up) ----
if [ "$USE_EMULATOR" -eq 1 ]; then
    EMULATOR_PORT="${FIRESTORE_EMULATOR_HOST##*:}"
    if port_in_use "$EMULATOR_PORT"; then
        echo "Using existing Firestore emulator on $FIRESTORE_EMULATOR_HOST."
    else
        for jdk_bin in /opt/homebrew/opt/openjdk/bin /usr/local/opt/openjdk/bin; do
            if [ -x "$jdk_bin/java" ]; then
                export PATH="$jdk_bin:$PATH"
                break
            fi
        done
        if ! java -version >/dev/null 2>&1; then
            echo "ERROR: A Java runtime (JDK 11+) is required for the local Firestore emulator." >&2
            echo "Install it on macOS with: brew install openjdk" >&2
            exit 1
        fi
        mkdir -p "$(dirname "$EMULATOR_DATA_DIR")"
        FIREBASE_CMD=(npx -y firebase-tools@latest)
        if command -v firebase >/dev/null 2>&1; then
            FIREBASE_CMD=(firebase)
        fi
        EMU_ARGS=(emulators:start --only firestore --project "$FIREBASE_PROJECT_ID" --export-on-exit "$EMULATOR_DATA_DIR")
        if [ -f "$EMULATOR_DATA_DIR/firebase-export-metadata.json" ]; then
            EMU_ARGS+=(--import "$EMULATOR_DATA_DIR")
        fi
        echo "Starting Firestore emulator on $FIRESTORE_EMULATOR_HOST (project: $FIREBASE_PROJECT_ID, log: $EMULATOR_LOG)"
        (cd "$ROOT" && exec "${FIREBASE_CMD[@]}" "${EMU_ARGS[@]}") >"$EMULATOR_LOG" 2>&1 &
        EMU_PID=$!
        PIDS+=($EMU_PID)
        wait_for "Firestore emulator" "$EMULATOR_URL" 120 1 emulator_healthy "$EMU_PID" || exit 1
    fi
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
if [ "$USE_EMULATOR" -eq 1 ]; then
    echo "  Firestore: http://$FIRESTORE_EMULATOR_HOST (Emulator UI: http://127.0.0.1:4000, project: $FIREBASE_PROJECT_ID)"
fi
echo "Press Ctrl+C to stop all servers."
echo ""

if [ "${NO_OPEN:-}" != "1" ] && command -v open >/dev/null 2>&1; then
    open "$FRONTEND_URL" >/dev/null 2>&1 || true
fi

# Exit when either server exits; the trap then stops the other one.
wait "${PIDS[@]}" 2>/dev/null || true
