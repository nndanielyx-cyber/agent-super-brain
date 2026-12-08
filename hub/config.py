# -*- coding: utf-8 -*-
"""W-001 hub 配置（白名单内，仅环境变量读取与常量）。"""
import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent.parent

# 数据库文件：默认放系统临时目录下（每次启动可覆盖），生产由 BRAINHUB_DB 指定
DB_PATH = os.environ.get("BRAINHUB_DB") or str(
    Path(os.environ.get("BRAINHUB_TMP", os.environ.get("TEMP", "/tmp"))) / "brainhub_hub.db"
)

# W-002：artifact 落盘目录（api-surface §5 artifacts.path；平台无关 pathlib）
ARTIFACTS_DIR = Path(os.environ.get("BRAINHUB_ARTIFACTS_DIR") or
                     (Path(os.environ.get("BRAINHUB_TMP", os.environ.get("TEMP", "/tmp")))
                      / "brainhub_artifacts"))
# W-007（A39）：artifact 大小上限，默认 50MB，可配置
ARTIFACTS_MAX_BYTES = int(os.environ.get("BRAINHUB_ARTIFACTS_MAX_MB", "50")) * 1024 * 1024

# SQLite 并发参数（c008 判据：WAL + busy_timeout>0，uvicorn 单 worker 起步）
SQLITE_BUSY_TIMEOUT_MS = int(os.environ.get("BRAINHUB_BUSY_TIMEOUT_MS", "5000"))
SQLITE_TIMEOUT_S = SQLITE_BUSY_TIMEOUT_MS / 1000.0

# owner 自旋 rotate 宽限（delta2 §2.4，待裁定 #10 默认采纳：5 分钟）
OWNER_ROTATE_GRACE_S = int(os.environ.get("BRAINHUB_OWNER_GRACE_S", "300"))

# c013 同窗：presence 在线 TTL（秒）+ SSE 单次流最长保持（秒，防连接泄漏）
PRESENCE_TTL_S = int(os.environ.get("BRAINHUB_PRESENCE_TTL_S", "30"))
SSE_HOLD_S = int(os.environ.get("BRAINHUB_SSE_HOLD_S", "120"))

# 错误码枚举（c008 P1：403/409 带 code，保留可排障信息、不泄露资源 ID）
ERR_UNAUTHORIZED = "UNAUTHORIZED"
ERR_FORBIDDEN_ROLE = "FORBIDDEN_ROLE"
ERR_ROLE_NOT_GRANTED = "ROLE_NOT_GRANTED"          # roleless 零权限（delta2 §2.3）
ERR_FORBIDDEN_NOT_FOUND_MASKED = "FORBIDDEN_NOT_FOUND_MASKED"
ERR_ROLE_NOT_CLIENT_SETTABLE = "ROLE_NOT_CLIENT_SETTABLE"
ERR_GATE_LOCKED = "GATE_LOCKED"
ERR_INVALID_TRANSITION = "INVALID_TRANSITION"
ERR_VALIDATION = "VALIDATION"
# W-002 错误码（c003 §2.3 / c002 §2.5 / workbuddy-mcp-tools-v0 §6）
ERR_EVIDENCE_HASH_MISMATCH = "EVIDENCE_HASH_MISMATCH"
ERR_ARTIFACT_NOT_OWNED = "ARTIFACT_NOT_OWNED"
ERR_KEY_REVOKED = "KEY_REVOKED"                    # revoke 后旧 key → 401 KEY_REVOKED（c002 §2.5）
ERR_FORBIDDEN_TYPE = "FORBIDDEN_TYPE"

# 角色封闭集（grant-role 可授予的角色；roleless=NULL 不可直接授予 owner）
GRANTABLE_ROLES = ("architect", "executor")

# gate_state 判据列（delta2 §1.2）：release 由服务端计算，不接受客户端写
GATE_KEYS = ("g1", "g2", "g3", "g4", "g5")
# release 翻转规则：G1–G4 全 pass 即 release=1（G5 可随 B 类验收补齐，c008 放行规则）
GATE_RELEASE_REQUIRED = ("g1", "g2", "g3", "g4")

# Message.status 收敛枚举（delta2 §3：pending→acked→archived，delivered 删除）
MESSAGE_STATUSES = ("pending", "acked", "archived")
