# ticket-api 開發手冊

本文件給**維護與擴充本專案程式**的人員使用（架構、模組邊界、常見修改點、本地驗證）。**營運部署、排程、備份**請改閱 **`docs/MAINTENANCE.md`**。

---

## 1. 技術棧與前置需求

| 項目 | 說明 |
|------|------|
| 語言 | Python 3.12+（建議與部署環境一致） |
| Web | FastAPI、Uvicorn |
| HTTP 客戶端 | httpx（async） |
| 設定 | pydantic-settings，預設讀取**專案根** `.env`（見 `app/config.py` 的 `_REPO_ROOT`） |

**本地建議**

```bash
cd /opt/ticket-api   # 或你的 clone 路徑
bash Tools/setup_env.sh   # 或 python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export PYTHONPATH="$(pwd)"
```

執行模組、腳本前務必 **`PYTHONPATH` 指向專案根**，否則 `import app.*` 會失敗。

---

## 2. 目錄結構（開發視角）

```
app/
├── main.py                 # FastAPI app 組裝、掛 router
├── config.py               # Settings / JiraSettings、get_settings 快取
├── routers/                # HTTP API（cortex、sync）
├── cortex/                 # XDR 連線、多來源載入、incident 查詢共用邏輯
├── jira/                   # Jira REST、ADF、建票欄位組裝
├── sync/                   # SQLite 狀態、runner、status 讀取
├── notify/                 # SOC 郵件通知（建票後 SMTP）
├── automation/             # 常駐輪詢服務層（訊號、日誌、間隔睡眠）
├── stellar/                # Stellar Cyber API（JWT、Cases；與 cortex 無共用設定）
└── report/                 # 月報共用（`logo.py` 底圖 PNG、`mitre_summary.py`：MITRE 戰術表彙總）

scripts/                    # 可從 CLI 直接執行的 Python（由 Tools/run 轉調）
Tools/                      # 工程入口：Tools/run、README、setup_env.sh
config/                     # 範例與可選 cortex_sources.json、field map
deploy/systemd/             # unit 範例
docs/
├── MAINTENANCE.md          # 維運手冊
└── DEVELOPMENT.md          # 本文件
```

**原則**：業務邏輯放在 **`app/`**；一次性腳本放 **`scripts/`**；操作者入口放 **`Tools/`**。

---

## 3. 設定模組（`app/config.py`）

- **`Settings`**：Cortex（單租戶或檔案證）、sync 相關、`get_settings()` 使用 **`@lru_cache`**。
- **`JiraSettings`**：僅 Jira，供僅需 Jira 的腳本使用。
- **`NotifySettings`**：**`SOC_NOTIFY_*`**、**`RESEND_API_KEY`**、**`SMTP_*`**；有 API key 時預設走 Resend HTTP API。
- 修改會影響啟動時載入的欄位時，記得在測試或長駐行程中 **`get_settings.cache_clear()`**（專案內 runner／腳本已於進入點呼叫；單元測試若自行 cache 亦需清除）。

**多租戶**：`sources_file_nonempty` + `load_cortex_sources` 定義於 `app/cortex/sources.py`；驗證邏輯在 `Settings` 的 **`model_validator`**。

**Stellar Cyber（平行線）**：`app/stellar/client.py`（含 `add_case_comment`、`list_all_cases`）；`app/stellar/jira_draft.py`（入站）；`app/stellar/writeback.py` + `app/stellar/resolution_tag.py`（Jira→Stellar：assignee、status、severity、resolution tag、comments）；`app/stellar/darktrace_report.py`（Cases API 彙整 Darktrace alerts）；`app/stellar/tenants.py` + `config/stellar_tenants.example.json`（**多租戶月報／事件匯出**：`--tenant`、`--product`、`--month`）；`app/stellar/report_runner.py`；`app/report/monthly_docx.py` + `app/report/stellar_darktrace_summary.py` + `app/report/stellar_darktrace_charts.py`（月報 Word）。**地端直連 Darktrace** 另見獨立專案 **`darktrace-report/`**。`POST /v1/webhooks/jira-stellar`。入站：`app/stellar_sync/runner.py`。狀態庫 **`data/stellar_sync_state.sqlite`**。不讀取 `CORTEX_*`。

**獨立 Git 專案（Stellar 線）**：`./Tools/run export-stellar-repo` → **`stellar-jira/`**（由 `deploy/export_stellar_tree.sh` 產生；含 Stellar 專用 `app/config.py` 模板於 `deploy/stellar_jira/config.py`）。修改 `app/stellar*` 後請重新匯出再於該 repo 提交。`stellar-jira/` 已列入根目錄 `.gitignore`（不與 monorepo 雙份追蹤）。

---

## 4. Cortex 模組

| 檔案 | 職責 |
|------|------|
| `app/cortex/source_model.py` | **`CortexSource`** 資料模型、`from_legacy_settings` |
| `app/cortex/sources.py` | 讀取 JSON、`${ENV}` 展開、`load_cortex_sources` |
| `app/cortex/client.py` | **`CortexClient(source, timeout_seconds=...)`**，Public API v1 |
| `app/cortex/auth_headers.py` | Standard / Advanced 標頭 |
| `app/cortex/filters.py` | get_incidents 請求 body 組裝 |
| `app/cortex/incident_range.py` | 依建立日區間分頁拉取（API 與 CLI 共用） |
| `app/cortex/issue_case_range.py` | 月報：`issue/search`／`case/search` 計數與分頁拉清單 |
| `app/report/mitre_summary.py` | MITRE 彙總（`名稱 [TA0007] · T1059.001`）；§三 Top 10 Incidents |
| `alert_actions.py` | **`get_incident_extra_data`** enrich：**`enrich_incidents_parallel`**（**`SYNC_ENRICH_CONCURRENCY`**）、**`event_name`**、**`alert_actions`**、**`primary_alert_*`**（SOC Cortex 郵件用） |

**新增 API 行為**：優先擴充 `CortexClient` 方法並在 router 或 runner 呼叫；避免在 router 內直接拼 httpx。

**新增租戶欄位**：只改 `cortex_sources.json` 結構時，同步更新 **`CortexSource`** 的 pydantic 欄位與 `sources.py` 的展開／驗證；並更新 **`docs/MAINTENANCE.md`** 營運說明。

---

## 5. Jira 模組

| 檔案 | 職責 |
|------|------|
| `app/jira/client.py` | 建立 Issue；JQL 查詢；重用 **`httpx.AsyncClient`**；**`find_issue_key_for_cortex_incident`** / **`find_issue_key_for_stellar_case`**（pending 恢復）；assignee 僅精確 email 匹配 |
| `app/jira/adf.py` | 描述欄位 ADF 轉換 |
| `app/jira/build_issue.py` | **`FieldMapConfig`**（option、`_jira_plain_string_value`、`_jira_multiline_from_list`（`hosts`/`users`→textarea）、datetime）、**`build_issue_fields`** |

自訂欄位對照檔：`config/cortex_jira_field_map.json`（路徑由 **`SYNC_FIELD_MAP_PATH`** 控制）。

---

## 6. 同步與狀態（`app/sync/`）

| 檔案 | 職責 |
|------|------|
| `state.py` | SQLite：`incident_jira` 複合主鍵 **`(source_id, incident_id)`**、meta、`try_claim`／**`__pending__`**、`init(legacy_source_id=...)` 遷移 |
| `lock.py` | **`sync_process_lock`**：fcntl 檔案鎖（`<SYNC_STATE_DB>.lock`） |
| `run_meta.py` | 浮水印／`last_sync_*` meta 寫入、**`append_truncation_error`**（Cortex / Stellar runner 共用） |
| `runner.py` | **`run_cortex_to_jira_sync`**：對 `load_cortex_sources` 逐來源 **`_sync_one_source`**、浮水印僅在成功／已同步時推進、達 **`SYNC_MAX_PAGES`** 時 **`truncated`**；**`enrich_incidents_parallel`** 預取 enrich；**`run_cortex_to_jira_sync_creation_range`** 共用 **`_apply_incidents_to_jira`** |
| `case_id.py` | **`peek_next_case_id`** / **`commit_case_id`**：`XSOC-{客戶}-{yymmdd}-{001…}`，每日每客戶從 001 遞增 |
| `status.py` | **`build_cortex_jira_sync_status`**：讀 meta 組 HTTP 回應 |

修改浮水印或 meta 鍵名時，需同步 **`status.py`** 與任何依賴舊鍵名的外部監控。

## 6.1 通知（`app/notify/`）

| 檔案 | 職責 |
|------|------|
| `email.py` | SMTP 寄信（stdlib）、`parse_email_list`；有 `RESEND_API_KEY` 時改走 API |
| `resend_api.py` | Resend HTTP API（`httpx`） |
| `ticket_created.py` | **`notify_ticket_created`**：Cortex 主旨預設 `<JJNET XMDR告警> 風險等級：[{severity}] [{customer_code}] 資安事件 [{event_name}]`；Cortex 內文 XMDR 模板（**案件編號**、告警名稱、XDR結果、偵測時間、檔案路徑、主機資訊；事件描述／建議處置作為留空）；Stellar 六欄位 |

由 **`app/sync/runner.py`** 與 **`app/stellar_sync/runner.py`** 在 `jira.create_issue` 成功後呼叫；**`--dry-run` 不寄信**。寄信失敗僅記錄 warning，不影響建票。

---

## 7. HTTP API（`app/routers/`）

- **`cortex.py`**：`resolve_cortex_client` 為 async yield dependency（請求結束 **`aclose()`**）；Cortex API 502 回傳經 **`app/http/upstream_errors.py`** 脫敏；依 **`source_id` query** 選擇 `CortexSource`；進入點 **`_fresh_settings()`** 重載 `.env`。
- **`auth.py`** / **`sync.py`** / **`cortex.py`**：若設 **`SYNC_API_TOKEN`**，以 **`require_api_token`**（`secrets.compare_digest`）檢查 **`X-Sync-Token`**；Cortex 日期區間查詢與同步端點一致。Webhook 的 **`SYNC_API_TOKEN`** 後備亦經 **`get_settings().sync_api_token`**（與 sync 路由一致）。

新增 router：在 **`app/main.py`** `include_router`，並保持 prefix 版本化（現為 **`/v1/...`**）。

---

## 8. 常駐輪詢（`app/automation/service.py`）

- **`run_automation_service`**：`interval_seconds`、`dry_run`、SIGINT/SIGTERM 結束時 **exit 0**（避免 systemd 誤重啟）。間隔由 **`scripts/cortex_jira_automation.py`** 解析：`--interval` 優先，否則 **`SYNC_AUTOMATION_INTERVAL_SECONDS`**；下限 **`SYNC_AUTOMATION_MIN_INTERVAL_SECONDS`**（預設 5）。
- 與 **`app/sync/runner.py`** 的關係：automation 只負責排程與日誌，**不複寫**同步業務邏輯。
- 若一輪回傳 **`errors`** 非空，會額外 **`logger.warning`** 寫入每一筆錯誤與（可選）Jira **`body`**，方便從 **`/var/log/ticket_api.log`** 對照 **`http_status`**。

---

## 9. 本地驗證

| 指令 | 用途 |
|------|------|
| `PYTHONPATH=. .venv/bin/python -m unittest discover -s tests` | 單元測試（auth、SyncState、Jira helper、Cortex dependency） |
| `./Tools/run compile-check` | `compileall` 掃 `app` + `scripts` |
| `./Tools/run connections` | Cortex / Jira 連線 |
| `./Tools/run sync-dry-run` | 整輪同步 dry-run |
| `./Tools/run sync-creation-range --date … --dry-run` | 建立日區間補同步／驗證 `would_create` |
| `./Tools/run verify-e2e` | 連線 + field map（非阻斷）+ dry-run |
| `./Tools/run install-host --help` | 新主機：venv、目錄、可選 systemd（見 `deploy/install_middleware_host.sh`） |

API 煙霧測試範例（需已 `.env`、可選啟動 uvicorn）：

```bash
export PYTHONPATH="$(pwd)"
.venv/bin/python -c "
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app)
print(c.get('/health').json())
"
```

---

## 10. 程式風格與變更原則（與本 repo 一致）

- **小步變更**：只改需求範圍內檔案；避免順手大重構。
- **型別**：沿用現有 `dict[str, Any]`／pydantic 用法；新公開函式宜標註回傳型別。
- **Secrets**：不寫入程式碼；範例用 **`env.example`** 與 **`config/*.example.json`**。
- **相容**：API 回傳結構變更時，同步更新 **`docs/MAINTENANCE.md`** 與依賴方（若有）。

---

## 11. 常見開發任務對照

| 目標 | 建議觸及的檔案 |
|------|----------------|
| 新 HTTP 端點 | `app/routers/*.py`、`app/main.py` |
| 新 Cortex API 包裝 | `app/cortex/client.py`、`filters.py` |
| 新 Jira 欄位／對照 | `app/jira/build_issue.py`、`config/cortex_jira_field_map.example.json` |
| 同步策略／每輪行為 | `app/sync/runner.py`、`app/sync/state.py` |
| 新環境變數 | `app/config.py`、`env.example` |
| 多租戶來源設定 | `app/cortex/sources.py`、`source_model.py`、`config/cortex_sources.example.json` |
| systemd / watchdog / 操作者入口 | `deploy/systemd/*.service`、`deploy/systemd/*.timer`、`scripts/systemd_watchdog_cortex_automation.sh`、`Tools/run` |

---

## 12. 提交前建議自檢

1. `./Tools/run compile-check`
2. `./Tools/run connections`（有 Cortex／Jira 設定時）
3. 若有改同步：`./Tools/run sync-dry-run`
4. 若改文件：維運與開發手冊交叉連結是否仍正確

---

## 13. 相關文件

- **`README.md`**：專案一句話介紹、給 AI Agent 的一句話提示範本、本機常用指令
- **`docs/MAINTENANCE.md`**：部署、排程、備份、新增 XDR 來源（營運）
- **`Tools/README.md`**：`Tools/run` 子指令一覽
- **`env.example`**：環境變數說明
- **`.cursor/rules/ticket-api-docs-sync.mdc`**：Cursor 規則（變更程式時須同步更新文件）

文件版本：與目前程式庫結構一致；變更架構時請同步更新本檔「目錄結構」與「常見開發任務對照」兩節。
