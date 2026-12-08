# -*- coding: utf-8 -*-
"""G7 · MCP 注册门禁（c007 B1/B2；W-005）。

B1（机器可验部分）：~/.workbuddy/mcp.json 合法解析 + brainhub server 项存在 +
     command 解释器路径存在 + args[0] 指向仓内 stdio_server.py + 双平台命令键
     （文档含 python3=Mac / python 全路径=Win 两套样例）。
     ※ B1 的「连接器页已信任」属人工 UI 动作，门禁不代点、只出操作指引。
B2（工具可见）：子进程拉起 stdio server，initialize + tools/list 断言 4 工具名。
     B9/B10 由 G4 覆盖（中文回环 + 纯 ASCII 帧），本门不重做。

实现备注：平铺结构（无嵌套 try/finally）——沙箱四级进程树会 SIGTERM，
     G7 由 run_gates 进程内直跑（本进程 → stdio 子进程三级）。
退出码：0=PASS，1=FAIL。禁 SKIP。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, free_port  # noqa: E402

MCP_JSON = Path.home() / ".workbuddy" / "mcp.json"
SERVER_SRC = ROOT / "mcp" / "stdio_server.py"
DOC_MCP = ROOT / "docs" / "workbuddy-mcp-tools-v0.md"
EXPECTED_TOOLS = {
    "brainhub_claim_task", "brainhub_submit_result",
    "brainhub_pull_messages", "brainhub_ack_message",
}


def main() -> None:
    # ---------------- B1 机器可验部分 ----------------
    check(MCP_JSON.exists(), f"B1 mcp.json 不存在：{MCP_JSON}")
    cfg = json.loads(MCP_JSON.read_text(encoding="utf-8"))
    check(isinstance(cfg.get("mcpServers"), dict), "B1 mcp.json 缺 mcpServers 对象")
    srv = cfg["mcpServers"].get("brainhub")
    check(isinstance(srv, dict), "B1 mcpServers 缺 brainhub 项")
    check(bool(srv.get("command")) and isinstance(srv.get("args"), list) and srv["args"],
          "B1 brainhub 缺 command 或 args")

    # command 解释器必须存在（Win 全路径规避 WindowsApps 假 python）
    cmd = Path(srv["command"])
    check(cmd.exists() or any(Path(p).exists() for p in ("/usr/bin/python3", "/usr/local/bin/python3")),
          f"B1 command 解释器不存在：{cmd}")
    # args[0] 必须指向仓内 stdio server
    arg0 = Path(srv["args"][0]).resolve()
    check(arg0.exists() and arg0.name == "stdio_server.py",
          f"B1 args[0] 未指向仓内 stdio_server.py：{arg0}")
    check(arg0 == SERVER_SRC.resolve(), f"B1 args[0] 指向非本仓 server：{arg0} != {SERVER_SRC.resolve()}")

    env = srv.get("env") or {}
    check(env.get("PYTHONIOENCODING") == "utf-8", "B1 env 缺 PYTHONIOENCODING=utf-8（G4 帧层保障）")
    check("BRAINHUB_URL" in env and "BRAINHUB_AGENT_ID" in env and "BRAINHUB_AGENT_KEY" in env,
          "B1 env 缺 BRAINHUB_URL / BRAINHUB_AGENT_ID / BRAINHUB_AGENT_KEY")
    # 凭证须为 owner grant-role 签发的真 key（占位符不算配置完成）
    # 只断言形状（bh_ 前缀 + 非占位），不打印明文、不引入外部中枢依赖
    agent_key = env.get("BRAINHUB_AGENT_KEY", "")
    check(agent_key.startswith("bh_") and "SET_BY_OWNER_GRANT" not in agent_key,
          "B1 BRAINHUB_AGENT_KEY 仍为占位符或非签发 key——须由 owner grant-role 后替换")

    # 双平台命令键：文档须同时给出 python3(Mac) 与 python/全路径(Win) 两套样例
    doc = DOC_MCP.read_text(encoding="utf-8")
    check('"command":"python3"' in doc and ("Python312" in doc or "python.exe" in doc),
          "B1 文档缺 Mac python3 / Windows python 全路径双平台注册样例")
    print("[PASS] B1 mcp.json 合法 + 路径存在 + 双平台命令键（连接器信任待人工 UI 动作）")

    # ---------------- B2 工具可见 ----------------
    child_env = os.environ.copy()
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["BRAINHUB_URL"] = f"http://127.0.0.1:{free_port()}"
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SRC)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child_env,
    )
    for req in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ):
        proc.stdin.write((json.dumps(req, ensure_ascii=True) + "\n").encode("ascii"))
    proc.stdin.flush()
    frames = []
    for _ in range(2):
        line = proc.stdout.readline()
        check(bool(line), "B2 stdio server 未返回完整 JSON-RPC 帧")
        frames.append(json.loads(line.decode("utf-8")))
    proc.stdin.close()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()

    tools = {t["name"] for t in frames[1].get("result", {}).get("tools", [])}
    check(EXPECTED_TOOLS.issubset(tools),
          f"B2 tools/list 缺工具：{sorted(EXPECTED_TOOLS - tools)}（实得 {sorted(tools)}）")
    print(f"[PASS] B2 工具可见：{sorted(tools)}（4 工具名齐全）")

    print("[PASS] G7 MCP 注册：B1 机器可验部分 + B2 工具可见全过")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G7 异常：{e!r}", file=sys.stderr)
        sys.exit(RC_FAIL)
