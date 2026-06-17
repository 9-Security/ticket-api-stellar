#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -r requirements.txt
if [[ ! -f .env ]]; then
  cp env.example .env
  echo "Created .env from env.example — edit DARKTRACE_* tokens before running."
fi
echo "Setup complete. Next: edit .env then ./run.sh verify"
