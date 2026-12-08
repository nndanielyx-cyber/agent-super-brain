# -*- coding: utf-8 -*-
"""W-001 门禁总入口：顺序实跑 G1–G4，汇总 PASS/FAIL + 退出码。

放行规则（c008）：G1–G4 全 PASS 才允许写实现代码（W-002）；任一 FAIL 打回。
纪律：任何 SKIP 都按 FAIL 处理（第二轮 P1-5），无豁免分支。

执行架构备注（W-001 实测踩坑，留痕）：
- G1–G3 以子进程隔离跑（各自绑定独立临时库）。
- G4 必须由本进程内直跑：本沙箱环境下「run_gates → G4 → stdio 子进程」四级
  进程树会在 G4 读帧处卡死；而 G4 直跑（本进程 → stdio 子进程，三级）正常。
  G4 模块导入即绑定全新临时库（BRAINHUB_DB 在其模块顶部先行设置），与
  G1–G3 的子进程实例互不干扰。
"""
import importlib
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SUBPROCESS_GATES = [
    ("G0", ROOT / "gates" / "g0_route_whitelist.py"),
    ("G1", ROOT / "gates" / "g1_register_auth.py"),
    ("G2", ROOT / "gates" / "g2_protocol_semantics.py"),
    ("G3", ROOT / "gates" / "g3_claim_atomicity.py"),
    ("G6", ROOT / "gates" / "g6_runtime.py"),  # C-009：运行时判据（A28-A34/B13-B18）
    ("G8", ROOT / "gates" / "g8_w007.py"),  # W-007：协同闭环（A35-A42/B19-B20）
    ("G9", ROOT / "gates" / "g9_debate.py"),  # c010：辩证辩论（A46-A50）
    ("G11", ROOT / "gates" / "g11_cognition.py"),  # c011：认知分工（A51-A55）
    ("G12", ROOT / "gates" / "g12_cowindow.py"),  # c013：同窗实时对话（A56-A60）
]
INPROCESS_GATES = [
    ("G4", "gates.g4_windows_encoding"),
    ("G5", "gates.g5_outbox_spool"),  # W-002：outbox 防丢重传（workbuddy-mcp-tools-v0 §4.2）
    ("G7", "gates.g7_mcp_registration"),  # W-005：MCP 注册（c007 B1/B2）
]

TIMEOUT_S = 300


def main() -> int:
    results = []
    for name, path in SUBPROCESS_GATES:
        t0 = time.time()
        try:
            proc = subprocess.run([sys.executable, str(path)], capture_output=True,
                                  text=True, timeout=TIMEOUT_S, cwd=str(ROOT))
            rc, out, err = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired:
            rc, out, err = 124, "", f"timeout {TIMEOUT_S}s"
        dur = time.time() - t0
        verdict = "PASS" if rc == 0 else "FAIL"
        results.append((name, verdict, rc, dur))
        print(f"--- {name} {verdict} (rc={rc}, {dur:.1f}s) ---")
        if out.strip():
            print(out.strip())
        if rc != 0 and err.strip():
            print("[stderr]", err.strip()[-2000:])

    for name, module_name in INPROCESS_GATES:
        t0 = time.time()
        out_buf = []
        try:
            mod = importlib.import_module(module_name)
            try:
                mod.main()  # main 内部 sys.exit(0)=PASS
                rc = 0
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        except SystemExit as e:  # gate 内部 fail() 直接退出
            rc = e.code if isinstance(e.code, int) else 1
        except Exception as e:
            rc = 1
            print(f"[stderr] {name} 进程内直跑异常：{e!r}")
        dur = time.time() - t0
        verdict = "PASS" if rc == 0 else "FAIL"
        results.append((name, verdict, rc, dur))
        print(f"--- {name} {verdict} (rc={rc}, {dur:.1f}s, in-process) ---")

    print("\n===== W-007 门禁汇总 =====")
    all_pass = True
    for name, verdict, rc, dur in results:
        print(f"{name}: {verdict} (rc={rc}, {dur:.1f}s)")
        all_pass = all_pass and verdict == "PASS"
    print(f"总体: {'ALL PASS — 可回写台账并进入验收' if all_pass else 'FAIL — 打回，不许放行'}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
