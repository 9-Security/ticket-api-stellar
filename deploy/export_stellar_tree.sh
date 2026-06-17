#!/usr/bin/env bash
# Build a Stellar-only tree under DEST (no Cortex app/, scripts/, or systemd).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-}"

if [[ -z "$DEST" ]]; then
  echo "usage: deploy/export_stellar_tree.sh <dest-dir>" >&2
  exit 1
fi

rm -rf "$DEST"
mkdir -p "$DEST/data" "$DEST/config" "$DEST/deploy/systemd"

copy_file() {
  local rel="$1"
  install -D -m 644 "$SRC/$rel" "$DEST/$rel"
}

copy_exec() {
  local rel="$1"
  install -D -m 755 "$SRC/$rel" "$DEST/$rel"
}

copy_tree() {
  local rel="${1%/}"
  mkdir -p "$DEST/$rel"
  cp -a "$SRC/$rel/." "$DEST/$rel/"
  find "$DEST/$rel" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true
  find "$DEST/$rel" -name '*.pyc' -delete 2>/dev/null || true
}

copy_file .gitignore
copy_file requirements.txt
copy_file data/.gitkeep
copy_file config/stellar_jira_field_map.example.json
copy_file config/stellar_jira_workflow_status_map.json
copy_file config/stellar_resolution_tag_map.json
copy_file config/git_remote.example
copy_file deploy/systemd/ticket-api-stellar-jira.service

copy_tree app/jira
copy_tree app/stellar
copy_tree app/stellar_sync
copy_tree Tools

install -D -m 644 "$SRC/app/__init__.py" "$DEST/app/__init__.py"
install -D -m 644 "$SRC/app/config.py" "$DEST/app/config.py"
install -D -m 644 "$SRC/app/main_stellar.py" "$DEST/app/main.py"
install -D -m 644 "$SRC/app/routers/__init__.py" "$DEST/app/routers/__init__.py"
install -D -m 644 "$SRC/app/routers/stellar_webhook.py" "$DEST/app/routers/stellar_webhook.py"
install -D -m 644 "$SRC/app/sync/__init__.py" "$DEST/app/sync/__init__.py"
install -D -m 644 "$SRC/app/sync/state.py" "$DEST/app/sync/state.py"
install -D -m 644 "$SRC/app/sync/lock.py" "$DEST/app/sync/lock.py"
install -D -m 644 "$SRC/app/sync/case_id.py" "$DEST/app/sync/case_id.py"

for s in \
  poll_stellar_to_jira.py \
  stellar_jira_automation.py \
  stellar_to_jira.py \
  verify_stellar_integration.py \
  query_stellar_case.py \
  query_stellar_case_detail.py \
  jira_stellar_writeback.py
do
  copy_file "scripts/$s"
done

install -D -m 644 "$SRC/env.stellar.example" "$DEST/env.example"
install -D -m 644 "$SRC/README.stellar.md" "$DEST/README.md"
install -D -m 644 "$SRC/docs/MAINTENANCE.stellar.md" "$DEST/docs/MAINTENANCE.md"
install -D -m 755 "$SRC/serve_api_stellar" "$DEST/serve_api"
install -D -m 755 "$SRC/Tools/run-stellar" "$DEST/Tools/run"
install -D -m 755 "$SRC/stellar_jira_automation" "$DEST/stellar_jira_automation"

# Stellar export must not ship full-repo git helper cortex paths
rm -f "$DEST/Tools/run-stellar" 2>/dev/null || true

echo "[export_stellar] wrote $DEST ($(find "$DEST" -type f | wc -l) files)"
echo "[export_stellar] excluded: app/cortex, Cortex sync, darktrace-report, cortex systemd"
