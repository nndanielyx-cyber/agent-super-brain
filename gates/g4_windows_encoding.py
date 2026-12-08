# -*- coding: utf-8 -*-
"""G4 · Windows 编码门禁（c008 判据 + delta2 P1-6/B12）。

判据：MCP server 源码含 utf-8 stdout 配置（reconfigure）；
     子进程拉起 stdio server，stdin 发含中文 JSON-RPC → 读 stdout 原始字节 →
     断言 UTF-8 无损且帧完整（json.loads 成功，中文样本经 tools/list 描述回环）；
     帧层 ensure_ascii=True（P0-④ 闭环手段）；
     中枢不可达时结构化返回 BRAINHUB_UNAVAILABLE（不裸崩）。
     本门禁无 SKIP 分支。
注（W-002）：pull_messages 已是完整实现（delta2 §4.2 stub 解除），中文样本改用
tools/list 的工具 description 回环；不可达样本用 tools/call 真实工具验证结构化错误。
实现备注：交互代码为平铺结构（无 try/finally 与嵌套函数包裹）——W-001 实测中
嵌套结构版本在本沙箱会被 SIGTERM 杀死，平铺结构稳定；任一断言失败即 FAIL 退出。
退出码：0=PASS，1=FAIL。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check, free_port  # noqa: E402

SERVER_SRC = ROOT / "mcp" / "stdio_server.py"
CHINESE_DESC = "向 BrainHub 中枢原子领取下一个任务。无任务立即返回空结果，不做内部轮询。"


def main() -> None:
    # ① 源码静态断言：utf-8 stdout 配置存在 + ensure_ascii 帧层
    src = SERVER_SRC.read_text(encoding="utf-8")
    check("reconfigure(encoding=\"utf-8\")" in src or "reconfigure(encoding='utf-8')" in src,
          "stdio server 源码缺 sys.stdout.reconfigure(encoding='utf-8')")
    check("ensure_ascii=True" in src, "stdio server 帧层缺 ensure_ascii=True")

    # ② 子进程拉起 stdio server：中枢指向必然不可达端口（W-002 起 pull 为真实实现）
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["BRAINHUB_URL"] = f"http://127.0.0.1:{free_port()}"
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SRC)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    # ③ 三请求一次写入（避免沙箱管道间隔二次 flush），再统一读帧
    for req in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "brainhub_pull_messages", "arguments": {"auto_ack": True}}},
    ):
        proc.stdin.write((json.dumps(req) + "\n").encode("ascii"))
    proc.stdin.flush()

    # ④ 帧层字节级断言：输出帧为纯 ASCII（ensure_ascii 釜底抽薪）
    frame1 = proc.stdout.readline()
    check(frame1 != b"", "stdio server 提前退出（帧1 initialize）")
    check(all(b < 128 for b in frame1), f"输出帧含非 ASCII 字节: {frame1[:80]!r}")

    # ⑤ 字节级 UTF-8 roundtrip：tools/list 描述含中文样本
    frame2 = proc.stdout.readline()
    check(frame2 != b"", "stdio server 提前退出（帧2 tools/list）")
    text = frame2.decode("utf-8", errors="strict")
    outer = json.loads(text)  # 帧完整性
    tools = outer["result"]["tools"]
    check(any(t["name"] == "brainhub_claim_task" for t in tools),
          f"tools/list 缺 brainhub_claim_task，实得 {[t['name'] for t in tools]}")
    got_desc = next(t["description"] for t in tools if t["name"] == "brainhub_claim_task")
    check(got_desc == CHINESE_DESC,
          f"中文 roundtrip 失损：预期 {CHINESE_DESC!r}，实得 {got_desc!r}")

    # ⑥ 中枢不可达：pull_messages 结构化返回，不裸崩
    frame3 = proc.stdout.readline()
    check(frame3 != b"", "stdio server 提前退出（帧3 pull）")
    outer3 = json.loads(frame3.decode("utf-8", errors="strict"))
    inner3 = json.loads(outer3["result"]["content"][0]["text"])
    check(inner3.get("status") == 0
          and inner3.get("error", {}).get("code") == "BRAINHUB_UNAVAILABLE",
          f"中枢不可达应结构化返回 BRAINHUB_UNAVAILABLE，实得 {frame3[:120]!r}")
    proc.kill()

    print("[PASS] G4 Windows 编码：源码 utf-8 配置 + 子进程 stdio 中文帧字节级 roundtrip 无损"
          "（tools/list 描述）+ 输出帧纯 ASCII + 帧完整 json.loads 成功 + 不可达结构化返回")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G4 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
