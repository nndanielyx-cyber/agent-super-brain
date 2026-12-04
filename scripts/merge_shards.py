"""Multi-device ledger merger (device shards -> shared ledger)

Why a merger instead of pull-merge-push
  The shared store only replaces whole files: there is no merge and no compare-and-swap.
  Writing the shared ledger from several devices means the last writer silently wins, and the
  rows that lost are not even traceable afterwards. So devices deliver their own shard and a
  single merger folds them in.

Merge contract
  1. idempotent   dedupe by instance key (action|target|semantic fingerprint)
  2. append-only  a merge only ever adds rows, it never rewrites existing ones
  3. replayable   re-running the same batch yields the same set of rows
  4. auditable    every merged row records source device, original line, time and batch
  5. conflicts reported, never auto-merged (same instance key, different state)
  6. event-driven  merge when a new shard shows up, not on a full timer sweep

Line numbering
  Line ids belong to the shared ledger, not to any device. The merger re-assigns them
  (continuing after the last row) and keeps the device-local id in the note column.

Usage
  python3 merge_shards.py --ledger ./ledger.md --shard ./my-shard.md           # dry run (default)
  python3 merge_shards.py --ledger ./ledger.md --shard ... --apply            # merge for real
  python3 merge_shards.py --ledger ./ledger.md --shard ... --apply --receipt  # merge + write receipts
  python3 merge_shards.py --ledger ./ledger.md --manifest ./shards/deliveries.json --apply --receipt

Delivery layer
  A shard becomes a delivery entry via `deliver_shard.py` (unique name + fingerprint
  manifest). The merger verifies the manifest against the pending rows before merging and
  rejects the entry when they disagree.
"""

import argparse
import datetime
import fcntl
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LEDGER = os.path.join(BASE, "entries", "shared-ledger.md")

COLUMNS = ["行号", "时间戳", "批次号", "去重键", "内容指纹", "动作", "目标", "TASK-ID",
           "执行者", "状态", "结果条目ID", "完成时间", "规则版本", "备注"]
LEGAL_ACTIONS = {"读", "新增", "追加", "替换"}
LEGAL_STATES = {"已派发", "已认领", "执行中", "已完成", "已失败", "已作废"}
LINEID_RE = re.compile(r"^W-\d{3}$")
BATCH_RE = re.compile(r"^B-\d{8}-\d{2}$")
TASK_RE = re.compile(r"^TASK-\d{8}-[0-9A-Za-z-]+$")
HEX12_RE = re.compile(r"^[0-9a-f]{12}$")
ID_RE = re.compile(r"^\d{8}-\d{3}$")

HEADER_CELL = "行号"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def parse_table(text):
    """从 markdown 中抽出 13 列台账行，返回 [(lineno, cells)]。跳过表头、分隔行与占位行。"""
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
            continue          # 占位行：分片为空时用
        rows.append((lineno, cells))
    return rows


def shard_device_of(text, fallback):
    """分片头里取来源设备：兼容「# 分片 · 设备 X」与「设备标识：X」两种写法。"""
    m = re.search(r"^#\s*分片\s*·\s*设备\s*(\S+)", text, re.M)
    if m:
        return m.group(1)
    m = re.search(r"设备标识[：:]\s*(\S+)", text)
    if m:
        return m.group(1).strip("·* ")
    return fallback


def instance_key(cells):
    """实例键 = 动作|目标|语义指纹（台账主键）。

    注意第二段是**目标**列（目标文件名），不是「结果条目ID」列——实例键标识的是
    「对哪个目标做了什么」，结果条目ID 只是任务产出编号，认领与合并都发生在目标上。
    """
    return "|".join([cells[5], cells[6], cells[3].strip("`")])


def dedup_key(cells):
    return cells[3].strip("`")


def validate(cells, where):
    """结构校验，返回问题列表。"""
    errs = []
    if not LINEID_RE.match(cells[0]):
        errs.append(f"{where} 行号格式非法：{cells[0]}")
    if not BATCH_RE.match(cells[2]):
        errs.append(f"{where} 批次号格式非法：{cells[2]}")
    if not HEX12_RE.match(cells[3].strip("`")):
        errs.append(f"{where} 去重键不是 12 位十六进制：{cells[3]}")
    if not HEX12_RE.match(cells[4].strip("`")):
        errs.append(f"{where} 内容指纹不是 12 位十六进制：{cells[4]}")
    if cells[5] not in LEGAL_ACTIONS:
        errs.append(f"{where} 动作非法：{cells[5]}")
    if not TASK_RE.match(cells[7]):
        errs.append(f"{where} TASK-ID 格式非法：{cells[7]}")
    if cells[9] not in LEGAL_STATES:
        errs.append(f"{where} 状态非法：{cells[9]}")
    # 结果条目ID：允许三种形式——业务条目 ID / 交付物文件名 / 空（须备注说明）
    # 空值是合法场景：登记「生成投递条目并上传」这类动作时，结果条目就是投递条目本身，
    # 而它的 media_id 要等上传完成才知道（由投递记录回填），当时只能留空。
    if cells[10]:
        if not (ID_RE.match(cells[10]) or cells[10].endswith(".md")):
            errs.append(f"{where} 结果条目ID 格式非法：{cells[10]}")
    elif not cells[13].strip():
        errs.append(f"{where} 结果条目ID 留空但备注也为空 → 无法追溯")
    # 完成时间：接受纯日期或完整 ISO 时间戳（设备侧常写完整时间）
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}([+-]\d{2}:\d{2})?)?", cells[11]):
        errs.append(f"{where} 完成时间格式非法：{cells[11]}")
    return errs


def last_line_no(rows):
    nums = [int(c[0].split("-")[1]) for _, c in rows if LINEID_RE.match(c[0])]
    return max(nums) if nums else 0


def merge(shard_paths, ledger_path, device, batch, apply_changes, receipt=False, records_path=None):
    """Concurrency-safe wrapper: serialize read-modify-write-receipt on the ledger.

    Without a lock, two processes read the same next_no and both write the same
    line id. The shared store has no CAS, so the local merger must lock.
    """
    lock_fh = open(ledger_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        return _merge_locked(shard_paths, ledger_path, device, batch,
                             apply_changes, receipt, records_path)
    finally:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        lock_fh.close()


def _merge_locked(shard_paths, ledger_path, device, batch, apply_changes, receipt=False, records_path=None):
    ledger_text = read(ledger_path)
    ledger_rows = parse_table(ledger_text)
    ledger_keys = {}
    for _, cells in ledger_rows:
        ledger_keys[instance_key(cells)] = cells

    next_no = last_line_no(ledger_rows) + 1
    added, duplicated, conflicts, invalid = [], [], [], []
    seen_in_shards = {}
    shard_meta = []          # (路径, 设备, 该分片被并入的行号区间)

    for shard in shard_paths:
        if not os.path.exists(shard):
            invalid.append(f"分片不存在：{shard}")
            continue
        text = read(shard)
        # 分片头部可声明来源设备
        shard_device = shard_device_of(text, device)
        rows = parse_table(text)
        if not rows:
            invalid.append(f"分片无可用数据行：{shard}")
            continue
        # 投递条目自带指纹清单：先核对，防「条目被改过还照合」
        fp_mismatch = verify_fingerprint_manifest(text, rows)
        if fp_mismatch:
            invalid += [f"{os.path.basename(shard)}: {m}" for m in fp_mismatch]
        start_no = next_no
        for lineno, cells in rows:
            where = f"{os.path.basename(shard)}:{lineno}"
            errs = validate(cells, where)
            if errs:
                invalid += errs
                continue
            key = instance_key(cells)
            if key in seen_in_shards:
                prior = seen_in_shards[key]
                if prior[9] != cells[9]:
                    conflicts.append(f"{where} 与 {prior[0]} 同实例键但状态不同（{prior[9]} vs {cells[9]}）→ 并发认领，需人工裁决")
                else:
                    duplicated.append(f"{where} 与 {prior[0]} 同实例键同状态 → 分片内重复，保留先出现者")
                continue
            seen_in_shards[key] = (where, cells)
            if key in ledger_keys:
                if ledger_keys[key][9] != cells[9]:
                    conflicts.append(f"{where} 与主台账 {ledger_keys[key][0]} 同实例键但状态不同（{ledger_keys[key][9]} vs {cells[9]}）→ 并发认领，需人工裁决")
                else:
                    duplicated.append(f"{where} 主台账已有同实例键行 → 幂等跳过")
                continue
            added.append((shard, shard_device, lineno, cells))
        # 行号区间在下面生成新行时才确定，这里先占位
        shard_meta.append([shard, shard_device, None, None])

    stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    lines = []
    ranges = {}          # (shard, device) -> [首个 W-NNN, 末个 W-NNN]
    for shard, shard_device, lineno, cells in added:
        new_cells = list(cells)
        new_cells[0] = f"W-{next_no:03d}"
        # 完成时间归一为日期（设备侧可能写完整时间戳；原始值可在投递条目里查）
        if "T" in new_cells[11]:
            new_cells[11] = new_cells[11].split("T")[0]
        note = cells[13].strip()
        src = f"来源设备 {shard_device} / 原行号 {cells[0]} / 投递 {stamp} / 合并批次 {batch}"
        new_cells[13] = (note + " ｜ " + src) if note else src
        lines.append("| " + " | ".join(new_cells) + " |")
        key = (shard, shard_device)
        if key not in ranges:
            ranges[key] = [next_no, next_no]
        else:
            ranges[key][1] = next_no
        next_no += 1
    for meta_row in shard_meta:
        key = (meta_row[0], meta_row[1])
        if key in ranges:
            meta_row[2], meta_row[3] = ranges[key][0], ranges[key][1]

    report = {
        "ledger": ledger_path,
        "shards": [os.path.basename(s) for s in shard_paths],
        "batch": batch,
        "added": len(added),
        "duplicated": len(duplicated),
        "conflicts": conflicts,
        "invalid": invalid,
        "lines": lines,
    }

    if apply_changes and lines and not conflicts and not invalid:
        with open(ledger_path, "a", encoding="utf-8") as f:
            if not ledger_text.endswith("\n"):
                f.write("\n")
            f.write("\n".join(lines) + "\n")
        report["written"] = True
    else:
        report["written"] = False

    if receipt and report["written"]:
        report["receipts"] = write_receipts(shard_meta, batch, stamp, records_path)
    elif receipt and conflicts:
        # 冲突也要回话：一行都没合并，但设备有权知道「为什么没合上」
        note = "；".join(c.split("→")[-1].strip() for c in conflicts[:3])
        report["receipts"] = write_receipts(shard_meta, batch, stamp, records_path,
                                            conflict_note=note)
        report["conflict_receipt"] = True
    # Receipt repair: heal the "ledger has the row but the record is still not
    # marked merged" state (typically a receipt write failed after the append).
    # Only under --apply; dry runs must stay read-only.
    if receipt and apply_changes:
        report["receipt_repair"] = repair_pending_receipts(ledger_path, ledger_rows,
                                                           records_path)
    return report


def verify_fingerprint_manifest(text, rows):
    """投递条目若带「指纹清单」，必须与「待合并行」一致，否则拒收。"""
    lines = text.split("\n")
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == "## 指纹清单")
    except StopIteration:
        return []
    manifest = {}
    for l in lines[start:]:
        s = l.strip()
        if s.startswith("## ") and s != "## 指纹清单":
            break
        if not s.startswith("|") or set(s.replace("|", "").strip()) <= set("-: "):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) != 4 or cells[0] == "行号":
            continue
        manifest[cells[0]] = (cells[2].strip("`"), cells[1].strip("`"))
    if not manifest:
        return []
    problems = []
    for _, c in rows:
        want = manifest.get(c[0])
        if not want:
            problems.append(f"指纹清单缺少行 {c[0]}")
            continue
        if want[0] != c[4].strip("`") or want[1] != c[3].strip("`"):
            problems.append(f"行 {c[0]} 指纹与清单不符（清单 {want[1]}/{want[0]}）")
    return problems


def repair_pending_receipts(ledger_path, ledger_rows, records_path):
    """Heal entries whose rows are in the ledger but whose receipts/records are
    still marked unmerged. Map ledger rows back by fingerprint (or dedup key),
    write the missing receipt and mark the record merged. No records path = skip.
    """
    if not records_path or not os.path.exists(records_path):
        return 0
    try:
        records = json.load(open(records_path, encoding="utf-8"))
    except Exception:
        return 0
    fp_to_no, key_to_no = {}, {}
    for _, cells in ledger_rows:
        n = int(cells[0].split("-")[1]) if cells[0].startswith("W-") else 0
        fp_to_no.setdefault(cells[4].strip("`"), []).append(n)
        key_to_no.setdefault(cells[3].strip("`"), []).append(n)
    repaired = 0
    stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    for r in records:
        if r.get("merged"):
            continue
        # A conflict-pending or resolved record is intentionally unmerged; the
        # same fingerprint in the ledger belongs to the other side, not to this
        # entry. Never "repair" it into merged.
        if r.get("conflict_receipted") or r.get("resolved"):
            continue
        fps = r.get("fingerprints") or []
        keys = r.get("dedup_keys") or []
        nums = ([n for fp in fps for n in fp_to_no.get(fp, [])] if fps
                else [n for k in keys for n in key_to_no.get(k, [])])
        if not nums:
            continue
        shard = os.path.join(os.path.dirname(records_path), r["entry"])
        if not os.path.exists(shard):
            continue
        if "幂等合并回执" in read(shard):
            r["merged"] = True
            continue
        sm = [(shard, r.get("device", "unknown"), min(nums), max(nums))]
        write_receipts(sm, r.get("batch", "unknown"), stamp, None)
        r["merged"] = True
        r["merged_batch"] = r.get("batch")
        r["merged_at"] = stamp
        r["receipt_repaired"] = True
        repaired += 1
    if repaired:
        with open(records_path, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
    return repaired


def write_receipts(shard_meta, batch, stamp, records_path, conflict_note=None):
    """回写合并标记（只追加，不删原行）并更新投递记录。

    插入位置：「## 合并标记」小节里，表头与分隔行之后、占位行之前。
    conflict_note 非空时写的是**冲突回执**：一行都没合并时也要给设备回话，
    否则投递方投完只知道自己没被合上，却不知道是「被跳过」还是「系统坏了」。
    """
    receipts = []
    for shard, device, start, end in shard_meta:
        if start is None and not conflict_note:
            continue          # 这一片没有新增行，且不是冲突回执 → 无需写
        text = read(shard)
        lines = text.split("\n")
        if conflict_note:
            receipt_line = f"| {batch} | {stamp} | not merged | merger | conflict pending decision: {conflict_note} |"
        else:
            receipt_line = f"| {batch} | {stamp} | W-{start:03d}–W-{end:03d} | merger | idempotent merge receipt |"
        out, state = [], "head"      # head → table → done
        seen_sep = False
        for l in lines:
            s = l.strip()
            if s.startswith("## 合并标记") or s.startswith("## Merge receipts"):
                out.append(l)
                state = "table"
                continue
            if state == "table":
                if not seen_sep:
                    out.append(l)
                    if s.startswith("|") and set(s.replace("|", "").strip()) <= set("-: "):
                        seen_sep = True        # 分隔行已过，下一行才是数据行
                    continue
                if s.startswith("|"):
                    # 回执行必须落在「分隔行之后、数据行之前」，否则表格渲染错位
                    out.append(receipt_line)
                    out.append(l)
                    state = "done"
                    continue
                out.append(l)                    # 空行 / 说明行：原样保留，继续找数据行
                continue
            out.append(l)
        if state != "done":
            # The entry has no "## Merge receipts" section (a device may deliver only
            # the pending rows and the fingerprint manifest):
            # 补一个完整段（标题 + 表头 + 分隔行 + 回执行），否则回执行裸挂在文末、
            # markdown 渲染不出表格，看着像一行乱码而不是回执。
            while out and not out[-1].strip():
                out.pop()
            out += ["", "## Merge receipts", "",
                    "| batch | merged at | row range | by | note |",
                    "| --- | --- | --- | --- | --- |",
                    receipt_line, ""]
        with open(shard, "w", encoding="utf-8") as f:
            f.write("\n".join(out))
        rows_label = "not merged" if start is None else f"W-{start:03d}–W-{end:03d}"
        receipts.append({"shard": os.path.basename(shard), "rows": rows_label})
    if records_path and os.path.exists(records_path):
        try:
            records = json.load(open(records_path, encoding="utf-8"))
        except Exception:
            records = []
        names = {os.path.basename(s) for s, _, _, _ in shard_meta}
        for r in records:
            if r.get("entry") in names:
                if conflict_note:
                    # a conflict receipt is not a merge: nothing reached the ledger
                    r["conflict_receipted"] = True
                    r["conflict_note"] = conflict_note
                    r["merged"] = False
                else:
                    r["merged"] = True
                    r["merged_batch"] = batch
                    r["merged_at"] = stamp
        with open(records_path, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
    return receipts


def main():
    ap = argparse.ArgumentParser(description="跨设备台账合并器（幂等 · 只追加 · 冲突显式）")
    ap.add_argument("--shard", action="append", help="设备分片文件，可重复（与 --manifest 二选一或并用）")
    ap.add_argument("--ledger", default=DEFAULT_LEDGER, help="云端主台账（默认 007 台账）")
    ap.add_argument("--device", default=os.uname().nodename, help="来源设备标识（分片头未声明时用）")
    ap.add_argument("--batch", default=None, help="合并批次号（默认 B-<日期>-<序号>）")
    ap.add_argument("--apply", action="store_true", help="真写入；缺省只预演")
    ap.add_argument("--receipt", action="store_true", help="write the merge receipt back into the entry and update the delivery record")
    ap.add_argument("--manifest", default=None, help="投递记录 JSON（deliveries.json），按其中的条目批量合并")
    args = ap.parse_args()

    batch = args.batch or f"B-{datetime.datetime.now().strftime('%Y%m%d')}-01"
    ledger = os.path.abspath(args.ledger)
    if not os.path.exists(ledger):
        print(f"[错误] 主台账不存在：{ledger}")
        return 2

    shard_paths = [os.path.abspath(s) for s in args.shard] if args.shard else []
    records_path = None
    if args.manifest:
        records_path = os.path.abspath(args.manifest)
        if not os.path.exists(records_path):
            print(f"[错误] 投递记录不存在：{records_path}")
            return 2
        records = json.load(open(records_path, encoding="utf-8"))
        base_dir = os.path.dirname(records_path)
        skipped = 0
        for r in records:
            if r.get("merged"):
                continue          # already merged: idempotent skip
            if r.get("resolved"):
                # a decided conflict is not re-reported; the decision is already on record
                skipped += 1
                continue
            if r.get("conflict_receipted"):
                # already answered with a conflict receipt; wait for a human decision
                skipped += 1
                continue
            if r.get("conflict_receipted"):
                # 已回过「冲突待裁决」的条目不再重复回话，等人工裁决
                skipped += 1
                continue
            path = os.path.join(base_dir, r["entry"])
            if not os.path.exists(path):
                print(f"[错误] 投递条目缺失：{path}")
                return 2
            shard_paths.append(path)
    if not shard_paths:
        if args.manifest:
            print("[合并器] 投递清单里的条目均已合并或已裁决，本次新增 0 行（幂等）")
            return 0
        print("[错误] 未指定分片：给 --shard 或 --manifest")
        return 2

    rep = merge(shard_paths, ledger, args.device, batch, args.apply,
                receipt=args.receipt, records_path=records_path)

    print(f"[合并器] 台账 {os.path.basename(rep['ledger'])}｜批次 {rep['batch']}｜分片 {', '.join(rep['shards'])}")
    print(f"  新增 {rep['added']} 行｜重复 {rep['duplicated']} 行｜冲突 {len(rep['conflicts'])} 处｜非法 {len(rep['invalid'])} 处")
    if rep["lines"] and not rep["written"]:
        print("  预演将追加（加 --apply 才写入）：")
        for line in rep["lines"]:
            print("    " + line)
    if rep["written"]:
        print(f"  ✅ 已写入主台账 {rep['added']} 行（行号接续、只追加）")
    for r in rep.get("receipts", []):
        label = "冲突回执" if rep.get("conflict_receipt") else "回执"
        print(f"  🧾 {label}：{r['shard']} → {r['rows']}")
    for c in rep["conflicts"]:
        print(f"  ⚠ 冲突：{c}")
    for e in rep["invalid"]:
        print(f"  ✗ 非法：{e}")
    if rep["conflicts"] or rep["invalid"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
