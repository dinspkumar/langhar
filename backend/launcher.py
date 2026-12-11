"""Desktop launcher entrypoint for Langhar (dev & PyInstaller standalone .exe)."""
from __future__ import annotations

import argparse
import logging
import multiprocessing
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Ensure `backend/` is importable when running `python backend/launcher.py` from repo root.
_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import uvicorn  # noqa: E402

from app.core.config import data_dir, firestore_settings, is_frozen  # noqa: E402
from app.main import app  # noqa: E402

logger = logging.getLogger("langhar.launcher")


def _load_dotenv_file(path: Path) -> None:
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            if key:
                os.environ.setdefault(key, value)
    except OSError:
        pass


def _load_env_files() -> None:
    candidates: list[Path] = []
    if is_frozen():
        candidates.append(Path(sys.executable).resolve().parent / ".env")
    candidates.append(data_dir() / ".env")
    if not is_frozen():
        candidates.append(_THIS_DIR / ".env")
    for candidate in candidates:
        _load_dotenv_file(candidate)


def _configure_logging(log_level: str) -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    try:
        log_dir = data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                log_dir / "langhar.log",
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        )
    except OSError:
        pass

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers or None,
        force=True,
    )


def _wait_for_server(
    server: uvicorn.Server,
    connect_host: str,
    port: int,
    timeout: float = 30.0,
) -> bool:
    base_url = f"http://{connect_host}:{port}"
    health_url = f"{base_url}/api/health"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not server.should_exit:
        if server.started:
            try:
                with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                    if 200 <= resp.status < 400:
                        logger.info("Langhar is ready at %s/", base_url)
                        return True
            except (urllib.error.URLError, OSError):
                pass
        time.sleep(0.2)
    return False


def _wait_and_open_browser(
    server: uvicorn.Server,
    connect_host: str,
    port: int,
    open_browser: bool,
) -> None:
    if _wait_for_server(server, connect_host, port) and open_browser:
        webbrowser.open(f"http://{connect_host}:{port}/")


def _configure_webview(webview_module: object) -> None:
    # pywebview disables WebView2 downloads by default. Enable its native
    # Save As handler so PDF download links work in the packaged app.
    webview_module.settings["ALLOW_DOWNLOADS"] = True


def _show_startup_error(message: str) -> None:
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Langhar", 0x10)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_host = os.getenv("LANGHAR_HOST", "127.0.0.1")
    default_port_raw = os.getenv("LANGHAR_PORT", "8000")
    try:
        default_port = int(default_port_raw)
    except ValueError:
        default_port = 8000

    parser = argparse.ArgumentParser(
        prog="langhar",
        description="Start the Langhar Tally Sync desktop server and open the web UI.",
    )
    parser.add_argument(
        "--host",
        default=default_host,
        help=f"Bind host (default: {default_host})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=default_port,
        help=f"Bind port (default: {default_port})",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the desktop window or browser on startup",
    )
    parser.add_argument(
        "--browser",
        action="store_true",
        help="Open in the default web browser instead of the native desktop window",
    )
    parser.add_argument(
        "--log-level",
        default=os.getenv("LANGHAR_LOG_LEVEL", "info"),
        choices=("critical", "error", "warning", "info", "debug"),
        help="Server log level (default: info)",
    )
    return parser.parse_args(argv)


def _firebase_runtime_dir() -> Path | None:
    """Locate bundled portable Firebase runtime (node + jre + firebase-tools)."""
    override = (os.getenv("LANGHAR_FIREBASE_RUNTIME") or "").strip()
    if override:
        candidate = Path(override).expanduser()
        return candidate if candidate.is_dir() else None
    if is_frozen():
        candidate = Path(sys.executable).resolve().parent / "firebase-runtime"
        return candidate if candidate.is_dir() else None
    return None


def _seed_emulator_cache(runtime_dir: Path) -> None:
    """Copy pre-bundled Firestore emulator JARs into ~/.cache/firebase/emulators if missing."""
    src_cache = runtime_dir / "emulators-cache"
    if not src_cache.is_dir():
        return
    dest_cache = Path.home() / ".cache" / "firebase" / "emulators"
    try:
        dest_cache.mkdir(parents=True, exist_ok=True)
        for item in src_cache.iterdir():
            target = dest_cache / item.name
            if not target.exists():
                if item.is_dir():
                    shutil.copytree(item, target)
                else:
                    shutil.copy2(item, target)
    except OSError as err:
        logger.warning("Could not seed Firebase emulator cache: %s", err)


def _is_tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _parse_host_port(host_port: str) -> tuple[str, int]:
    if ":" in host_port:
        host, port_str = host_port.rsplit(":", 1)
        try:
            return host.strip() or "127.0.0.1", int(port_str.strip())
        except ValueError:
            pass
    return "127.0.0.1", 8080


def _start_local_emulator() -> subprocess.Popen[bytes] | None:
    """Auto-start local Firestore emulator if configured/defaulted and not already running."""
    if os.getenv("LANGHAR_NO_EMULATOR") == "1":
        return None

    runtime_dir = _firebase_runtime_dir()
    settings = firestore_settings()

    if settings["mode"] == "unconfigured" and runtime_dir is not None:
        os.environ.setdefault("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
        os.environ.setdefault("FIREBASE_PROJECT_ID", "demo-langhar")
        settings = firestore_settings()

    if settings["mode"] != "emulator":
        return None

    emu_host, emu_port = _parse_host_port(settings.get("emulator_host") or "127.0.0.1:8080")
    if _is_tcp_open(emu_host, emu_port):
        logger.info("Local Firestore emulator already running at %s:%d", emu_host, emu_port)
        return None

    project_id = settings.get("project_id") or "demo-langhar"
    emu_data_dir = data_dir() / "firestore-emulator"
    emu_data_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    cmd: list[str]
    cwd: str | None = None

    if runtime_dir is not None:
        _seed_emulator_cache(runtime_dir)
        node_exe = runtime_dir / "node" / ("node.exe" if os.name == "nt" else "node")
        firebase_js = (
            runtime_dir / "firebase-tools" / "node_modules" / "firebase-tools" / "lib" / "bin" / "firebase.js"
        )
        jre_bin = runtime_dir / "jre" / "bin"
        project_dir = runtime_dir / "project"
        if not node_exe.is_file() or not firebase_js.is_file():
            logger.warning("Bundled firebase-runtime is incomplete at %s", runtime_dir)
            return None
        path_parts = [str(node_exe.parent)]
        if jre_bin.is_dir():
            path_parts.insert(0, str(jre_bin))
            env["JAVA_HOME"] = str(runtime_dir / "jre")
        if env.get("PATH"):
            path_parts.append(env["PATH"])
        env["PATH"] = os.pathsep.join(path_parts)
        cmd = [str(node_exe), str(firebase_js)]
        if project_dir.is_dir():
            cwd = str(project_dir)
    else:
        firebase_bin = shutil.which("firebase")
        if not firebase_bin:
            return None
        cmd = [firebase_bin]

    cmd.extend(["emulators:start", "--only", "firestore", "--project", project_id])
    if (emu_data_dir / "firebase-export-metadata.json").is_file():
        cmd.extend(["--import", str(emu_data_dir)])
    cmd.extend(["--export-on-exit", str(emu_data_dir)])

    log_dir = data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    emu_log = open(log_dir / "firestore-emulator.log", "ab")  # noqa: SIM115

    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )

    logger.info("Starting local Firestore emulator for project '%s'...", project_id)
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=emu_log,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )

    deadline = time.monotonic() + 25.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            logger.warning("Local Firestore emulator exited early with code %s", proc.returncode)
            return None
        if _is_tcp_open(emu_host, emu_port, timeout=0.5):
            logger.info("Local Firestore emulator is ready at %s:%d", emu_host, emu_port)
            return proc
        time.sleep(0.4)

    logger.warning("Timed out waiting for local Firestore emulator at %s:%d", emu_host, emu_port)
    return proc


def _stop_local_emulator(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    logger.info("Stopping local Firestore emulator...")
    try:
        if os.name == "nt":
            import signal

            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.terminate()
        proc.wait(timeout=8.0)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except OSError:
            pass


def _run_with_webview(
    server: uvicorn.Server,
    connect_host: str,
    port: int,
) -> None:
    import webview

    _configure_webview(webview)
    server_thread = threading.Thread(
        target=server.run,
        daemon=True,
        name="langhar-uvicorn-server",
    )
    server_thread.start()

    try:
        if not _wait_for_server(server, connect_host, port):
            raise RuntimeError("Langhar server did not become ready within 30 seconds.")

        url = f"http://{connect_host}:{port}/"
        webview.create_window("Langhar", url, min_size=(1024, 700))
        if os.name == "nt":
            webview.start(gui="edgechromium")
        else:
            webview.start()
    finally:
        server.should_exit = True
        server_thread.join(timeout=5.0)


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    args = parse_args(argv)
    _load_env_files()
    _configure_logging(args.log_level)

    emulator_proc: subprocess.Popen[bytes] | None = None
    try:
        emulator_proc = _start_local_emulator()

        connect_host = "127.0.0.1" if args.host in {"0.0.0.0", "::"} else args.host
        open_ui = not args.no_browser and os.getenv("NO_OPEN") != "1"
        force_browser = args.browser or os.getenv("LANGHAR_OPEN_BROWSER") == "1"

        logger.info("Starting Langhar server on http://%s:%d/ (data dir: %s)", connect_host, args.port, data_dir())

        config = uvicorn.Config(
            app,
            host=args.host,
            port=args.port,
            log_level=args.log_level,
            log_config=None,
        )
        server = uvicorn.Server(config)

        use_webview = False
        if open_ui and not force_browser:
            try:
                import webview  # noqa: F401

                use_webview = True
            except ImportError:
                logger.info("pywebview is not installed; falling back to default web browser.")

        if use_webview:
            _run_with_webview(server, connect_host, args.port)
        else:
            ready_thread = threading.Thread(
                target=_wait_and_open_browser,
                args=(server, connect_host, args.port, open_ui),
                daemon=True,
                name="langhar-browser-opener",
            )
            ready_thread.start()
            server.run()
    except KeyboardInterrupt:
        logger.info("Shutting down Langhar...")
    except Exception:
        logger.exception("Langhar failed to start.")
        if is_frozen() and not args.no_browser:
            _show_startup_error(
                "Langhar could not start. Check the log file for details:\n"
                f"{data_dir() / 'logs' / 'langhar.log'}"
            )
        return 1
    finally:
        _stop_local_emulator(emulator_proc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
