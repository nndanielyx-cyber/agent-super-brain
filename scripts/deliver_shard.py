#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shard delivery builder: turn a local shard into a deliverable cloud entry

Chain
  local shard → ① this tool builds a delivery entry (unique name + fingerprint manifest)
  → ② an agent uploads it to the shared delivery layer
  → ③ another side pulls it back → ④ the merger folds it into the shared ledger
  → ⑤ the merger writes a receipt back

Why a delivery layer at all
  Writing the shared ledger directly means several devices racing on one file, and the last
  writer silently wins. A delivery entry is one file per device with a unique name, so no two
  devices ever write the same file; only the merger writes the shared ledger.

Delivery entry naming
  `ledger-shard-<device>-<batch>.md`  (batch format `B-YYYYMMDD-NN`)

Usage
  python3 deliver_shard.py --shard ./my-shard.md --device my-machine --out ./shards
  # produces: ./shards/ledger-shard-<device>-<batch>.md
  #           ./shards/deliveries.json  (local delivery record)
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys

DEFAULT_SHARD_DIR = os.path.join(os.getcwd(), "shards")
DEFAULT_LEDGER = None

COLUMNS = ["行号", "时间戳", "批次号", "去重键", "内容指纹", "动作", "目标", "TASK-ID",
           "执行者", "状态", "结果条目ID", "完成时间", "规则版本", "备注"]
HEADER_CELL = "行号"
HEX12 = re.compile(r"^[0-9a-f]{12}$")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def parse_rows(text):
    """抽出分片里的待合并数据行（跳过表头、分隔行、占位行）。"""
    rows = []
    for lineno, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) != len(COLUMNS):
            continue
        if cells[0] == HEADER_CELL or set(cells[0]) <= set("-: "):
            continue
        if all(c in ("—", "-", "", "空") for c in cells):
            continue
        rows.append((lineno, cells))
    return rows


def valid_row(cells):
    return (HEX12.match(cells[3].strip("`")) and HEX12.match(cells[4].strip("`"))
            and cells[5] in {"读", "新增", "追加", "替换"})


def build_entry(device, batch, rows, source_shard, now):
    """生成投递条目正文。"""
    lines = []
    lines.append(f"# 分片 · 设备 {device} · 批次 {batch}")
    lines.append("")
    lines.append(f"> delivered at: {now}")
    lines.append(f"> source shard: `{os.path.basename(source_shard)}`")
    lines.append(f"> pending rows: {len(rows)}")
    lines.append("> Merge contract: idempotent · append-only · replayable · auditable · conflicts reported, never auto-merged · merge on delivery, not on a timer.")
    lines.append("> **This entry is a delivery artifact, not the authoritative ledger**; only the merger writes the shared ledger.")
    lines.append("")
    lines.append("## Fingerprint manifest")
    lines.append("")
    lines.append("| line | dedup key | content fingerprint | instance key |")
    lines.append("| --- | --- | --- | --- |")
    for _, c in rows:
        # 实例键用 / 分隔展示：竖线会撑破 markdown 表格的列
        lines.append(f"| {c[0]} | {c[3]} | {c[4]} | {c[5]} / {c[6]} / {c[3].strip('`')} |")
    lines.append("")
    lines.append("## Pending rows")
    lines.append("")
    lines.append("| " + " | ".join(COLUMNS) + " |")
    lines.append("| " + " | ".join(["---"] * len(COLUMNS)) + " |")
    for _, c in rows:
        lines.append("| " + " | ".join(c) + " |")
    lines.append("")
    lines.append("## Merge receipts")
    lines.append("")
    lines.append("| 批次号 | 合并时间 | 合并行号区间 | 执行者 | 备注 |")
    lines.append("| --- | --- | --- | --- | --- |")
    lines.append("| — | — | — | — | 空：尚无合并记录 |")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="设备分片投递器（生成交付层投递条目 + 本地投递记录）")
    ap.add_argument("--shard", required=True, help="本机分片文件")
    ap.add_argument("--device", default=None, help="设备标识（缺省从分片头读）")
    ap.add_argument("--batch", default=None, help="投递批次号（默认 B-<日期>-<序号>）")
    ap.add_argument("--out", default=DEFAULT_SHARD_DIR, help="delivery directory (default ./shards)")
    ap.add_argument("--records", default=None, help="local delivery record (default <out>/deliveries.json)")
    args = ap.parse_args()

    if not os.path.exists(args.shard):
        print(f"[错误] 分片不存在：{args.shard}")
        return 2
    shard = os.path.abspath(args.shard)
    text = read(shard)

    device = args.device
    if not device:
        m = re.search(r"设备标识[：:]\s*(\S+)", text) or re.search(r"^#\s*分片\s*·\s*设备\s*(\S+)", text, re.M)
        device = m.group(1).strip("·* ") if m else os.uname().nodename

    batch = args.batch
    if not batch:
        m = re.search(r"批次号\s*\|\s*(B-\d{8}-\d{2})", text)
        batch = m.group(1) if m else f"B-{datetime.datetime.now().strftime('%Y%m%d')}-01"

    rows = [(ln, c) for ln, c in parse_rows(text) if valid_row(c)]
    if not rows:
        print(f"[delivery] no pending rows in {os.path.basename(shard)}")
        print("            (an empty shard needs no delivery - write the rows first)")
        return 0

    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    os.makedirs(args.out, exist_ok=True)
    fname = f"ledger-shard-{device}-{batch}.md"
    out_path = os.path.join(args.out, fname)
    entry = build_entry(device, batch, rows, shard, now)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(entry)

    # 本地投递记录：S12 用它判断「已投递未合并 / 已合并未回执」
    records_path = os.path.abspath(args.records) if args.records else os.path.join(args.out, "deliveries.json")
    records = []
    if os.path.exists(records_path):
        try:
            records = json.load(open(records_path, encoding="utf-8"))
        except Exception:
            records = []
    # Repeat-batch guard: redelivering the same batch is allowed (idempotent
    # recovery), but changed content must be rejected explicitly — otherwise a
    # changed batch reusing an old number silently overwrites the local record
    # and drifts from what was already uploaded to the delivery layer.
    prior = next((r for r in records if r.get("entry") == fname), None)
    if prior:
        old_fps = set(prior.get("fingerprints") or [])
        new_fps = {c[4].strip("`") for _, c in rows}
        old_keys = set(prior.get("dedup_keys") or [])
        new_keys = {c[3].strip("`") for _, c in rows}
        if old_fps != new_fps or old_keys != new_keys:
            print(f"[refuse] batch {batch} already delivered with different content.")
            print(f"         fingerprints {sorted(old_fps)} -> {sorted(new_fps)}")
            print("         Use a new batch number; redelivery is only allowed when content is unchanged.")
            return 3
    records = [r for r in records if r.get("entry") != fname]
    records.append({
        "entry": fname,
        "device": device,
        "batch": batch,
        "delivered_at": now,
        "source_shard": os.path.basename(shard),
        "rows": len(rows),
        "fingerprints": [c[4].strip("`") for _, c in rows],
        "dedup_keys": [c[3].strip("`") for _, c in rows],
        "media_id": None,          # Agent 上传后回填
        "merged": False,
    })
    with open(records_path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)

    print(f"[delivery] device {device} | batch {batch} | {len(rows)} rows")
    print(f"  delivery entry: {out_path}")
    print(f"  delivery record: {records_path} (fill in media_id after upload)")
    print("  fingerprint manifest:")
    for _, c in rows:
        print(f"    {c[0]}  {c[3]}  {c[4]}")
    print("  Next: upload this entry to the shared delivery layer, then fill the returned media_id into the delivery record.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
