#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrainHub Hub service wrapper (Windows Task Scheduler entry point).

Design constraints (C-009 / W-005 ops follow-up):
  - Task Scheduler actions cannot carry environment variables: pin BRAINHUB_DB here.
  - pythonw.exe has no console: redirect stdout/stderr to ~/.brainhub/logs/hub-service.log.
  - IgnoreNew only prevents concurrent *task instances*; a second uvicorn would fail
    on port bind, so refuse to start when 127.0.0.1:8765 is already listening.
  - Foreground process: Task Scheduler supervises lifetime; the 1-minute repetition
    acts as the crash self-heal (at most 60s downtime).

Exit codes: 0 = normal exit / already-running no-op; non-zero = startup failure.
"""
import os
import socket
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRAINHUB_HOME = Path.home() / ".brainhub"
LOG_DIR = BRAINHUB_HOME / "logs"
LOG_FILE = LOG_DIR / "hub-service.log"
DB_FILE = BRAINHUB_HOME / "hub.db"
HOST = "127.0.0.1"
PORT = 8765
LOG_MAX_BYTES = 2 * 1024 * 1024


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _log(msg: str) -> None:
    try:
        sys.stderr.write(f"[{_stamp()}] [BrainHub hub-service] {msg}\n")
        sys.stderr.flush()
    except Exception:
        pass


def _port_open() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, PORT)) == 0


def _redirect_streams() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX_BYTES:
            LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
    except Exception:
        pass
    stream = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream


def main() -> int:
    os.chdir(str(ROOT))
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    _redirect_streams()

    if _port_open():
        _log(f"port {HOST}:{PORT} already listening - no-op (single instance)")
        return 0

    # Fixed persistent store; never let the service inherit a temp DB from a shell.
    os.environ["BRAINHUB_DB"] = str(DB_FILE)
    # Local loopback calls must not go through any system proxy.
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
    _log(f"starting uvicorn hub.app:app on {HOST}:{PORT}, DB={DB_FILE}")

    try:
        from uvicorn import run
        run("hub.app:app", host=HOST, port=PORT, workers=1, log_level="info")
    except Exception as exc:
        _log(f"startup failed: {exc!r}")
        return 1
    _log("uvicorn exited")
    return 0


if __name__ == "__main__":
    sys.exit(main())
