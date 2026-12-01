#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export SKYFORGED_PAYLOAD="$HERE"
export SKYFORGED_APPIMAGE="${APPIMAGE:-}"
exec bash "$HERE/portable-start.sh" "$@"
