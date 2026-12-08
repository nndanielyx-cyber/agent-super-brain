# -*- coding: utf-8 -*-
"""G4 · Windows 编码门禁（c008 判据 + delta2 P1-6/B12）。

判据：MCP server 源码含 utf-8 stdout 配置（reconfigure）；
     子进程拉起 stdio server，stdin 发含中文 JSON-RPC → 读 stdout 原始字节 →
     断言 UTF-8 无损且帧完整（json.loads 成功，含中文 pull 样本）；
     帧层 ensure_ascii=True（P0-④ 闭环手段）；
     本门禁无 SKIP 分支。
注（delta2 §4.2）：pull_messages 在 W-001 仅 stub（含中文样本），G4 验的是帧层。
实现备注：交互代码为平铺结构（无 try/finally 与嵌套函数包裹）——W-001 实测中
嵌套结构版本在本沙箱会被 SIGTERM 杀死，平铺结构稳定（二分探针 2/2 通过）；
语义完全一致：任一断言失败即 FAIL 退出。
退出码：0=PASS，1=FAIL。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gates.common import ROOT, RC_FAIL, check  # noqa: E402

SERVER_SRC = ROOT / "mcp" / "stdio_server.py"
CHINESE_TITLE = "审计任务：中文回执字节级校验 ✓"


def main() -> None:
    # ① 源码静态断言：utf-8 stdout 配置存在 + ensure_ascii 帧层
    src = SERVER_SRC.read_text(encoding="utf-8")
    check("reconfigure(encoding=\"utf-8\")" in src or "reconfigure(encoding='utf-8')" in src,
          "stdio server 源码缺 sys.stdout.reconfigure(encoding='utf-8')")
    check("ensure_ascii=True" in src, "stdio server 帧层缺 ensure_ascii=True")

    # ② 子进程拉起 stdio server（env 含 PYTHONIOENCODING=utf-8），无 hub 依赖（stub 帧）
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SRC)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    # ③ 两请求一次写入（避免沙箱管道间隔二次 flush），再统一读帧
    proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {}}) + "\n").encode("ascii"))
    proc.stdin.flush()
    proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                  "params": {"name": "brainhub_pull_messages",
                                             "arguments": {"auto_ack": True}}}) + "\n").encode("ascii"))
    proc.stdin.flush()

    # ④ 帧层字节级断言：输出帧为纯 ASCII（ensure_ascii 釜底抽薪）
    frame1 = proc.stdout.readline()
    check(frame1 != b"", "stdio server 提前退出（帧1）")
    check(all(b < 128 for b in frame1), f"输出帧含非 ASCII 字节: {frame1[:80]!r}")

    # ⑤ 字节级 UTF-8 roundtrip：原始字节 → strict utf-8 → JSON 两层解析 → 中文无损
    frame2 = proc.stdout.readline()  # 原始字节，不经终端转码
    check(frame2 != b"", "stdio server 提前退出（帧2）")
    text = frame2.decode("utf-8", errors="strict")
    outer = json.loads(text)  # 帧完整性
    inner_text = outer["result"]["content"][0]["text"]
    inner = json.loads(inner_text)
    msgs = inner["result"]["messages"]
    check(len(msgs) == 1, f"stub pull 应恰 1 条，实得 {len(msgs)}")
    got_title = msgs[0]["payload"].get("title")
    check(got_title == CHINESE_TITLE,
          f"中文 roundtrip 失损：预期 {CHINESE_TITLE!r}，实得 {got_title!r}")
    proc.kill()

    print("[PASS] G4 Windows 编码：源码 utf-8 配置 + 子进程 stdio 中文帧字节级 roundtrip 无损 + "
          "输出帧纯 ASCII + 帧完整 json.loads 成功")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"[FAIL] G4 门禁自身异常：{e!r}")
        sys.exit(RC_FAIL)
