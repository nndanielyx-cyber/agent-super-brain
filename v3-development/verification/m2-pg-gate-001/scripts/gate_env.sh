#!/bin/zsh
# M2 PostgreSQL 14 项实测门禁执行框架
# 契约第十一章（m2-contract-v0.2 @ 6360a3b）唯一清单
set -u
GATE_DIR="${0:A:h:h}"          # verification/m2-pg-gate-001
LOG="$GATE_DIR/logs/run-$(date +%H%M%S).log"
DB=m2gate
APP_ROLE=m2_app
PGPORT=5433   # 本地隔离实例端口，避免与系统冲突

say(){ echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }
run(){ say "CMD: $*"; "$@" >>"$LOG" 2>&1; local rc=$?; say "EXIT: $rc"; return $rc; }
psqlA(){ /opt/homebrew/opt/postgresql@17/bin/psql -h 127.0.0.1 -p $PGPORT -U m2_admin -d "$DB" -v ON_ERROR_STOP=1 "$@"; }
psqlApp(){ /opt/homebrew/opt/postgresql@17/bin/psql -h 127.0.0.1 -p $PGPORT -U "$APP_ROLE" -d "$DB" -v ON_ERROR_STOP=1 "$@"; }
