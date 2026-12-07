#!/usr/bin/env bash
# Lightweight pre-execution digest gate (architecture S1 clarification 1):
# does NOT alter golang-migrate state management; only refuses to proceed when
# a migration file no longer matches the locked SHA-256 manifest.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
MIG="$HERE/../migrations"
cd "$MIG" || { echo "CHECKSUM_FAIL: cannot enter $MIG"; exit 1; }
if shasum -a 256 -c sha256.manifest.txt; then
    echo "CHECKSUM_OK: all migration files match locked manifest"
    exit 0
else
    echo "CHECKSUM_FAIL: migration digest mismatch -> ABORT before migrate" >&2
    exit 1
fi
