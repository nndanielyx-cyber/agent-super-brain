# -*- coding: utf-8 -*-
"""G0 · 路由白名单门禁（delta2 §4.3）：app.py 注册路由必须与白名单 §二 精确一致。

判据：超集即越界——出现 §4.2 任一端点（verdict/decision/artifacts/DELETE/…）→ FAIL；
不在白名单清单内的路由 → FAIL。退出码 0=PASS，1=FAIL。禁 SKIP。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fail  # noqa: E402

sys.path.insert(0, str(ROOT))

APP_SRC = ROOT / "hub" / "app.py"

ALLOWED_ROUTES = {
    ("GET", "/healthz"),
    ("GET", "/v0/meta"),
    ("POST", "/v0/agents/register"),
    ("POST", "/v0/agents/{id}/grant-role"),
    ("POST", "/v0/agents/{id}/rotate"),
    ("GET", "/v0/gate"),
    ("POST", "/v0/gate/report"),
    ("POST", "/v0/tasks"),
    ("POST", "/v0/tasks/{id}/assign"),
    ("GET", "/v0/tasks/{id}"),
    ("POST", "/v0/tasks/{id}/result"),
    ("POST", "/v0/queue/next"),
    ("POST", "/v0/messages"),
    ("GET", "/v0/messages"),
    ("POST", "/v0/messages/{id}/ack"),
}

FORBIDDEN_MARKERS = ("verdict", "decision", "artifact")  # delta2 §4.2


def main() -> None:
    src = APP_SRC.read_text(encoding="utf-8")
    found = set()
    for m in re.finditer(r'@app\.(get|post|put|delete|patch)\(\s*"([^"]+)"', src):
        method, path = m.group(1).upper(), m.group(2)
        # 路径参数名归一为 {id}
        path = re.sub(r"\{[^}]+\}", "{id}", path)
        found.add((method, path))
        if method in ("DELETE", "PUT", "PATCH"):
            fail(f"G0 越界：注册了 {method} {path}（delta2 §4.2）")
        for marker in FORBIDDEN_MARKERS:
            if marker in path.lower():
                fail(f"G0 越界：路由含禁止标记 {marker!r}（delta2 §4.2）：{method} {path}")

    extra = found - ALLOWED_ROUTES
    check(not extra, f"G0 超集即越界：白名单外路由 {sorted(extra)}")
    missing = ALLOWED_ROUTES - found
    check(not missing, f"G0 白名单内路由未实现：{sorted(missing)}")

    print(f"[PASS] G0 路由白名单：{len(found)} 条路由与 delta2 §4.1 精确一致，无越界")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G0 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
