#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""BrainHub 中枢快速恢复（换机/重装后一键重建运行态）。

安全纪律：
- 所有 key 只在运行时生成，写本地 <home>/*.key（0600），绝不打印明文、绝不入仓。
- owner key 是最高凭据：只在库内留 hash。若 DB 在但 owner.key 丢失，无法反推，
  必须用 --fresh 重建 DB（旧库备份为 hub.db.bak.<ts>，历史任务随之归档）。
- 门禁 G1–G4 由仓内 gates/ 判据脚本真跑，全 PASS 后才由 owner 回写放行。

用法：
  python3 tools/restore_hub.py --dry-run   # 临时目录 + 临时端口，起临时服务端到端演练，结束即清理
  python3 tools/restore_hub.py             # 幂等恢复：已完成的步骤自动跳过，不覆盖现有 key
  python3 tools/restore_hub.py --fresh     # 重建 DB（旧库备份），用于 owner.key 丢失或强制重来
  python3 tools/restore_hub.py --host 100.x.x.x --port 8766

前置：pip install --user fastapi uvicorn httpx；Tailscale 已登录（生产环境）。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GATE_SCRIPTS = [
    "g1_register_auth.py",
    "g2_protocol_semantics.py",
    "g3_claim_atomicity.py",
    "g4_windows_encoding.py",
]
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def log(msg):
    print(f"[restore] {msg}", flush=True)


def check_deps():
    missing = []
    for mod in ("fastapi", "uvicorn", "httpx"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        log(f"[FATAL] 缺依赖：{', '.join(missing)}；先运行 pip install --user fastapi uvicorn httpx")
        sys.exit(2)


def api(base, method, path, agent_id=None, key=None, body=None):
    headers = {"Content-Type": "application/json"}
    if agent_id:
        headers["X-Agent-ID"] = agent_id
    if key:
        headers["X-Agent-Key"] = key
    data = json.dumps(body, ensure_ascii=True).encode("ascii") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with _opener.open(req, timeout=10) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}
    except Exception as e:
        return 0, {"error": repr(e)}


def wait_health(base, timeout_s=20):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        st, _ = api(base, "GET", "/healthz")
        if st == 200:
            return True
        time.sleep(0.4)
    return False


def detect_tailscale_ip():
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        if out and out.startswith("100."):
            return out
    except Exception:
        pass
    return None


def save_key(home, name, key, force=False):
    """key 只落本地 600 文件，绝不打印明文。"""
    p = home / f"{name}.key"
    if p.exists() and not force:
        log(f"{name}.key 已存在，跳过写入（如需轮换用 --force）")
        return p
    p.write_text(key, encoding="ascii")
    os.chmod(p, 0o600)
    log(f"{name}.key 已写入（0600，前缀 {key[:12]}）")
    return p


def load_key(home, name):
    p = home / f"{name}.key"
    return p.read_text(encoding="ascii").strip() if p.exists() else None


def ensure_db_and_owner(home, fresh=False):
    from hub import bootstrap

    db = home / "hub.db"
    if fresh and db.exists():
        bak = home / f"hub.db.bak.{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        shutil.move(str(db), str(bak))
        log(f"旧库已备份为 {bak.name}")
    os.environ["BRAINHUB_DB"] = str(db)
    if db.exists() and load_key(home, "owner"):
        log("DB 与 owner.key 均在，跳过 bootstrap")
        return load_key(home, "owner")
    if db.exists() and not load_key(home, "owner"):
        log("[FATAL] DB 存在但 owner.key 丢失：key 只存 hash 无法反推，请用 --fresh 重建")
        sys.exit(3)
    # bootstrap() 会向 stdout 打印一次明文 key——重定向到内存，禁止泄漏到终端/日志
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        raw = bootstrap.bootstrap(str(db))
    if not raw:
        log("[FATAL] bootstrap 未返回 key 且 DB 不存在，异常退出")
        sys.exit(4)
    save_key(home, "owner", raw, force=True)
    log("owner 引导完成（新 key 已落本地，库内仅存 hash）")
    return raw


def run_gates():
    results = {}
    for g in GATE_SCRIPTS:
        p = subprocess.run([sys.executable, str(ROOT / "gates" / g)],
                           cwd=str(ROOT), capture_output=True, text=True, timeout=180)
        ok = p.returncode == 0
        results[g] = ok
        tail = (p.stdout or p.stderr).strip().splitlines()
        log(f"{g}: {'PASS' if ok else 'FAIL'} {'(exit=' + str(p.returncode) + ')' if not ok else ''} {tail[-1][:120] if tail else ''}")
    if not all(results.values()):
        log("[FATAL] G1–G4 有 FAIL，拒绝放行门禁")
        sys.exit(5)
    return results


def open_gate(base, owner_key):
    st, data = api(base, "GET", "/v0/gate", "owner", owner_key)
    if st == 200 and data.get("release") == 1:
        log("门禁已放行（release=1），跳过重复回写")
        return True
    st, data = api(base, "POST", "/v0/gate/report", "owner", owner_key,
                   {"gates": {"g1": "PASS", "g2": "PASS", "g3": "PASS", "g4": "PASS"}})
    if st == 200 and data.get("release") == 1:
        log("门禁已由 owner 回写放行（release=1）")
        return True
    log(f"[FATAL] 门禁放行失败：HTTP={st} {data}")
    return False


def register_agent(base, owner_key, agent_id, role, home, force=False):
    st, data = api(base, "POST", "/v0/agents/register", "owner", owner_key,
                   {"agent_id": agent_id, "platform": "macos", "version": "restore"})
    if st not in (200, 201, 409) and not (isinstance(data, dict) and data.get("agent_id")):
        log(f"[WARN] 注册 {agent_id} 返回 HTTP={st} {data}（可能已存在，继续尝试授角色）")
    # grant-role 每次换 key 且旧 key 立即失效——只调用一次，存最新
    st, data = api(base, "POST", f"/v0/agents/{agent_id}/grant-role", "owner", owner_key,
                   {"role": role})
    if st != 200 or not data.get("key"):
        log(f"[FATAL] 授角色失败 {agent_id}: HTTP={st} {data}")
        sys.exit(6)
    save_key(home, agent_id, data["key"], force=force)
    log(f"{agent_id} 已授权 {role}（key 前缀 {data['key'][:12]}）")


def verify(base, owner_key, peer_key):
    st, _ = api(base, "GET", "/healthz")
    log(f"healthz HTTP={st}")
    st, gate = api(base, "GET", "/v0/gate", "owner", owner_key)
    log(f"gate(release)={gate.get('release') if isinstance(gate, dict) else '?'} HTTP={st}")
    st, _ = api(base, "GET", "/v0/gate", "peer-mini", peer_key)
    log(f"peer-mini 鉴权 HTTP={st}（200=有效）")
    # 越权边界：architect 改门禁必须被拒
    st, _ = api(base, "POST", "/v0/gate/report", "peer-mini", peer_key,
                {"gates": {"g1": "FAIL"}})
    log(f"越权改门禁 HTTP={st}（403=边界守住）")
    # 越权必须 403 且门禁未被篡改（release 仍为 1）
    return st == 403 and gate.get("release") == 1


def start_service(home, host, port):
    """起中枢服务。--dry-run 用子进程；生产由外部后台托管更稳，这里给出命令。"""
    env = os.environ.copy()
    env["BRAINHUB_DB"] = str(home / "hub.db")
    env["NO_PROXY"] = "127.0.0.1,localhost," + (host or "")
    cmd = [sys.executable, "-m", "uvicorn", "hub.app:app",
           "--host", host or "127.0.0.1", "--port", str(port), "--workers", "1"]
    log("启动命令：" + " ".join(cmd))
    return subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)


def main():
    ap = argparse.ArgumentParser(description="BrainHub 中枢快速恢复")
    ap.add_argument("--dry-run", action="store_true", help="临时目录演练，不碰生产 DB")
    ap.add_argument("--fresh", action="store_true", help="重建 DB（旧库备份）")
    ap.add_argument("--force", action="store_true", help="覆盖已存在 key（轮换）")
    ap.add_argument("--home", help="中枢数据目录，默认 ~/.brainhub")
    ap.add_argument("--host", help="监听地址，默认自动探测 Tailscale IP")
    ap.add_argument("--port", type=int, default=8766)
    args = ap.parse_args()

    check_deps()

    tmp_root = None
    if args.dry_run:
        tmp_root = tempfile.mkdtemp(prefix="brainhub_restore_")
        home = Path(tmp_root)
        host, port = "127.0.0.1", args.port + 1000
        log(f"[DRY-RUN] 临时目录 {home}，端口 {port}")
    else:
        home = Path(args.home or (Path.home() / ".brainhub"))
        home.mkdir(parents=True, exist_ok=True)
        host = args.host or detect_tailscale_ip() or "127.0.0.1"
        port = args.port
        log(f"目标 home={home}，监听 {host}:{port}")
        if not args.host and not detect_tailscale_ip():
            log("[WARN] 未探测到 Tailscale IP，将绑 127.0.0.1（仅本机可达，对端连不上）")

    proc = None
    try:
        owner_key = ensure_db_and_owner(home, fresh=args.fresh)
        run_gates()
        base = f"http://{host}:{port}"
        if not args.dry_run and not wait_health(base):
            log(f"[WARN] 服务未运行。请先启动：uvicorn hub.app:app --host {host} --port {port}")
            log("启动后重跑本脚本即可（幂等，会跳过已完成步骤）。")
            sys.exit(0)
        if args.dry_run:
            proc = start_service(home, host, port)
            if not wait_health(base):
                log("[FATAL] 临时服务未能启动")
                sys.exit(7)
        if not open_gate(base, owner_key):
            sys.exit(8)
        register_agent(base, owner_key, "peer-mini", "architect", home, force=args.force)
        register_agent(base, owner_key, "test-executor", "executor", home, force=args.force)
        peer_key = load_key(home, "peer-mini")
        ok = verify(base, owner_key, peer_key)
        log("=== 恢复结果 ===")
        log("全链路鉴权/门禁/越权边界：" + ("通过" if ok else "存在异常，请检查上面输出"))
        log(f"直连入口：http://{host}:{port}")
        log("凭据位置：<home>/owner.key、peer-mini.key、test-executor.key（均 0600，勿入仓）")
        if not ok:
            sys.exit(9)
    finally:
        if proc is not None:
            proc.terminate()
            log("[DRY-RUN] 临时服务已停止")
        if tmp_root:
            shutil.rmtree(tmp_root, ignore_errors=True)
            log("[DRY-RUN] 临时目录已清理")


if __name__ == "__main__":
    main()
