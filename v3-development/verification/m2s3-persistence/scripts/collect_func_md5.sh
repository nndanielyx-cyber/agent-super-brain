#!/usr/bin/env bash
# H-S3-002 closure rerun: live function prosrc md5 collection with a full
# command + exit-code trail. Independent APPEND-ONLY evidence; the original
# evidence/21-live-func-md5.txt is NEVER modified or overwritten.
# Instance: 127.0.0.1:5437 (S3 dedicated). 5433/5435 are never contacted.
set -u
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/postgresql@17/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EVID="$ROOT/evidence"
PGH=127.0.0.1 PGP=5437 DB=m2s3 ROLE=m2_admin
OUT="$EVID/21-live-func-md5-rerun.log"
CMD="SELECT proname||'|'||md5(prosrc) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='m2' AND proname IN ('create_task_tx','orphan_cleanup_decision','write_task_event') ORDER BY proname"

: > "$OUT"
emit() { echo "$@" | tee -a "$OUT"; }

emit "=== H-S3-002 RERUN: live function prosrc md5 collection ==="
emit "RUN_AT=$(date '+%Y-%m-%d %H:%M:%S %z')"
emit "PSQL_VERSION=$(psql --version)"
emit "INSTANCE=127.0.0.1:5437 (S3 dedicated; 5433/5435 NOT touched)"
emit "DATABASE=$DB ROLE=$ROLE"
emit "=== COLLECT CMD (raw, executed below) ==="
emit "$CMD"

TMPD=$(mktemp -d)
psql -h "$PGH" -p "$PGP" -U "$ROLE" -d "$DB" -v ON_ERROR_STOP=1 -Atc "$CMD" > "$TMPD/live.md5" 2>"$TMPD/live.err"
rc=$?
emit "COLLECT_RC=$rc"
emit "=== COLLECT OUTPUT (3 rows) ==="
emit "$(cat "$TMPD/live.md5")"
[ -s "$TMPD/live.err" ] && emit "COLLECT_STDERR=$(cat "$TMPD/live.err")"

# PARITY A: rerun values vs original 21-live-func-md5.txt (byte-identical 3 rows).
emit "=== PARITY A: rerun vs original 21-live-func-md5.txt ==="
emit "CMD=diff -u original_21 rerun_output"
diff -u "$EVID/21-live-func-md5.txt" "$TMPD/live.md5" > "$TMPD/diffA" 2>&1
drc=$?
emit "DIFF_A_RC=$drc DIFF_A_LINES=$(wc -l < "$TMPD/diffA" | tr -d ' ')"
[ -s "$TMPD/diffA" ] && emit "$(cat "$TMPD/diffA")"

# PARITY B: rerun values vs S2 leader-recheck baseline (byte-identical 3 rows).
emit "=== PARITY B: rerun vs S2 leader-recheck live-func-md5 ==="
emit "CMD=git show 1b5044c:.../leader-recheck/live-func-md5.txt | diff -u - rerun_output"
git -C "$ROOT" show 1b5044c:v3-development/verification/m2s2-permissions/evidence/codex-independent-verify-a445de7/leader-recheck/live-func-md5.txt > "$TMPD/s2.md5" 2>/dev/null
diff -u "$TMPD/s2.md5" "$TMPD/live.md5" > "$TMPD/diffB" 2>&1
drc2=$?
emit "DIFF_B_RC=$drc2 DIFF_B_LINES=$(wc -l < "$TMPD/diffB" | tr -d ' ')"
[ -s "$TMPD/diffB" ] && emit "$(cat "$TMPD/diffB")"

# Original file integrity (must stay unchanged).
emit "=== ORIGINAL 21 INTEGRITY (must be unchanged) ==="
o21=$(shasum -a256 "$EVID/21-live-func-md5.txt" | cut -d' ' -f1)
emit "ORIG21_SHA256=$o21"
emit "EXPECTED_ORIG21_SHA256=efe010e1bfe13303d4a753d60ce80746cf1d101d70e9141139f6a17e7f33020a"
[ "$o21" = "efe010e1bfe13303d4a753d60ce80746cf1d101d70e9141139f6a17e7f33020a" ] && emit "ORIG21_UNCHANGED=true" || emit "ORIG21_UNCHANGED=false"

emit "=== RERUN RESULT ==="
if [ "$rc" -eq 0 ] && [ "$drc" -eq 0 ] && [ "$drc2" -eq 0 ] && [ "$o21" = "efe010e1bfe13303d4a753d60ce80746cf1d101d70e9141139f6a17e7f33020a" ]; then
  emit "H_S3_002_RERUN_RESULT=PASS"
else
  emit "H_S3_002_RERUN_RESULT=FAIL"
fi
rm -rf "$TMPD"
if [ "$rc" -ne 0 ] || [ "$drc" -ne 0 ] || [ "$drc2" -ne 0 ] || [ "$o21" != "efe010e1bfe13303d4a753d60ce80746cf1d101d70e9141139f6a17e7f33020a" ]; then exit 1; fi
exit 0
