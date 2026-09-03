# ticket-api 維護手冊

本文件說明 SOC 中介層（Cortex XDR → Jira Cloud）的**日常維運、設定、備份與故障排除**。部署路徑以下以 `/opt/ticket-api` 為例，實際環境請替換為專案根目錄。**專案一句話介紹與給 AI 的提示範本**見 **`README.md`**。**若要修改程式或擴充功能**，請另閱 **`docs/DEVELOPMENT.md`（開發手冊）**。

---

## 1. 專案用途與架構摘要

| 元件 | 說明 |
|------|------|
| **Cortex** | 輪詢 Public API，依 `modification_time` 與浮水印抓取近期事件。 |
| **Jira** | 為尚未建過票的 incident 建立 Issue（REST API v3）。 |
| **狀態** | SQLite（預設 `data/sync_state.sqlite`）記錄 `(source_id, incident_id)` ↔ Jira key 與各來源浮水印。 |
| **FastAPI** | 健康檢查、依日期拉 Cortex、手動觸發同步與查詢同步狀態。 |

機密一律放在**專案根目錄的 `.env`**（或 systemd `EnvironmentFile`），**不要**寫進程式或 Git。

---

## 2. 目錄與重要檔案

```
/opt/ticket-api/
├── .env                          # 機密與環境變數（勿提交）
├── env.example                   # 變數說明範本
├── requirements.txt
├── .venv/                        # Python 虛擬環境
├── Tools/                        # 工程驗證／維運統一入口（Tools/run、README、setup_env.sh）
├── app/                          # 應用程式碼（FastAPI、同步、Cortex/Jira 客戶端）
├── scripts/                      # Tools/run 實際呼叫的 Python 腳本
├── config/
│   ├── cortex_sources.example.json   # 多租戶 Cortex 設定範例
│   └── cortex_jira_field_map.example.json
├── data/                         # 執行時 SQLite（預設 sync_state.sqlite，勿提交）
├── deploy/
│   ├── install_middleware_host.sh   # 新主機一鍵安裝（venv、目錄、可選 systemd）
│   └── systemd/                # 參考 unit；實際部署路徑建議由安裝腳本產生
│       └── ticket-api-cortex-jira.service
```

建議執行 **`./Tools/run help`**。根目錄的 `verify_e2e`、`poll_cortex_to_jira`、`install_middleware_host` 等為**薄轉發**或安裝腳本；API 啟動用 **`./serve_api`**。重建虛擬環境：**`bash Tools/setup_env.sh`**。新 VM：**`sudo ./Tools/run install-host --help`**（見下節 **3.1**）。

---

## 3. 執行環境

- **Python**：建議 3.12+（與現有 `venv` 一致）。
- **安裝相依**：`bash Tools/setup_env.sh`（會刪除既有 `.venv` 後重建）或手動 `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- **執行腳本**：需 `export PYTHONPATH=<專案根>` 或由 **`Tools/run`**／根目錄轉發腳本代為設定。
- **網路**：主機需能連線至 Cortex API 網域與 Jira Cloud（`*.atlassian.net`）。

### 3.1 新主機快速安裝（一鍵）

在已 clone 的專案根目錄執行（**Debian/Ubuntu**；需 **sudo** 才能寫 systemd）：

```bash
cd /opt/ticket-api   # 或你的 clone 路徑
sudo ./Tools/run install-host --copy-example-configs --with-systemd --with-watchdog
# 可再加 HTTP：  ... --with-api
```

腳本會：安裝 **`python3-venv`**／**`pip`**、建立 **`data/`**、若無則從 **`env.example`** 複製 **`.env`**（可選從範例建立 **`config/*.json`**）、建立／更新 **`.venv`**、將 **`WorkingDirectory`／`PYTHONPATH`／日誌路徑** 寫入 **`/etc/systemd/system/ticket-api-*.service`**（依 **`--project-dir`** 指向此機實際路徑，不必手改範例裡的 `/opt/ticket-api`）。

完成後請**編輯 `.env`**（與多租戶 **`config/cortex_sources.json`**），再跑 **`./Tools/run verify-e2e`**，並 **`systemctl status ticket-api-cortex-jira.service`**。完整 systemd 說明仍見 **§6.3**。

---

## 4. 設定說明

### 4.1 複製範本

```bash
cp env.example .env
# 編輯 .env，填入 CORTEX_*、JIRA_*、JIRA_PROJECT_KEY、JIRA_ISSUE_TYPE_NAME 等
```

### 4.2 Cortex：單一租戶（傳統）

- 設定 **`CORTEX_BASE_URL`**、**`CORTEX_API_KEY_ID`**、**`CORTEX_API_KEY`**。
- **`CORTEX_AUTH_TYPE`**：`standard` 或 `advanced`（需與 Cortex 主控台金鑰類型一致）。
- 可選 **`CORTEX_DEFAULT_SOURCE_ID`**：寫入 SQLite 的邏輯來源 id，預設 `default`（**升級舊 DB 時舊列會掛在此 id**）。

### 4.3 Cortex：多租戶（`config/cortex_sources.json`）

- 若存在**非空** JSON 陣列檔案（路徑由 **`CORTEX_SOURCES_PATH`** 指定，預設 `config/cortex_sources.json`），則**所有** Cortex 連線以該檔為準，**不必**再填 `CORTEX_BASE_URL` / API key 於「頂層」變數（可改以 `${ENV_NAME}` 在 JSON 內引用 `.env`）。
- 每筆需含 **`source_id`**（英數字、`_`、`-`，見範例檔）、**`base_url`**、金鑰與 **`auth_type`**。
- 參考 **`config/cortex_sources.example.json`**。

### 4.3.1 新增一個 Cortex XDR 來源（設定步驟）

依你目前是「只填 `.env`」還是「已用 `cortex_sources.json`」分兩種：

**情境一：仍只用單一租戶 `.env`（沒有非空的 `cortex_sources.json`）**

- 若要**換成另一台 XDR 租戶**：直接改 `.env` 的 **`CORTEX_BASE_URL`**、**`CORTEX_API_KEY_ID`**、**`CORTEX_API_KEY`**、**`CORTEX_AUTH_TYPE`** 即可。  
- 單租戶另需 **`CORTEX_CUSTOMER_CODE`**（例如 `JJ`），供 middleware **案件編號** 流水號使用。  
- 若要在**同一套程式裡同時監控多台**，請改採情境二；單一 `.env` 無法並列多租戶。

**情境二：使用 `config/cortex_sources.json`（多租戶，新增來源時建議）**

1. **決定 `source_id`**：在整個部署內**唯一**、僅使用英數字與 `_`、`-`，長度 1–64；**勿隨意改名**（與 SQLite、`{source_id}`、日誌綁定）。
2. **在該租戶的 Cortex 主控台**建立 API Key，取得 **Key ID**、**Secret**，並確認為 **Standard** 或 **Advanced**。
3. **在 `.env` 新增金鑰變數**（名稱自訂），例如：  
   `CORTEX_ACME_API_KEY_ID=...`、`CORTEX_ACME_API_KEY=...`（**不要**把密鑰寫進 JSON 檔再提交到 Git）。
4. **編輯 `cortex_sources.json`**（路徑預設為專案根下 `config/cortex_sources.json`，或由 **`CORTEX_SOURCES_PATH`** 指定）：在 JSON **陣列末尾新增一筆物件**，欄位：  
   - **`source_id`**：上一步的 id  
   - **`customer_code`**：Jira **案件編號** 用的客戶代號（2–16 字英數，例如 `JJ` → `XSOC-JJ-260623-001`；當日第二筆為 `…-002`）  
   - **`base_url`**：該租戶 API 主機（與單租戶時相同風格，例如 `https://api-xxxxx.xdr.xx.paloaltonetworks.com`）  
   - **`api_key_id`** / **`api_key`**：可寫明文字，或使用 **`${CORTEX_ACME_API_KEY_ID}`** 形式引用 `.env`  
   - **`auth_type`**：`standard` 或 `advanced`（與主控台金鑰類型一致）  
   - 可選 **`timeout_seconds`**：省略則使用 **`CORTEX_TIMEOUT_SECONDS`**
   - 可選 **`notify_emails`**：該租戶專用 SOC 通知收件者（逗號分隔），與 **`SOC_NOTIFY_TO`** 合併
5. **若從「只有 .env」改成「第一次啟用多租戶檔」**：陣列裡必須包含**所有**要輪詢的租戶（含既有那一台），因為一旦檔案為**非空陣列**，程式**只認 JSON 內的來源**，不再讀頂層 `CORTEX_BASE_URL`。
6. **重啟會讀設定的進程**：例如 **`systemctl restart ticket-api-cortex-jira`** 或重跑 **`./Tools/run automation`**（設定有快取，長駐程式需重啟才保證載入新檔）。
7. **驗證**（建議依序）：  
   - `./Tools/run connections` — 每個 `source_id` 應顯示 OK  
   - `./Tools/run fetch --date <YYYY-MM-DD> --source-id <新id>` — 確認能拉到資料  
   - `./Tools/run field-map --source-id <新id>` — Jira 欄位對齊（可選）  
   - `./Tools/run sync-dry-run` — 檢查回傳 **`sources`** 是否含新來源，以及 **`would_create`** 是否合理  

**狀態庫**：新來源會自動使用 **`last_max_mod_ms:<source_id>`** 與 **`incident_jira`** 的 **`(source_id, incident_id)`**；第一次輪詢前通常依 **`SYNC_LOOKBACK_MINUTES`** 回溯，無須手動建表。

**Jira**：目前仍為**所有來源共用**同一組 **`JIRA_*`** 與 **`SYNC_FIELD_MAP_PATH`**；可在 **`SYNC_SUMMARY_TEMPLATE`** 使用 **`{source_id}`** 在標題區分客戶。若需要「每來源不同 Jira 專案／Site」需另行擴充程式，非現有設定即可完成。

**HTTP**：`/v1/cortex/incidents/by-date-range` 可帶 **`?source_id=<新id>`** 指定租戶。

### 4.4 Jira

- **`JIRA_BASE_URL`**、**`JIRA_USER_EMAIL`**、**`JIRA_API_TOKEN`**（[Atlassian API Token](https://id.atlassian.com/manage-profile/security/api-tokens)）。
- **`JIRA_PROJECT_KEY`**、**`JIRA_ISSUE_TYPE_NAME`**（須與該專案中 Issue Type **名稱**完全一致）。若 REST 仍回 **`Specify a valid issue type`**，可加 **`JIRA_ISSUE_TYPE_ID`**（數字 id，見 **`./Tools/run field-map`** 所列或專案設定里的 issue type id）；建單時會優先用 id。
- **`./Tools/run field-map`** 所列的 Issue Type **只限該「專案」**；若在別處看到的是 `Security Alert/Incidents`，在 **XSOC** 可能要改成 **`威脅告警/XDR`** 這類專案內真正的名稱（或直接使用 **`JIRA_ISSUE_TYPE_ID`**）。

### 4.5 同步行為

| 變數 | 說明 |
|------|------|
| `SYNC_STATE_DB` | SQLite 相對路徑（相對專案根）。 |
| `SYNC_FIELD_MAP_PATH` | Cortex incident 欄位 → Jira `customfield_*` 對照（可選）。 |
| `SYNC_LOOKBACK_MINUTES` | 無浮水印時第一次回溯分鐘數。 |
| `SYNC_PAGE_SIZE` | 每頁筆數。 |
| `SYNC_MAX_PAGES` | 每輪每來源最多分頁數（預設 40；單輪上限約 `SYNC_PAGE_SIZE × SYNC_MAX_PAGES`）。 |
| `SYNC_ENRICH_CONCURRENCY` | 每輪並行 `get_incident_extra_data` 上限（預設 5）；同步回傳含 **`enrich_failures`** 計數。 |
| `SYNC_SUMMARY_TEMPLATE` | Jira **Summary（Work 標題）**；預設 **`[{severity}][{event_name}][{customer_code}]`**（`{客戶代號}` 同義）。`{event_name}` 需 **`SYNC_FETCH_EVENT_NAME=true`**（extra_data）。 |
| `SYNC_API_TOKEN` | 若設定，HTTP **`/v1/sync/*`** 與 **`/v1/cortex/incidents/by-date-range`** 皆需 **`X-Sync-Token`** 標頭。 |

### 4.6 SOC 郵件通知（建票後）

Cortex **XSOC** 與 Stellar **AIxSOC** 在**成功建立 Jira 工單**後（非 `--dry-run`），可自動寄信通知 SOC 人員。

#### Resend（無公司 SMTP 時建議）

1. 至 [resend.com](https://resend.com) 註冊並建立 **API Key**（`re_…`）。
2. **正式環境**：在 Resend 驗證寄件網域（DNS SPF/DKIM），`SOC_NOTIFY_FROM` 使用該網域信箱。
3. **測試**：未驗證網域前可用 `SOC_NOTIFY_FROM=onboarding@resend.dev`，但**只能寄到 Resend 帳號信箱**。
4. `.env` 範例：

```bash
SOC_NOTIFY_ENABLED=true
RESEND_API_KEY=re_xxxxxxxx
SOC_NOTIFY_FROM=ticket-api@yourdomain.com
SOC_NOTIFY_TO=soc@example.com
```

程式預設以 **Resend HTTP API** 寄信（不需 `SMTP_HOST`）。設了 `RESEND_API_KEY` 時亦會自動帶入 Resend SMTP 預設值，必要時可改走 `smtp.resend.com:465`。

#### 通用變數

| 變數 | 說明 |
|------|------|
| `SOC_NOTIFY_ENABLED` | `true` 時啟用（預設 `false`）。 |
| `RESEND_API_KEY` | Resend API 金鑰；有值時優先走 Resend API。 |
| `SOC_NOTIFY_FROM` | 寄件者（須為 Resend 允許的網域或測試地址）。 |
| `SOC_NOTIFY_TO` | SOC 收件者（逗號或分號分隔）。 |
| `SOC_NOTIFY_CC` | 可選 CC。 |
| `SOC_NOTIFY_SUBJECT_TEMPLATE` | 主旨模板（Cortex 預設 **`<JJNET XMDR告警> 風險等級：[{severity}] [{customer_code}] 資安事件 [{event_name}]`**）。 |
| `SMTP_*` | 非 Resend 或改走 SMTP relay 時使用（見 `env.example`）。 |

- **多租戶**：可在 `cortex_sources.json` 各來源加可選 **`notify_emails`**，與全域 **`SOC_NOTIFY_TO`** 合併（去重）。
- **測試**：`./Tools/run notify-test`。
- **失敗處理**：寄信失敗**不會**阻擋建票；`created[].notify` 含 `provider`（`resend` / `smtp`）、`sent` / `error`。
- **Stellar / Cortex 線**：Stellar 內文為六欄位（告警名稱、嚴重程度、Created、host、user、MITRE Tactics）。**Cortex** 為 XMDR 模板（**案件編號**、告警名稱、嚴重程度、XDR結果、**偵測時間**（primary alert `detection_timestamp`，否則 incident `creation_time`；`Asia/Taipei`）、檔案路徑、主機資訊區塊、MITRE ATT&CK；**事件描述**／**建議處置作為**留空供值班填寫）；primary alert 欄位來自 sync 時 **`get_incident_extra_data`** enrich（與 `event_name`／`alert_actions` 同一 API 呼叫）。**變更 `app/notify` 後須重啟 `cortex_jira_automation`（或 `poll`）行程**才會載入新模板。

---

## 5. 日常驗證與健康檢查

### 5.1 一鍵驗證（不開 Jira 票）

```bash
./Tools/run verify-e2e
# 等同（薄轉發）: ./verify_e2e
```

流程：**連線** → **欄位對照**（可 MISSING，不阻斷）→ **同步 dry-run**。

### 5.2 分項

| 指令 | 用途 |
|------|------|
| `./Tools/run connections` | Cortex（各 `source_id`）與 Jira `myself` 認證。 |
| `./Tools/run field-map` | Jira createmeta 與 Cortex 樣本欄位對齊；可 `--source-id`；若有 MISSING 會列出畫面上 **`customfield_*` 與顯示名** 供對照。 |
| `./Tools/run sync-dry-run` | 整輪同步不寫浮水印、不建票。 |
| `./Tools/run install-host` | 新主機一鍵安裝（`deploy/install_middleware_host.sh --help`）。 |
| `./Tools/run sync-creation-range` | 依 **建立日** 區間查 Cortex 並建 Jira（與 `poll` 相同略過／SQLite 邏輯）；建議先加 **`--dry-run`**。預設**不**更新 `last_max_mod_ms`；需與輪詢浮水印對齊時再加 **`--update-watermark`**。 |
| `./Tools/run compile-check` | `compileall` 快速語法檢查（`app` + `scripts`）。 |
| `./Tools/run stellar-sync-dry-run` | Stellar 輪詢一輪，不建票（見 **§6.6**）。 |
| `./Tools/run stellar-poll` / `stellar-automation` | Stellar→Jira 建票與常駐輪詢（**§6.6**）。 |
| `./Tools/run normalize-logo` | 裁切 Logo 留白並產生 **`assets/jjnet_header_logo.png`**；換 **`assets/jjnet_logo.png`** 後建議 **`--replace-master`**。 |
| `./Tools/run report` | Cortex XDR **月報 Word**（JJNET 底圖 **`reports/.cache/jjnet_watermark.jpg`**，頁首 anchor 置中；風險圓餅依 Cases 計數）。例：`--date 2026-05-21 --timezone Asia/Taipei`。 |
| `./Tools/git setup` / `check` / `push` | **測試 VM** push **整包**（Cortex + Stellar）到 GitHub |
| `./Tools/git setup-stellar` / `push-stellar` | **僅 Stellar 線** export 後 push 到另一個 GitHub repo（見 `./Tools/git help`） |

### 5.3 HTTP

- **`GET /health`** → `{"status":"ok"}`。
- **`GET /v1/sync/cortex-to-jira/status`** → 各來源與聚合同步狀態（若設 `SYNC_API_TOKEN` 需帶 token）。

---

## 6. 同步作業（正式開票）

### 6.1 單次（適合 cron）

```bash
./Tools/run poll
# 或薄轉發: ./poll_cortex_to_jira
```

### 6.2 常駐輪詢（固定間隔）

```bash
./Tools/run automation --interval 5
# 或: ./cortex_jira_automation --interval 5
```

- **輪詢間隔**（擇一，**CLI 優先**於 `.env`）：
  - **`--interval SEC`**：例如 `Tools/run automation --interval 5`
  - **`SYNC_AUTOMATION_INTERVAL_SECONDS`**：在 `.env` 設定後可執行 `Tools/run automation`（不帶參數），適合 systemd 只寫 `ExecStart=... automation`、間隔改 `.env` 即可
  - 不帶 interval 且未設 env → **只跑一輪**（等同 `poll`）
- **下限**：**`SYNC_AUTOMATION_MIN_INTERVAL_SECONDS`**（預設 **5**）。低於此值會拒絕啟動；更密輪詢會增加 Cortex／Jira 呼叫頻率，請留意限流與單輪耗時。
- 收到 **SIGTERM / SIGINT** 會優雅結束；**`systemctl stop`** 會送 SIGTERM，主服務 **`Restart=on-failure`** 不會在乾淨關閉後自動再啟**（與 `Restart=always` 不同）。

### 6.3 systemd：開機自啟 + 異常重啟 + Watchdog

**主服務** `ticket-api-cortex-jira.service`：

- **新路徑建議**：使用 **`sudo ./Tools/run install-host --with-systemd --with-watchdog`**（見 **§3.1**）會依實際專案目錄**產生** unit，不必手改範例內寫死的 `/opt/ticket-api`。以下為手動安裝時的說明。
- **`Restart=on-failure`**：程式**非 0 結束**（崩潰、未捕捉錯誤、被 SIGKILL 等）會自動重啟；**`RestartPreventExitStatus=2`**：設定錯誤（exit 2）不無限重啟。
- **`StartLimitBurst` / `StartLimitIntervalSec`**：短時間內連續失敗過多會暫停重啟，避免打爆 API。
- **日誌**：stdout/stderr **附加**到 **`/var/log/ticket_api.log`**（供看門狗用 **檔案修改時間** 判斷是否卡死）；即時查看 **`tail -f /var/log/ticket_api.log`**。可選 **`TICKET_API_AUTOMATION_LOG`** 覆寫路徑。安裝腳本會安裝 **`/etc/logrotate.d/ticket-api`**（`copytruncate`、保留 14 天）。若 **`sync cycle done`** 顯示 **`errors=N`**，下一行起會有 **`WARNING`**（含 **`sync error`**／可選 Jira **`response body`**），代表 Cortex 有撈到資料但建票失敗；請對照 **`JIRA_ISSUE_TYPE_NAME`**、必填欄位與本文件 Jira 小節。

**Watchdog**（建議一併啟用）：`ticket-api-cortex-jira-watchdog.timer` 約 **每 90 秒** 跑一次 **`ticket-api-cortex-jira-watchdog.service`**，腳本 **`scripts/systemd_watchdog_cortex_automation.sh`** 會：

1. 若主服務 **不是 active** → **`systemctl start`**。  
2. 若 **`/var/log/ticket_api.log`**（或 **`TICKET_API_AUTOMATION_LOG`**）不存在，或 **最後修改時間超過 `TICKET_API_AUTOMATION_STALE_SEC`（預設 300 秒）** → 視為卡死 → **`systemctl restart`** 主服務。

請依你的 **`--interval`** 調大 stale：例如輪詢 300 秒則在 **drop-in** 設 `Environment=TICKET_API_AUTOMATION_STALE_SEC=720`（必須大於「間隔 + 單輪最壞耗時」）。

**安裝步驟**（路徑以 `/opt/ticket-api` 為例，請改為實際專案根）：

```bash
# 若先前用 nohup 跑過，先停掉，避免雙重輪詢
pkill -f 'cortex_jira_automation.py' || true

cd /opt/ticket-api   # 專案根
chmod +x scripts/systemd_watchdog_cortex_automation.sh
sudo install -m 644 deploy/systemd/ticket-api-cortex-jira.service /etc/systemd/system/
sudo install -m 644 deploy/systemd/ticket-api-cortex-jira-watchdog.service /etc/systemd/system/
sudo install -m 644 deploy/systemd/ticket-api-cortex-jira-watchdog.timer /etc/systemd/system/
sudo touch /var/log/ticket_api.log
sudo install -m 644 deploy/logrotate/ticket-api /etc/logrotate.d/ticket-api

sudo systemctl daemon-reload
sudo systemctl enable --now ticket-api-cortex-jira.service
sudo systemctl enable --now ticket-api-cortex-jira-watchdog.timer
```

**確認**：

```bash
systemctl status ticket-api-cortex-jira.service --no-pager
systemctl list-timers 'ticket-api-cortex-jira-watchdog*' --no-pager
tail -f /var/log/ticket_api.log
```

**停用 watchdog**（主服務可保留）：`sudo systemctl disable --now ticket-api-cortex-jira-watchdog.timer`

### 6.4 Dry-run 與正式差異

| 模式 | Jira | 浮水印 `last_max_mod_ms:<source_id>` |
|------|------|----------------------------------------|
| `--dry-run` | 不建立、不寫 SQLite claim | 不進位 |
| 正式 | 建立並寫入 SQLite | 僅在**已同步略過**或**建票成功**時，依該筆 `modification_time` 更新（建票失敗不會把浮水印推過該筆） |

**並行**：`poll`、automation、`POST /v1/sync/.../run` 共用 **`data/sync_state.sqlite.lock`** 檔案鎖，避免雙重輪詢。若回傳 **`error: sync_lock`**，表示已有另一同步在跑。

**建票中斷**：正式建票前會在 SQLite 寫入 **`__pending__`**；若 Jira 已建但尚未寫入 key，下一輪會用 description 內 `XDR Incident ID:`（Cortex）或 **`Stellar Case ID:`**（Stellar）嘗試對回 Jira key 再寫入 SQLite。

### 6.5 依建立時間區間補開票（回填／測試）

輪詢（`poll` / automation）依 **`modification_time`** 與浮水印；若要在某段 **incident `creation_time`** 內一次性建票或先看 **`would_create`**：

```bash
./Tools/run sync-creation-range --date 2026-05-14 --dry-run
./Tools/run sync-creation-range --start 2026-05-01 --end 2026-05-14 --timezone Asia/Taipei --dry-run
# 正式建票（仍預設不進位 last_max_mod_ms）
./Tools/run sync-creation-range --date 2026-05-14
# 需與輪詢浮水印對齊時再加（請謹慎）
./Tools/run sync-creation-range --date 2026-05-14 --update-watermark
```

- 實作：`scripts/sync_cortex_creation_range_to_jira.py`（`app/sync/runner.py` 的 **`run_cortex_to_jira_sync_creation_range`**）。
- 未指定 **`--source-id`** 時，會對 **`config/cortex_sources.json`** 內**每一個**來源各查該建立日區間並建票（略過已在 SQLite 的 `(source_id, incident_id)`）。

### 6.6 Stellar Cyber → Jira（AIxSOC，平行線）

**獨立部署／獨立 Git repo**：`./Tools/run export-stellar-repo` 產生 **`stellar-jira/`**（僅 Stellar 線程式與設定，無 Cortex）。於該目錄 `git init` 後可推送到另一遠端；原始碼仍以本 monorepo 的 `app/stellar*` 為準，變更後需重新匯出。

與 Cortex **XSOC** 線分離：狀態庫 **`STELLAR_SYNC_STATE_DB`**（預設 `data/stellar_sync_state.sqlite`）、鎖檔 **`*.lock`** 獨立，不共用 Cortex 的 `data/sync_state.sqlite`。

| 指令 | 用途 |
|------|------|
| `./Tools/run stellar-verify` | Stellar API + Jira AIXSOC 連線。 |
| `./Tools/run stellar-sync-dry-run` | 一輪輪詢，不建票、不進位 `last_max_mod_ms:stellar`。 |
| `./Tools/run stellar-poll` | 一輪輪詢並建 Jira（略過已在 SQLite 的 case `_id`）。 |
| `./Tools/run stellar-automation` | 常駐：每 **`STELLAR_AUTOMATION_INTERVAL_SECONDS`**（預設 **30**）秒一輪—Stellar 新 case 建 Jira + 已連結票 Jira→Stellar 欄位回寫（**`STELLAR_AUTOMATION_JIRA_WRITEBACK`**）。 |
| `./Tools/run stellar-jira-dry-run --case-id <_id>` | 單筆預覽；加 **`--create`** 才建票。 |
| `./Tools/run stellar-darktrace-report` | **Darktrace 事件報表**（多租戶）：**`--tenant <source_id>`**、**`--product darktrace`**、**`--month YYYY-MM`** 或 **`--since-date` / `--until-date`**；輸出 `reports/stellar_darktrace_*.csv` / `.json`。租戶設定見 **`config/stellar_tenants.json`**（範例 `config/stellar_tenants.example.json`）。 |
| `./Tools/run stellar-darktrace-monthly` | **Darktrace 月報 Word**（多租戶，版型同 Cortex **`./Tools/run report`**）：**`--tenant`**、**`--product darktrace`**、**`--month YYYY-MM`** 或 **`--start` / `--end`**。 |

**環境變數**（見 `env.example`）：**`STELLAR_*`**（含 **`STELLAR_JIRA_PROJECT_KEY=AIXSOC`**）、**`STELLAR_POLL_SOURCE_ID`**、**`STELLAR_SYNC_LOOKBACK_MINUTES`**、**`STELLAR_SYNC_PAGE_SIZE`**、**`STELLAR_SYNC_MAX_PAGES`**。輪詢依 Stellar case **`modified_at`** 與 meta **`last_max_mod_ms:<STELLAR_POLL_SOURCE_ID>`**；dry-run 與正式差異同 **§6.4**（建票失敗不推過該筆浮水印）。

**單次（cron）**：

```bash
./Tools/run stellar-poll
```

**常駐（systemd）**：`deploy/systemd/ticket-api-stellar-jira.service`（日誌預設 **`/var/log/ticket_api_stellar.log`**）。

```bash
sudo install -m 644 deploy/systemd/ticket-api-stellar-jira.service /etc/systemd/system/
sudo touch /var/log/ticket_api_stellar.log
sudo systemctl daemon-reload
sudo systemctl enable --now ticket-api-stellar-jira.service
```

與 Cortex 主服務可並存；請勿對同一 Stellar case 同時跑多個 stellar-automation 實例（共用鎖檔）。

**地端正式機**：程式可自 GitHub `git clone`（測試 VM 用 **`./Tools/git push`** 上傳；**勿** commit `.env` 或 `stellar_sync_state.sqlite`）。clone 後 **`cp env.example .env`** 填正式 **`STELLAR_*`**，再 **§6.6** 驗證與 systemd。

**Jira → Stellar 回寫（Phase 2，Assignee / 事件狀態 / 嚴重程度）**

| 指令 / API | 用途 |
|------------|------|
| `./Tools/run stellar-writeback --issue-key AIXSOC-3 --dry-run` | 讀 Jira 欄位、比對 Stellar，預覽 PUT |
| `./Tools/run stellar-writeback --issue-key AIXSOC-3` | 正式 `PUT /cases/{_id}` |
| `POST /v1/webhooks/jira-stellar` | Jira Automation 觸發（需 API 常駐 `./serve_api`） |

- **Status 雙向**：**Jira Ticket Status** ↔ Stellar `status`（`config/stellar_jira_workflow_status_map.json`）。**Assignee 雙向**：Jira **Assignee** `emailAddress` ↔ Stellar **Assigned to**（`assignee_name` email）。不再以 **事件狀態** custom field 做狀態同步。
- **其他對照**：**`customfield_10057`** → `severity`；**Assignee** email → `assignee`；**`customfield_10201`** resolution tag → Stellar `tags`。
- **Comments**：`POST /cases/{id}/comments`，body `{"comment":"[Jira KEY] author: text"}`；以 SQLite meta 記錄已同步的 **`commentId`** 避免重複。
- **Case ID**：優先 `stellar_sync_state.sqlite`；否則描述 **`Stellar Case ID:`**。
- **認證**：**`STELLAR_WEBHOOK_TOKEN`** 或 **`SYNC_API_TOKEN`**；標頭 **`X-Stellar-Webhook-Token`** / **`X-Sync-Token`**。
- **Automation 欄位變更**：`{"issueKey":"{{issue.key}}"}`  
- **Automation 留言**：`{"issueKey":"{{issue.key}}","commentId":"{{comment.id}}","syncFields":false}`

---

## 7. HTTP API（營運常用）

| 方法與路徑 | 說明 |
|------------|------|
| `GET /health` | 存活。 |
| `GET/POST /v1/cortex/incidents/by-date-range` | 依建立日區間查 Cortex；可 **`?source_id=`** 指定租戶；若設 **`SYNC_API_TOKEN`** 需 **`X-Sync-Token`**。 |
| `POST /v1/sync/cortex-to-jira/run?dry_run=false|true` | 執行同步；若設 **`SYNC_API_TOKEN`** 需 **`X-Sync-Token`**。 |
| `GET /v1/sync/cortex-to-jira/status` | 讀取 SQLite meta 與連結筆數；若設 **`SYNC_API_TOKEN`** 需 **`X-Sync-Token`**。 |
| `POST /v1/webhooks/jira-stellar` | Jira → Stellar 回寫（assignee / 事件狀態 / 嚴重程度）；見 **§6.6**；需 **`STELLAR_WEBHOOK_TOKEN`** 或 **`SYNC_API_TOKEN`**。 |

同步回傳若含 **`truncated: true`**，表示單輪輪詢已達分頁上限（預設約 `SYNC_PAGE_SIZE × SYNC_MAX_PAGES` 筆），可調大 **`SYNC_PAGE_SIZE`**、**`SYNC_MAX_PAGES`**（Stellar：**`STELLAR_SYNC_MAX_PAGES`**）並再跑一輪。

啟動 API：

```bash
./serve_api
# 預設 0.0.0.0:8000，可用 HOST、PORT 環境變數覆寫
# 若未設 SYNC_API_TOKEN，啟動時會 log WARNING（/v1/sync 與 /v1/cortex 無需 X-Sync-Token）
```

---

## 8. 狀態資料庫與升級

- **Cortex 線**：預設 `data/sync_state.sqlite`（**務必納入備份**）。
- **Stellar 線**：預設 `data/stellar_sync_state.sqlite`（**`STELLAR_SYNC_STATE_DB`**；與 Cortex DB 分離，同樣使用 `incident_jira` 表與 `last_max_mod_ms:<source_id>` 浮水印，預設 `source_id` 為 **`stellar`**）。
- **表 `incident_jira`**：主鍵 **`(source_id, incident_id)`**，避免多租戶 incident 編號重疊誤判。
- **Meta 鍵**：每來源浮水印為 **`last_max_mod_ms:<source_id>`**；同步摘要可為 **`last_sync_*:<source_id>`** 及頂層聚合欄位。
- **自舊版升級**：首次啟動會將舊表遷移並把舊浮水印寫入 **`last_max_mod_ms:<CORTEX_DEFAULT_SOURCE_ID>`**。若過去邏輯上已有自訂 id，請在**第一次**跑新版本前設好 **`CORTEX_DEFAULT_SOURCE_ID`**。

---

## 9. 備份與還原

**建議備份**

- `.env`（或改為由 Secret Manager 注入時，備份該流程與金鑰版本）。
- `data/sync_state.sqlite`（避免重複建票或浮水印錯亂）。
- `config/cortex_sources.json`（若使用）、`config/cortex_jira_field_map.json`。

**還原後**：確認檔案擁有者與權限與執行帳號一致；必要時執行一次 **`./Tools/run verify-e2e`**。

---

## 10. 常見問題

### Cortex HTTP 401

- 確認 **`CORTEX_API_KEY_ID`** 為主控台「API Key ID」、**`CORTEX_API_KEY`** 為完整密鑰。
- Advanced 金鑰需 **`CORTEX_AUTH_TYPE=advanced`**。

### Jira 建票失敗 / 欄位錯誤

- 執行 **`./verify_field_map`**；自訂欄位以 **`cortex_jira_field_map.json`** 指定 `customfield_*`。
- **`JIRA_ISSUE_TYPE_NAME`** 須與 Jira UI 完全一致（含大小寫、空格、符號）。
- 若 **`errors[].body.errors`** 出現 **`Specify a valid 'id' or 'name' for …`**（單選）：對照檔用 **`_jira_option_by_name`**，送 **`{"name":"…"}`**。若出現 **`Specify a valid value`**：改列 **`_jira_option_by_value`**，送 **`{"value":"…"}`**（兩者勿重複列同一 `customfield_*`）。**選項字串須與 Jira 完全一致**；程式僅對英文單詞做首字大寫（`high`→`High`），若 Jira 為中文選項需另擴對照或改 Jira 選項文字。
- 若出現 **`must be a string`**（日期／時間類自訂欄位）：Cortex 常給毫秒時間戳（數字），請把該欄 **`customfield_*`** 列入 **`_jira_datetime_string_ms`**，程式會轉成 Jira 可接受的日期字串。
- 若自訂欄在 Jira 為**短文字／段落**、但 Cortex 送的是**數字**（例如計數）：把該 **`customfield_*`** 列入 **`_jira_plain_string_value`**，程式會改送字串（見 **`config/cortex_jira_field_map.example.json`**）。
- **案件編號**（`customfield_10060` 等）：由 middleware 產生 **`XSOC-{客戶代號}-{yymmdd}-{001}`**（非 Cortex `incident_id`）。**`001` 為當日流水號**，每客戶代號每天從 001 起算、遞增至 002、003…（三位數，仍依 `SYNC_CASE_ID_TIMEZONE` 換日重置）。客戶代號：多租戶在 **`cortex_sources.json`** 的 **`customer_code`**；單租戶用 **`CORTEX_CUSTOMER_CODE`**。序號存在 SQLite `meta`（`case_seq:JJ:260623`）；**`--dry-run` 不消耗序號**。環境變數：**`SYNC_CASE_ID_PREFIX`**、**`SYNC_CASE_ID_TIMEZONE`**、**`SYNC_CASE_ID_JIRA_FIELD`**。Cortex **`incident_id`** 僅寫入票內描述 **XDR Incident ID**。
- **Request Type（JSM）**：建票時寫入 **`customfield_10010`**，值為 **`portalKey/requestTypeKey`**（例如 威脅告警/XDR → `安全警報/事件`）。設定 **`JIRA_SERVICE_DESK_ID=2`** 可依 **`JIRA_ISSUE_TYPE_ID`** 自動解析，或設 **`JIRA_REQUEST_TYPE_VALUE`**；`./Tools/run field-map` 會列出各 issue type 對應字串。以 `/rest/api/3/issue` 建票若未帶此欄位，Jira 畫面上 Request Type 會是空白。
- **告警名稱**：Cortex alert **`name`**（**`get_incident_extra_data`**），建票前取**第一個**去重後的名稱寫入 **`event_name`** → Jira **`customfield_10122`（告警名稱）**；以 ADF 送出（textarea；預設 **`SYNC_FETCH_EVENT_NAME=true`**）。
- **遏制行動**：Cortex **Action** 在 **alert**（同一筆 **`get_incident_extra_data`**），彙整為 **`alert_actions`** → Jira **`customfield_10074`**（預設 **`SYNC_FETCH_ALERT_ACTIONS=true`**）。兩者任一為 true 即打一次 extra API；兩者皆 false 則不額外打 API。
- **受影響主機／使用者**、**MITRE Tactics／Techniques**、**遏制行動**（Cortex → **`_jira_multiline_from_list`**）：對照檔映射後以 **ADF** 建票（勿送純字串；錯誤 *not valid Atlassian Document Format* 表示需 ADF）。`hosts` 取 `hostname:agent_id` 的 hostname；`users` 去重 `HOST\\account` 前綴（`field-map` 可預覽）。

### 多租戶找不到來源

- HTTP／腳本使用 **`source_id`** 須與 `cortex_sources.json` 內一致；未指定時預設**陣列第一筆**。

### systemd 不斷重啟

- **`journalctl -u ticket-api-cortex-jira.service -n 100 --no-pager`**
- 設定錯誤時程序可能以 exit code **2** 結束；unit 內 **`RestartPreventExitStatus=2`** 可避免無限重啟迴圈。

### 想強制重新處理某 incident

- 需營運判斷：從 **`incident_jira`** 刪除對應列會讓下次輪詢再次嘗試建票（可能產生重複 Jira 單，請搭配 Jira 端查重流程）。

---

## 11. 安全與金鑰

- 日誌與說明文件**勿**貼上完整 API token。
- 金鑰外洩時：於 Cortex / Atlassian **撤銷並輪替**，並更新 `.env` 或 JSON 內 `${VAR}` 指向的變數。
- 若啟用 **`SYNC_API_TOKEN`**，僅授權主機或自動化可帶 **`X-Sync-Token`** 觸發同步。

---

## 12. 變更後建議自檢

1. `./Tools/run verify-e2e`
2. 必要時 `./Tools/run sync-dry-run` 檢查 JSON 內 `sources` 與 `would_create`
3. `./Tools/run compile-check`
4. 正式開票小批量驗證後再交給 cron／systemd

---

文件版本：與目前程式庫行為一致；若新增功能請同步更新本檔「目錄與 API」小節。
