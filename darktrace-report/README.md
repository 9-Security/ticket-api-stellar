# darktrace-report（地端獨立專案）

直連 **Darktrace Threat Visualizer API** 產出月報，不依賴 Stellar Cyber 或 ticket-api 雲端連線。

適用情境：Darktrace 為地端設備，報表程式需部署在可連線 Darktrace 的 Windows / Linux 主機上執行。

## 功能

| 輸出 | 說明 |
|------|------|
| **Word 月報** | `reports/Darktrace_Monthly_Report_YYYY-MM_*.docx` |
| **圖表** | Model Alert 等級/分數、AI Incident、Investigation 四類統計 |
| **CSV** | Model Breaches 明細 |
| **JSON** | API 原始回傳（除錯/留存） |

### API 端點（依 Darktrace API Guide）

| 統計 | Darktrace API |
|------|----------------|
| Model Alerts 等級 + 分數 | `GET /modelbreaches`（`model.category`、`score`） |
| AI Incidents Critical/Suspicious | `GET /aianalyst/groups`（`groupCategory`） |
| Investigations Positive/Negative | `GET /aianalyst/incidentevents`（`outcome` 欄位或推論） |

認證：**HMAC-SHA1**（`DTAPI-Token` / `DTAPI-Date` / `DTAPI-Signature`），Token 於 Threat Visualizer **System Config → API Token** 建立。

## 快速開始（Linux）

```bash
cd darktrace-report
bash setup.sh
# 編輯 .env：DARKTRACE_BASE_URL、PUBLIC/PRIVATE TOKEN
./run.sh verify
./run.sh monthly --start 2026-05-01 --end 2026-05-31 --timezone Asia/Taipei
```

## 快速開始（Windows）

```powershell
cd darktrace-report
powershell -ExecutionPolicy Bypass -File setup.ps1
# 編輯 .env
run.bat verify
run.bat monthly --start 2026-05-01 --end 2026-05-31
```

## 環境變數（`.env`）

見 `env.example`：

- `DARKTRACE_BASE_URL` — 例：`https://darktrace-dt12088-01.customer.local`（勿加尾隨路徑）
- `DARKTRACE_PUBLIC_TOKEN` / `DARKTRACE_PRIVATE_TOKEN`
- `DARKTRACE_TLS_VERIFY` — 內部自簽憑證可設 `false`
- `REPORT_CLIENT_NAME`、`REPORT_TIMEZONE`、`REPORT_OUTPUT_DIR`

## 目錄結構

```
darktrace-report/
├── run.sh / run.bat      # 入口
├── setup.sh / setup.ps1
├── env.example
├── darktrace_report/     # 程式庫（client、fetch、stats、charts、docx）
├── scripts/
│   ├── generate_monthly_report.py
│   └── verify_connection.py
└── reports/              # 輸出
```

## 與 ticket-api 的關係

- **ticket-api** 的 `stellar-darktrace-monthly`：經 Stellar Cases API（雲端可達時）
- **本專案**：經 Darktrace 原生 API（地端直連，資料較完整）

兩者可並存；月報版型類似，資料來源不同。

## 疑難排解

| 問題 | 處理 |
|------|------|
| HTTP 401 | 檢查 Public/Private Token、主機時間是否 UTC 同步 |
| SSL 錯誤 | `.env` 設 `DARKTRACE_TLS_VERIFY=false`（僅內網測試） |
| Investigations 全為 Negative | API 若無 `outcome` 欄位，程式以 `groupCategory` 推論；請對照 Darktrace API Guide 調整 `stats.py` |

請將 `Darktrace_API_Guide.pdf` 中與本機版本不符的端點參數，回報後可再微調 `darktrace_report/fetch.py`。
