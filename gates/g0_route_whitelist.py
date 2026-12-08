# -*- coding: utf-8 -*-
"""G0 · 路由白名单门禁（delta2 §4.3 + §4.2 W-002 解锁清单 + C-009 §1 单条消息）。

W-001 白名单 15 端点 + W-002 解锁 8 端点 + C-009/W-004 单条消息 1 端点 + W-006 业务端点 3 端点 = 27 端点。
判据：超集即越界——不在白名单清单内的路由 → FAIL；PUT/PATCH → FAIL。
退出码 0=PASS，1=FAIL。禁 SKIP。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, fail  # noqa: E402

sys.path.insert(0, str(ROOT))

APP_SRC = ROOT / "hub" / "app.py"

ALLOWED_ROUTES = {
    # W-001（delta2 §4.1）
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
    # C-009 §1 / W-004（消息模型全量对齐 A28）
    ("GET", "/v0/messages/{id}"),
    # W-006 业务端点（大哥 22:41 确认：A27–A30）
    ("GET", "/v0/tasks"),
    ("GET", "/v0/stats/tasks"),
    ("POST", "/v0/tasks/batch"),
    # W-002 解锁（delta2 §4.2 + api-surface §2）
    ("POST", "/v0/tasks/{id}/verdict"),
    ("POST", "/v0/tasks/{id}/decision"),
    ("POST", "/v0/artifacts"),
    ("GET", "/v0/artifacts/{id}"),
    ("DELETE", "/v0/tasks/{id}"),
    ("GET", "/v0/agents"),
    ("GET", "/v0/agents/{id}"),
    ("POST", "/v0/agents/{id}/revoke"),
    # 一期模式③辩证辩论（c010）
    ("POST", "/v0/tasks/{id}/debate"),
    ("POST", "/v0/tasks/{id}/cognition"),
    # c013 同窗对话（A56-A60）
    ("POST", "/v0/chat/say"),
    ("GET", "/v0/chat/stream"),
    ("GET", "/v0/chat/history"),
    ("POST", "/v0/presence/beat"),
    ("GET", "/v0/presence"),
}

# W-002 后仍禁的 HTTP 方法与标记（白名单精确一致兜底）
FORBIDDEN_METHODS = ("PUT", "PATCH")


def main() -> None:
    src = APP_SRC.read_text(encoding="utf-8")
    found = set()
    for m in re.finditer(r'@app\.(get|post|put|delete|patch)\(\s*"([^"]+)"', src):
        method, path = m.group(1).upper(), m.group(2)
        # 路径参数名归一为 {id}
        path = re.sub(r"\{[^}]+\}", "{id}", path)
        found.add((method, path))
        if method in FORBIDDEN_METHODS:
            fail(f"G0 越界：注册了 {method} {path}（白名单外方法）")

    extra = found - ALLOWED_ROUTES
    check(not extra, f"G0 超集即越界：白名单外路由 {sorted(extra)}")
    missing = ALLOWED_ROUTES - found
    check(not missing, f"G0 白名单内路由未实现：{sorted(missing)}")

    print(f"[PASS] G0 路由白名单：{len(found)} 条路由与 W-001 15 + W-002 8 + C-009 1 + W-006 3 + c010 debate 1 + c011 cognition 1 + c013 chat/presence 5 清单精确一致，无越界")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G0 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
