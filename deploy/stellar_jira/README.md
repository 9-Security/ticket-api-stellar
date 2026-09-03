# stellar-jira

**Stellar Cyber → Jira AIxSOC** 中介層（獨立專案，不含 Cortex XDR）。

本目錄由 monorepo [`ticket-api`](../) 的 `deploy/export_stellar_tree.sh` 匯出產生；**請在 ticket-api 修改 `app/stellar*` 後重新匯出**，再於此 repo 提交。

## 快速開始

```bash
cp env.example .env          # 填 STELLAR_*、JIRA_*、可選 SYNC_API_TOKEN
bash Tools/setup_env.sh
./Tools/run stellar-verify
./Tools/run stellar-sync-dry-run
./Tools/run stellar-poll
```

Webhook API（可選）：

```bash
./serve_api                  # POST /v1/webhooks/jira-stellar
```

常駐輪詢：

```bash
./Tools/run stellar-automation
# 或 systemd: deploy/systemd/ticket-api-stellar-jira.service
```

## 獨立 Git 倉庫

```bash
cd stellar-jira
git init
git add .
git commit -m "Initial commit: Stellar Cyber → Jira AIxSOC"
git remote add origin git@github.com:YOUR_ORG/stellar-jira.git
git push -u origin main
```

## 目錄

| 路徑 | 說明 |
|------|------|
| `app/stellar/` | Stellar API、Jira 建票、Jira→Stellar 回寫 |
| `app/stellar_sync/` | 輪詢同步、automation、writeback 週期 |
| `app/jira/` | Jira REST client |
| `app/sync/` | SQLite 狀態、案件編號、鎖 |
| `app/notify/` | SOC 建票郵件（可選） |
| `config/stellar_*.json` | 欄位／workflow 對照 |
| `config/stellar_tenants.example.json` | 多租戶月報／事件匯出（複製為 `config/stellar_tenants.json`） |
| `app/report/` | Darktrace 月報 Word、圖表 |
| `assets/` | 月報 Logo（可選） |
| `scripts/` | CLI 進入點（由 `Tools/run` 轉調） |

## 多租戶月報／事件匯出

1. 複製租戶設定：`cp config/stellar_tenants.example.json config/stellar_tenants.json`（每筆含 `source_id`、`customer_code`、`tenant_name`、`products`）。
2. 安裝報表依賴已含於 `requirements.txt`（`python-docx`、`matplotlib`、`numpy`）。

```bash
# 月報 Word（指定租戶 + 產品 + 月份）
./Tools/run report-monthly --tenant jjnet --product darktrace --month 2026-05

# 或日期區間
./Tools/run report-monthly --tenant jjnet --product darktrace --start 2026-05-01 --end 2026-05-31

# 事件 CSV/JSON
./Tools/run report-export --tenant jjnet --product darktrace --month 2026-05
```

僅單一租戶且未建立 `stellar_tenants.json` 時，可省略 `--tenant`（沿用 `.env` 的 `STELLAR_TENANT_ID` / `STELLAR_DEFAULT_CUSTOMER_CODE`）。

別名：`stellar-darktrace-monthly`、`stellar-darktrace-report`。

## 新環境部署檢查清單

將整個 `stellar-jira` 複製到另一台主機後，依序完成下列項目即可**獨立運作**（不需 monorepo `ticket-api`、不含 Cortex 線）。

### 1. 程式與依賴

```bash
cd /path/to/stellar-jira
cp env.example .env
bash Tools/setup_env.sh          # 建立 .venv、安裝 requirements.txt
```

- **不要**依賴來源機器的 `.venv`（建議在新環境重建）。
- `.env` **不會**隨目錄複製，需在新環境重新填寫。

### 2. 必填連線（`.env`）

| 變數 | 說明 |
|------|------|
| `STELLAR_BASE_URL` | Stellar DP 主機（不含 `/connect`） |
| `STELLAR_API_KEY` | System → Users → API Keys |
| `STELLAR_TENANT_ID` | 可選；Cases API 租戶篩選 |
| `JIRA_BASE_URL` | 例：`https://yourorg.atlassian.net` |
| `JIRA_USER_EMAIL` / `JIRA_API_TOKEN` | Jira Cloud API token |
| `STELLAR_JIRA_PROJECT_KEY` | AIxSOC 專案 key |

驗證：`./Tools/run stellar-verify`

### 3. Jira 欄位對照（依**該環境** Jira 調整）

| 檔案 | 用途 |
|------|------|
| `config/stellar_jira_field_map.example.json` | 自訂欄位 id（可複製改名並設 `STELLAR_JIRA_FIELD_MAP_PATH`） |
| `config/stellar_jira_workflow_status_map.json` | Jira workflow ↔ Stellar status |
| `config/stellar_resolution_tag_map.json` | Resolution tag ↔ Stellar tags |
| `.env` 內 `STELLAR_JIRA_*_FIELD` | 嚴重程度、狀態、告警名稱、案件編號等 field id |

### 4. 同步狀態（可選）

| 情境 | `data/stellar_sync_state.sqlite` |
|------|----------------------------------|
| 全新環境 | 不帶檔案，從頭同步 |
| 遷移／延續案件編號與已對照 case | **一併複製**此 SQLite |

### 5. 多租戶月報（可選）

```bash
cp config/stellar_tenants.example.json config/stellar_tenants.json
# 編輯各租戶 source_id、tenant_name、products
```

### 6. SOC 建票通知（可選）

在 `.env` 啟用 `SOC_NOTIFY_ENABLED=true`，設定 `SOC_NOTIFY_TO` 與 Resend（`RESEND_API_KEY`）或 SMTP。建票成功後自動寄信；`stellar-sync-dry-run` 不會寄。

```bash
./Tools/run notify-test          # 測試寄信（預設 Stellar 格式）
```

### 7. Webhook API（可選）

```bash
# .env 設 STELLAR_WEBHOOK_TOKEN 或 SYNC_API_TOKEN
./serve_api
```

### 8. 常駐輪詢（systemd）

`deploy/systemd/ticket-api-stellar-jira.service` 預設路徑為 `/opt/stellar-jira`；若安裝在其他目錄，請修改 `WorkingDirectory`、`EnvironmentFile`、`ExecStart` 後：

```bash
sudo install -m 644 deploy/systemd/ticket-api-stellar-jira.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ticket-api-stellar-jira.service
```

日誌：`/var/log/stellar_jira.log`

### 9. 部署後驗證

```bash
./Tools/run stellar-verify
./Tools/run stellar-sync-dry-run
./Tools/run compile-check
./Tools/run stellar-cases-repro   # Cases LIST 診斷（原廠支援用）
curl -s localhost:8000/health/ready   # 需 ./serve_api
```

**加固機制**（原廠修復前）：
- Stellar GET 逾時／5xx 可重試（`STELLAR_HTTP_MAX_RETRIES`，預設 1）
- inbound 失敗時 **略過該輪 writeback**（避免對已掛 API 加壓）
- **watchdog timer** 偵測 log 停滯（見 `docs/MAINTENANCE.md`）

### 本專案**不包含**

- Cortex XDR 同步與 Cortex 月報（請用 monorepo `ticket-api`）

## 從 monorepo 更新

在 **ticket-api 根目錄**：

```bash
./deploy/export_stellar_tree.sh          # 預設輸出到 ./stellar-jira
# 或
./Tools/run export-stellar-repo /path/to/stellar-jira
```

## 文件

- 維運：`docs/MAINTENANCE.md`
- 上游 monorepo：`ticket-api` 的 `docs/DEVELOPMENT.md` § Stellar
