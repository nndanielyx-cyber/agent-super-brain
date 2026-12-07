#!/usr/bin/env bash
# Verify all 8 migration files against the locked SHA-256 manifest.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/migrations" || exit 1
shasum -a 256 -c sha256.manifest.txt
