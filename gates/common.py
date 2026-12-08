# -*- coding: utf-8 -*-
"""W-001 门禁公共件：判据前置、确定性实跑、退出码 0=PASS / 1=FAIL / 2=SKIP。

纪律（c008 第二轮 P1-5）：G1–G4 禁用 SKIP，只有 PASS/FAIL 两态。
本模块保留退出码 2 仅用于「门禁自身无法运行」的故障显性化——它会被 run_gates
按 FAIL 处理，绝不等同于豁免。
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RC_PASS = 0
RC_FAIL = 1
RC_BROKEN = 2  # 门禁自身故障，按 FAIL 处理

C003_CANDIDATES = [
    os.environ.get("BRAINHUB_C003_PATH", ""),
    str(ROOT / "docs" / "ref" / "c003-message-protocol.md"),
    r"C:\Users\贤\WorkBuddy\2026-12-08-01-11-07\c003-message-protocol.md",  # 本地 v0 草案
]


def fail(msg: str) -> None:
    print(f"[FAIL] {msg}")
    sys.exit(RC_FAIL)


def check(cond: bool, msg: str) -> None:
    if not cond:
        fail(msg)


def fresh_db_path() -> str:
    return tempfile.mktemp(prefix="brainhub_gate_", suffix=".db")


def set_hub_env(db_path: str) -> None:
    """必须在 import hub 之前调用。"""
    os.environ["BRAINHUB_DB"] = db_path


def find_c003() -> str | None:
    for p in C003_CANDIDATES:
        if p and Path(p).is_file():
            return p
    return None


def free_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port
