#!/usr/bin/env bash
# Build standalone Stellar→Jira repo tree (no Cortex). Default DEST: <repo>/stellar-jira
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-$SRC/stellar-jira}"

rm -rf "$DEST"
mkdir -p "$DEST/data" "$DEST/config" "$DEST/deploy/systemd" "$DEST/docs" "$DEST/tests"

copy_file() {
  install -D -m 644 "$SRC/$1" "$DEST/$1"
}

copy_tree() {
  local rel="${1%/}"
  mkdir -p "$DEST/$rel"
  cp -a "$SRC/$rel/." "$DEST/$rel/"
  find "$DEST/$rel" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true
  find "$DEST/$rel" -name '*.pyc' -delete 2>/dev/null || true
}

echo "[export_stellar] building $DEST"

copy_file requirements.txt
copy_file requirements-report.txt
cat "$SRC/requirements.txt" "$SRC/requirements-report.txt" > "$DEST/requirements.txt"
copy_file data/.gitkeep
copy_file config/stellar_jira_field_map.example.json
copy_file config/stellar_jira_workflow_status_map.json
copy_file config/stellar_resolution_tag_map.json
copy_file config/stellar_tenants.example.json
install -D -m 644 "$SRC/deploy/stellar_jira/ticket-api-stellar-jira.service" "$DEST/deploy/systemd/ticket-api-stellar-jira.service"
install -D -m 644 "$SRC/deploy/systemd/ticket-api-stellar-jira-watchdog.service" "$DEST/deploy/systemd/ticket-api-stellar-jira-watchdog.service"
install -D -m 644 "$SRC/deploy/systemd/ticket-api-stellar-jira-watchdog.timer" "$DEST/deploy/systemd/ticket-api-stellar-jira-watchdog.timer"
install -D -m 755 "$SRC/scripts/systemd_watchdog_stellar_automation.sh" "$DEST/scripts/systemd_watchdog_stellar_automation.sh"

copy_tree app/report
install -D -m 644 "$SRC/app/dates.py" "$DEST/app/dates.py"
mkdir -p "$DEST/assets" "$DEST/reports"
if [[ -d "$SRC/assets" ]]; then
  cp -a "$SRC/assets/." "$DEST/assets/" 2>/dev/null || true
fi

copy_tree app/jira
rm -f "$DEST/app/jira/build_issue.py"
copy_tree app/stellar
copy_tree app/stellar_sync
copy_tree app/notify
copy_tree app/http

install -D -m 644 "$SRC/app/__init__.py" "$DEST/app/__init__.py"
install -D -m 644 "$SRC/deploy/stellar_jira/config.py" "$DEST/app/config.py"
install -D -m 644 "$SRC/deploy/stellar_jira/main.py" "$DEST/app/main.py"
install -D -m 644 "$SRC/app/routers/__init__.py" "$DEST/app/routers/__init__.py"
install -D -m 644 "$SRC/app/routers/stellar_webhook.py" "$DEST/app/routers/stellar_webhook.py"

for f in __init__.py state.py lock.py case_id.py run_meta.py; do
  install -D -m 644 "$SRC/app/sync/$f" "$DEST/app/sync/$f"
done

for s in \
  poll_stellar_to_jira.py \
  stellar_jira_automation.py \
  stellar_to_jira.py \
  verify_stellar_integration.py \
  query_stellar_case.py \
  query_stellar_case_detail.py \
  jira_stellar_writeback.py \
  generate_stellar_darktrace_report.py \
  generate_stellar_darktrace_monthly_report.py \
  verify_soc_notify.py
do
  copy_file "scripts/$s"
done

for t in __init__.py test_sync_state.py test_jira_client.py test_run_meta.py test_dates.py test_stellar_tenants.py test_stellar_errors.py; do
  if [[ -f "$SRC/tests/$t" ]]; then
    install -D -m 644 "$SRC/tests/$t" "$DEST/tests/$t"
  fi
done

install -D -m 644 "$SRC/env.stellar.example" "$DEST/env.example"
install -D -m 644 "$SRC/docs/MAINTENANCE.stellar.md" "$DEST/docs/MAINTENANCE.md"
install -D -m 644 "$SRC/deploy/stellar_jira/README.md" "$DEST/README.md"
install -D -m 644 "$SRC/deploy/stellar_jira/gitignore" "$DEST/.gitignore"
install -D -m 755 "$SRC/serve_api_stellar" "$DEST/serve_api"
install -D -m 755 "$SRC/Tools/setup_env.sh" "$DEST/Tools/setup_env.sh"
install -D -m 755 "$SRC/Tools/run-stellar" "$DEST/Tools/run"
install -D -m 755 "$SRC/stellar_jira_automation" "$DEST/stellar_jira_automation"

# Root thin forwarder (optional convenience)
install -D -m 755 "$SRC/Tools/run-stellar" "$DEST/export_from_monorepo_hint.sh"
chmod -x "$DEST/export_from_monorepo_hint.sh" 2>/dev/null || true
rm -f "$DEST/export_from_monorepo_hint.sh"

FILE_COUNT="$(find "$DEST" -type f | wc -l)"
echo "[export_stellar] wrote $DEST ($FILE_COUNT files)"
echo "[export_stellar] next: cd $DEST && cp env.example .env && bash Tools/setup_env.sh"
echo "[export_stellar] git:  cd $DEST && git init && git add . && git commit -m 'Initial stellar-jira export'"
