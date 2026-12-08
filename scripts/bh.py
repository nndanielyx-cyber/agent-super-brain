# -*- coding: utf-8 -*-
"""bh · BrainHub 架构端最小 CLI（W-007 B19/B20，零依赖单文件）。

- 读 ~/.brainhub/.env（BRAINHUB_URL / BRAINHUB_OWNER_KEY）
- 读 ~/.brainhub/architect-deepseek.env（BRAINHUB_ARCHITECT_KEY）
- 命令：review / verdict / decision / inbox；全局 --json 输出原始 JSON
- Mac/Windows 同跑：仅 pathlib + urllib + json + argparse；非常驻
"""
import argparse
import base64
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path.home()
BH_DIR = HOME / ".brainhub"


def _env(path: Path) -> dict:
    """极简 .env 解析：KEY=VALUE 行，忽略空行/注释。"""
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _config() -> dict:
    e = _env(BH_DIR / ".env")
    url = e.get("BRAINHUB_URL", "http://127.0.0.1:8765")
    owner = e.get("BRAINHUB_OWNER_KEY", "")
    arch = _env(BH_DIR / "architect-deepseek.env").get("BRAINHUB_ARCHITECT_KEY", "")
    return {"url": url.rstrip("/"), "owner": owner, "architect": arch}


def _call(cfg: dict, method: str, path: str, role: str, body=None):
    key = cfg[role]
    if not key:
        raise RuntimeError(f"缺 {role} key：检查 ~/.brainhub 下对应 .env")
    headers = {"X-Agent-ID": "owner" if role == "owner" else "architect-deepseek",
               "X-Agent-Key": key, "Content-Type": "application/json"}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(cfg["url"] + path, data=data, headers=headers, method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        raw = resp.read().decode("utf-8")
        return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as ex:
        raw = ex.read().decode("utf-8")
        try:
            return ex.code, json.loads(raw)
        except Exception:
            return ex.code, {"error": raw}


def _human(obj) -> str:
    """可读摘要（B19：result + evidence 等级）。"""
    lines = []
    if isinstance(obj, dict):
        task = obj.get("task") or {}
        if task:
            lines.append(f"任务 {task.get('id')} [{task.get('state')}] cycle={task.get('cycle')}")
            if task.get("result"):
                lines.append(f"result: {task['result']}")
        for m in obj.get("timeline", []):
            ev = m.get("evidence", [])
            if ev:
                grades = ",".join(f"{x.get('kind')}:{'verified' if x.get('verified') else 'unverified'}"
                                  for x in ev)
                lines.append(f"  #{m['id']} {m['type']} evidence[{grades}]")
        if obj.get("messages") is not None:
            for m in obj["messages"]:
                lines.append(f"#{m['id']} {m['type']} {m.get('correlation_id')}")
        if "artifact_id" in obj:
            lines.append(f"artifact {obj['artifact_id']} sha256={obj.get('sha256')} "
                         f"dedup={obj.get('deduplicated')}")
        if "message_id" in obj:
            lines.append(f"message_id={obj['message_id']} "
                         f"{obj.get('verdict') or obj.get('decision') or ''}".rstrip())
        if not lines:
            lines.append(json.dumps(obj, ensure_ascii=False)[:500])
    return "\n".join(lines)


def cmd_review(cfg, args):
    st, obj = _call(cfg, "GET", f"/v0/tasks/{args.task_id}", "architect")
    return st, obj


def _evidence_from_file(path: str) -> list:
    """读文件内容算 sha256，作为 evidence（inline + hash 一致）。"""
    p = Path(path)
    raw = p.read_bytes()
    return [{"kind": "file", "label": p.name,
             "inline": raw.decode("utf-8", errors="replace"),
             "hash": "sha256:" + hashlib.sha256(raw).hexdigest()}]


def cmd_verdict(cfg, args):
    body = {"verdict": "PASS" if args.pass_ else "FAIL",
            "comment": args.comment or ""}
    if args.evidence_file:
        body["evidence"] = _evidence_from_file(args.evidence_file)
    elif args.comment:
        # 无文件时用 comment 作 inline 证据（满足 ≥1 evidence）
        body["evidence"] = [{"kind": "log", "label": "review comment",
                             "inline": args.comment}]
    else:
        body["evidence"] = [{"kind": "log", "label": "review", "inline": "ok"}]
    return _call(cfg, "POST", f"/v0/tasks/{args.task_id}/verdict", "architect", body)


def cmd_decision(cfg, args):
    decision = "approve" if args.approve else ("reject" if args.reject else "reopen")
    body = {"decision": decision, "comment": args.comment or ""}
    return _call(cfg, "POST", f"/v0/tasks/{args.task_id}/decision", "owner", body)


def cmd_inbox(cfg, args):
    st, obj = _call(cfg, "GET", "/v0/messages?unread_only=true&limit=200", "architect")
    if isinstance(obj, dict) and isinstance(obj.get("messages"), list):
        obj["messages"] = [m for m in obj["messages"]
                           if m.get("type") == "review.request"
                           and m.get("status") == "pending"]
    return st, obj


def main() -> int:
    p = argparse.ArgumentParser(prog="bh", description="BrainHub architect CLI")
    p.add_argument("--json", action="store_true", help="输出原始 JSON")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("review", help="拉任务 + result + evidence 等级")
    r.add_argument("task_id")
    v = sub.add_parser("verdict", help="提交审查结论")
    v.add_argument("task_id")
    v.add_argument("--pass", dest="pass_", action="store_true")
    v.add_argument("--fail", dest="pass_", action="store_false")
    v.set_defaults(pass_=True)
    v.add_argument("--comment", default="")
    v.add_argument("--evidence-file")
    d = sub.add_parser("decision", help="owner 终裁")
    d.add_argument("task_id")
    g = d.add_mutually_exclusive_group(required=True)
    g.add_argument("--approve", action="store_true")
    g.add_argument("--reject", action="store_true")
    g.add_argument("--reopen", action="store_true")
    d.add_argument("--comment", default="")
    sub.add_parser("inbox", help="未 ack 的 review.request（auto_ack=false，按 id 去重）")

    args = p.parse_args()
    cfg = _config()
    handlers = {"review": cmd_review, "verdict": cmd_verdict,
                "decision": cmd_decision, "inbox": cmd_inbox}
    try:
        st, obj = handlers[args.cmd](cfg, args)
    except Exception as ex:
        print(f"bh error: {ex}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(obj, ensure_ascii=False) if obj is not None else "{}")
    else:
        print(_human(obj))
    return 0 if 200 <= st < 300 else 1


if __name__ == "__main__":
    sys.exit(main())
