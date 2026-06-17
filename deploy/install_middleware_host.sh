#!/usr/bin/env bash
# Quick install on a fresh Linux host (Debian/Ubuntu): deps, venv, optional config stubs, optional systemd.
#
# Run from the repo root (recommended), or pass --project-dir to the deployed tree.
#
#   sudo bash deploy/install_middleware_host.sh --with-systemd --with-watchdog
#   sudo bash deploy/install_middleware_host.sh --project-dir /opt/ticket-api --with-systemd --with-api
#
# After install: edit .env, then  ./Tools/run verify-e2e  and  systemctl status ticket-api-cortex-jira
set -euo pipefail

INSTALLER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_ROOT="$(cd "$INSTALLER_DIR/.." && pwd)"

PROJECT_DIR="$DEFAULT_ROOT"
SKIP_APT=0
RECREATE_VENV=0
COPY_EXAMPLES=0
WITH_SYSTEMD=0
WITH_WATCHDOG=0
WITH_API=0
AUTOMATION_INTERVAL=300
AUTOMATION_LOG=/var/log/ticket_api.log
API_PORT=8000
ENABLE_NOW=1
# auto: sudo → SUDO_USER; non-root → current user; root alone → omit User=
SYSTEMD_USER_MODE="auto"
SYSTEMD_USER_EXPLICIT=""

usage() {
  cat <<'EOF'
deploy/install_middleware_host.sh — quick install for a new middleware host (venv, dirs, optional systemd).

Options:
  --project-dir PATH     Project root (default: directory above deploy/). Must contain app/, Tools/run.
  --skip-apt             Do not run apt-get (use when image already has python3-venv).
  --recreate-venv        Force bash Tools/setup_env.sh (wipes and rebuilds .venv).
  --copy-example-configs
                         If missing, copy config/*.example.json to config/*.json (review before prod).
  --with-systemd         Install generated units under /etc/systemd/system/ and enable services.
  --with-watchdog        With --with-systemd: install timer + oneshot watchdog (recommended).
  --with-api             With --with-systemd: install ticket-api-http.service (serve_api on port).
  --automation-interval SEC
                         Poll interval for automation unit (minimum 5; default 300).
  --api-port PORT        HTTP listen port for --with-api (default 8000; override HOST/PORT via .env + drop-in if needed).
  --systemd-user USER    Run services as this user (default: auto — see script comments).
  --systemd-user omit    Omit User=/Group= (often root when not using sudo).
  --no-enable-now        Only install unit files; do not systemctl enable --now.
  -h, --help             This help.

Examples:
  sudo bash deploy/install_middleware_host.sh --copy-example-configs --with-systemd --with-watchdog
  sudo bash deploy/install_middleware_host.sh --project-dir /opt/ticket-api --skip-apt --with-systemd --with-api
  sudo ./Tools/run install-host --copy-example-configs --with-systemd --with-watchdog
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project-dir)
      PROJECT_DIR="${2:?}"; shift 2 ;;
    --skip-apt) SKIP_APT=1; shift ;;
    --recreate-venv) RECREATE_VENV=1; shift ;;
    --copy-example-configs) COPY_EXAMPLES=1; shift ;;
    --with-systemd) WITH_SYSTEMD=1; shift ;;
    --with-watchdog) WITH_WATCHDOG=1; shift ;;
    --with-api) WITH_API=1; shift ;;
    --automation-interval)
      AUTOMATION_INTERVAL="${2:?}"; shift 2 ;;
    --api-port)
      API_PORT="${2:?}"; shift 2 ;;
    --systemd-user)
      if [[ "${2:-}" == "omit" ]]; then
        SYSTEMD_USER_MODE="omit"
        SYSTEMD_USER_EXPLICIT=""
      else
        SYSTEMD_USER_MODE="explicit"
        SYSTEMD_USER_EXPLICIT="${2:?}"
      fi
      shift 2 ;;
    --no-enable-now) ENABLE_NOW=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2 ;;
  esac
done

if [[ "$AUTOMATION_INTERVAL" -lt 5 ]]; then
  echo "Error: --automation-interval must be >= 5 (got $AUTOMATION_INTERVAL)" >&2
  exit 2
fi

PROJECT_DIR="$(cd "$PROJECT_DIR" && pwd)"
if [[ "$PROJECT_DIR" == *" "* ]]; then
  echo "Error: project path must not contain spaces: $PROJECT_DIR" >&2
  exit 2
fi
if [[ ! -f "$PROJECT_DIR/requirements.txt" ]] || [[ ! -f "$PROJECT_DIR/Tools/run" ]]; then
  echo "Error: invalid project dir (missing requirements.txt or Tools/run): $PROJECT_DIR" >&2
  exit 2
fi

need_root() {
  if [[ "$(id -u)" -ne 0 ]]; then
    echo "Error: $1 requires root (use sudo)." >&2
    exit 1
  fi
}

if [[ "$WITH_SYSTEMD" -eq 1 ]] || [[ "$WITH_WATCHDOG" -eq 1 ]] || [[ "$WITH_API" -eq 1 ]]; then
  need_root "systemd install"
fi
if [[ "$WITH_WATCHDOG" -eq 1 ]] || [[ "$WITH_API" -eq 1 ]]; then
  WITH_SYSTEMD=1
fi

resolve_systemd_user() {
  if [[ "$SYSTEMD_USER_MODE" == "omit" ]]; then
    echo ""
    return
  fi
  if [[ "$SYSTEMD_USER_MODE" == "explicit" ]] && [[ -n "$SYSTEMD_USER_EXPLICIT" ]]; then
    echo "$SYSTEMD_USER_EXPLICIT"
    return
  fi
  # auto
  if [[ "$(id -u)" -eq 0 ]] && [[ -n "${SUDO_USER:-}" ]]; then
    echo "$SUDO_USER"
    return
  fi
  if [[ "$(id -u)" -ne 0 ]]; then
    id -un
    return
  fi
  echo ""
}

SVC_USER="$(resolve_systemd_user)"
USER_GROUP=""
if [[ -n "$SVC_USER" ]]; then
  USER_GROUP="$(id -gn "$SVC_USER" 2>/dev/null || true)"
fi

echo "[install] PROJECT_DIR=$PROJECT_DIR"

if [[ "$SKIP_APT" -eq 0 ]]; then
  if command -v apt-get >/dev/null 2>&1; then
    echo "[install] apt-get update && install python3-venv python3-pip"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq python3-venv python3-pip
  else
    echo "[install] apt-get not found; ensure python3-venv and pip are available (--skip-apt to silence)." >&2
  fi
fi

mkdir -p "$PROJECT_DIR/data" "$PROJECT_DIR/config"
chmod 755 "$PROJECT_DIR/data" "$PROJECT_DIR/config" 2>/dev/null || true

if [[ ! -f "$PROJECT_DIR/.env" ]]; then
  if [[ -f "$PROJECT_DIR/env.example" ]]; then
    cp -n "$PROJECT_DIR/env.example" "$PROJECT_DIR/.env"
    echo "[install] Created .env from env.example — edit secrets before going to production."
  else
    echo "[install] Warning: no env.example; create .env manually." >&2
  fi
else
  echo "[install] .env already exists; not modified."
fi

if [[ "$COPY_EXAMPLES" -eq 1 ]]; then
  for base in cortex_sources cortex_jira_field_map; do
    ex="$PROJECT_DIR/config/${base}.example.json"
    tgt="$PROJECT_DIR/config/${base}.json"
    if [[ -f "$ex" ]] && [[ ! -f "$tgt" ]]; then
      cp -n "$ex" "$tgt"
      echo "[install] Created $tgt from example — review for real tenants/fields."
    fi
  done
fi

chmod +x "$PROJECT_DIR/Tools/run" "$PROJECT_DIR/serve_api" 2>/dev/null || true
chmod +x "$PROJECT_DIR/scripts/systemd_watchdog_cortex_automation.sh" 2>/dev/null || true

cd "$PROJECT_DIR"
export PYTHONPATH="$PROJECT_DIR"

if [[ "$RECREATE_VENV" -eq 1 ]]; then
  echo "[install] Recreating venv (Tools/setup_env.sh)"
  bash "$PROJECT_DIR/Tools/setup_env.sh"
elif [[ ! -x "$PROJECT_DIR/.venv/bin/python3" ]]; then
  echo "[install] Creating venv (Tools/setup_env.sh)"
  bash "$PROJECT_DIR/Tools/setup_env.sh"
else
  echo "[install] Upgrading pip deps in existing .venv"
  "$PROJECT_DIR/.venv/bin/pip" install -q --upgrade pip
  "$PROJECT_DIR/.venv/bin/pip" install -q -r "$PROJECT_DIR/requirements.txt"
fi

if [[ "$WITH_SYSTEMD" -ne 1 ]]; then
  echo "[install] Done (no systemd). Next: edit .env, then ./Tools/run verify-e2e"
  exit 0
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

MAIN_UNIT="$STAGE/ticket-api-cortex-jira.service"
WATCH_UNIT="$STAGE/ticket-api-cortex-jira-watchdog.service"
TIMER_UNIT="$STAGE/ticket-api-cortex-jira-watchdog.timer"
API_UNIT="$STAGE/ticket-api-http.service"

user_block=""
if [[ -n "$SVC_USER" ]] && [[ -n "$USER_GROUP" ]]; then
  user_block="User=${SVC_USER}
Group=${USER_GROUP}
"
elif [[ -n "$SVC_USER" ]]; then
  user_block="User=${SVC_USER}
"
fi

cat >"$MAIN_UNIT" <<EOF
# Generated by deploy/install_middleware_host.sh — do not edit by hand; re-run installer.
[Unit]
Description=ticket-api Cortex to Jira sync (polling daemon)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${PROJECT_DIR}
${user_block}EnvironmentFile=-${PROJECT_DIR}/.env
Environment=PYTHONPATH=${PROJECT_DIR}
ExecStart=${PROJECT_DIR}/Tools/run automation --interval ${AUTOMATION_INTERVAL}
Restart=on-failure
RestartSec=10
RestartPreventExitStatus=2
StartLimitIntervalSec=300
StartLimitBurst=15
TimeoutStopSec=90
KillSignal=SIGTERM
KillMode=mixed
Nice=5
NoNewPrivileges=yes
PrivateTmp=yes
StandardOutput=append:${AUTOMATION_LOG}
StandardError=append:${AUTOMATION_LOG}
SyslogIdentifier=ticket-api-cortex-jira

[Install]
WantedBy=multi-user.target
EOF

cat >"$WATCH_UNIT" <<EOF
# Generated by deploy/install_middleware_host.sh
[Unit]
Description=ticket-api watchdog (restart Cortex-Jira automation if down or log stale)
After=network-online.target

[Service]
Type=oneshot
Environment=TICKET_API_ROOT=${PROJECT_DIR}
Environment=TICKET_API_AUTOMATION_LOG=${AUTOMATION_LOG}
Environment=TICKET_API_AUTOMATION_STALE_SEC=300
ExecStart=${PROJECT_DIR}/scripts/systemd_watchdog_cortex_automation.sh
EOF

cat >"$TIMER_UNIT" <<EOF
# Generated by deploy/install_middleware_host.sh
[Unit]
Description=Periodically run ticket-api Cortex-Jira automation watchdog

[Timer]
OnBootSec=3min
OnUnitActiveSec=90s
AccuracySec=30s
Persistent=true
Unit=ticket-api-cortex-jira-watchdog.service

[Install]
WantedBy=timers.target
EOF

cat >"$API_UNIT" <<EOF
# Generated by deploy/install_middleware_host.sh — HTTP API (uvicorn via serve_api).
[Unit]
Description=ticket-api FastAPI (Cortex/Jira middleware HTTP)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${PROJECT_DIR}
${user_block}EnvironmentFile=-${PROJECT_DIR}/.env
Environment=PYTHONPATH=${PROJECT_DIR}
Environment=PORT=${API_PORT}
ExecStart=${PROJECT_DIR}/serve_api
Restart=on-failure
RestartSec=5
SyslogIdentifier=ticket-api-http

[Install]
WantedBy=multi-user.target
EOF

if [[ ! -f "$AUTOMATION_LOG" ]]; then
  touch "$AUTOMATION_LOG"
fi
if [[ -n "${SVC_USER:-}" ]]; then
  chown "${SVC_USER}:${SVC_USER}" "$AUTOMATION_LOG"
  chmod 0640 "$AUTOMATION_LOG"
else
  chmod 0644 "$AUTOMATION_LOG"
fi
if [[ -f "$INSTALLER_DIR/logrotate/ticket-api" ]]; then
  install -m 644 "$INSTALLER_DIR/logrotate/ticket-api" /etc/logrotate.d/ticket-api
  echo "[install] logrotate: /etc/logrotate.d/ticket-api → $AUTOMATION_LOG"
fi

install -m 644 "$MAIN_UNIT" /etc/systemd/system/ticket-api-cortex-jira.service
if [[ "$WITH_WATCHDOG" -eq 1 ]]; then
  install -m 644 "$WATCH_UNIT" /etc/systemd/system/ticket-api-cortex-jira-watchdog.service
  install -m 644 "$TIMER_UNIT" /etc/systemd/system/ticket-api-cortex-jira-watchdog.timer
fi
if [[ "$WITH_API" -eq 1 ]]; then
  install -m 644 "$API_UNIT" /etc/systemd/system/ticket-api-http.service
fi

systemctl daemon-reload

if [[ "$ENABLE_NOW" -eq 1 ]]; then
  systemctl enable --now ticket-api-cortex-jira.service
  if [[ "$WITH_WATCHDOG" -eq 1 ]]; then
    systemctl enable --now ticket-api-cortex-jira-watchdog.timer
  fi
  if [[ "$WITH_API" -eq 1 ]]; then
    systemctl enable --now ticket-api-http.service
  fi
else
  systemctl enable ticket-api-cortex-jira.service
  if [[ "$WITH_WATCHDOG" -eq 1 ]]; then
    systemctl enable ticket-api-cortex-jira-watchdog.timer
  fi
  if [[ "$WITH_API" -eq 1 ]]; then
    systemctl enable ticket-api-http.service
  fi
fi

echo ""
echo "[install] systemd units installed."
echo "  systemctl status ticket-api-cortex-jira.service --no-pager"
echo "  tail -f ${AUTOMATION_LOG}"
echo "  journalctl -u ticket-api-cortex-jira.service -f"
if [[ "$WITH_WATCHDOG" -eq 1 ]]; then
  echo "  systemctl list-timers 'ticket-api-cortex-jira-watchdog*' --no-pager"
fi
if [[ "$WITH_API" -eq 1 ]]; then
  echo "  systemctl status ticket-api-http.service --no-pager"
fi
echo ""
echo "[install] Edit .env if needed, then: cd $PROJECT_DIR && ./Tools/run verify-e2e"
