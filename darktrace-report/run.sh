#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python3"
if [[ ! -x "$PY" ]]; then
  echo "Run: bash setup.sh" >&2
  exit 1
fi
cmd="${1:-help}"
shift || true
case "$cmd" in
  help|-h|--help)
    cat <<'EOF'
darktrace-report — 地端 Darktrace 月報工具

用法:
  ./run.sh setup          # 建立 venv、安裝依賴
  ./run.sh verify         # 測試 API 連線
  ./run.sh monthly --start YYYY-MM-DD --end YYYY-MM-DD
  ./run.sh monthly --date YYYY-MM-DD

環境變數見 env.example（複製為 .env）。
EOF
    ;;
  setup)
    bash "$ROOT/setup.sh"
    ;;
  verify)
    exec "$PY" "$ROOT/scripts/verify_connection.py" "$@"
    ;;
  monthly|report)
    exec "$PY" "$ROOT/scripts/generate_monthly_report.py" "$@"
    ;;
  *)
    echo "Unknown command: $cmd" >&2
    exit 1
    ;;
esac
