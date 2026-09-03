# Stellar Cyber → Jira（AIxSOC）

本 repo 僅含 **Stellar → Jira** 同步，不含 Cortex XDR 線。

## 設定

```bash
cp env.example .env
# 填 STELLAR_BASE_URL、STELLAR_API_KEY、STELLAR_TENANT_ID、JIRA_*
bash Tools/setup_env.sh
./Tools/run stellar-verify
```

## 同步

| 指令 | 說明 |
|------|------|
| `./Tools/run stellar-sync-dry-run` | 輪詢一輪，不建票 |
| `./Tools/run stellar-poll` | 輪詢一輪並建 Jira |
| `./Tools/run stellar-automation` | 常駐輪詢（見 `STELLAR_AUTOMATION_INTERVAL_SECONDS`） |
| `./Tools/run stellar-writeback --issue-key AIXSOC-1` | Jira → Stellar 回寫 |

狀態庫：`data/stellar_sync_state.sqlite`（勿提交 Git）。

## systemd

```bash
sudo install -m 644 deploy/systemd/ticket-api-stellar-jira.service /etc/systemd/system/
sudo systemctl enable --now ticket-api-stellar-jira.service
```

**Watchdog（建議）**：偵測常駐進程掛死（log 超過 `STELLAR_JIRA_AUTOMATION_STALE_SEC` 未更新則 restart）：

```bash
sudo install -m 755 scripts/systemd_watchdog_stellar_automation.sh /opt/stellar-jira/scripts/
sudo install -m 644 deploy/systemd/ticket-api-stellar-jira-watchdog.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ticket-api-stellar-jira-watchdog.timer
```

日誌：`/var/log/stellar_jira.log`

**HTTP 健康檢查**（`./serve_api`）：`GET /health`（存活）、`GET /health/ready`（設定 + SQLite 狀態庫可寫；**不呼叫** Cases LIST）。

**Stellar API 暫時異常時**：automation 會記錄 `error_type`（`timeout` / `http_5xx`），**略過該輪 Jira→Stellar writeback**；浮水印不推進。診斷：`./Tools/run stellar-cases-repro`。

## 多租戶月報／事件匯出

設定檔：`config/stellar_tenants.json`（範例 `config/stellar_tenants.example.json`）。環境變數 `STELLAR_TENANTS_PATH` 可改路徑。

| 指令 | 說明 |
|------|------|
| `./Tools/run report-monthly --tenant <source_id> --product darktrace --month YYYY-MM` | Darktrace **月報 Word** → `reports/` |
| `./Tools/run report-monthly ... --start YYYY-MM-DD --end YYYY-MM-DD` | 自訂區間月報 |
| `./Tools/run report-export --tenant <source_id> --product darktrace --month YYYY-MM` | 事件 **CSV/JSON** |
| `./Tools/run report-export ... --since-date ... --until-date ...` | 自訂區間事件匯出 |

租戶選擇（擇一）：`--tenant`（`source_id`）、`--tenant-id`、`--tenant-name`、`--customer-code`。多筆租戶時必須指定其一。

## SOC 建票通知（可選）

Jira 建票成功後（`stellar-poll` / `stellar-automation`）可自動寄信給 SOC；`--dry-run` 不觸發。

1. `.env`：`SOC_NOTIFY_ENABLED=true`、`SOC_NOTIFY_FROM`、`SOC_NOTIFY_TO`
2. 寄信方式：**Resend**（`RESEND_API_KEY`）或 **SMTP**（`SMTP_HOST` 等）
3. 測試：`./Tools/run notify-test`

詳見 `env.example` 內 SOC 區塊與根目錄 `README.md`「新環境部署檢查清單」。

## 新環境部署檢查清單（摘要）

| 步驟 | 動作 |
|------|------|
| 1 | `cp env.example .env`，填 `STELLAR_*`、`JIRA_*` |
| 2 | `bash Tools/setup_env.sh`（新環境重建 `.venv`） |
| 3 | 依該環境 Jira 調整 `config/stellar_*.json` 與 field id |
| 4 | 可選：複製 `data/stellar_sync_state.sqlite` 延續同步狀態 |
| 5 | 可選：多租戶 `config/stellar_tenants.json`、SOC 通知、Webhook token |
| 6 | `./Tools/run stellar-verify` → `stellar-sync-dry-run` |

**不含** Cortex XDR 同步／月報。

## Webhook（可選）

`./serve_api` 後 `POST /v1/webhooks/jira-stellar`（需 `STELLAR_WEBHOOK_TOKEN` 或 `SYNC_API_TOKEN`）。

## 安全

機密僅放在 `.env`，勿提交 Git。
