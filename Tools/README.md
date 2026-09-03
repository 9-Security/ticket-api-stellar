# Tools（工程驗證與維運）

建議從專案根目錄執行：

```bash
./Tools/run help
./Tools/run verify-e2e
```

根目錄的 `verify_e2e`、`verify_connections`、`poll_cortex_to_jira` 等腳本為**薄轉發**，實際邏輯集中於 **`Tools/run`** 與 **`scripts/*.py`**。

| 指令 | 說明 |
|------|------|
| `verify-e2e` | 連線 → 欄位對照（非阻斷）→ 同步 dry-run |
| `connections` | 多 Cortex `source_id` + Jira 認證 |
| `field-map` | `verify_cortex_jira_fields.py`（可 `--source-id` 等） |
| `sync-dry-run` | 同步一輪，不建票、不進位浮水印 |
| `poll` | 單次同步（可加 `--dry-run`） |
| `automation` | 常駐輪詢（`--interval` ≥ **`SYNC_AUTOMATION_MIN_INTERVAL_SECONDS`**，預設 5） |
| `fetch` | 依日期區間拉 Cortex incidents |
| `sync-creation-range` | 依建立日區間走與 `poll` 相同的建票邏輯（可加 `--dry-run`） |
| `normalize-logo` | 產生 **`assets/jjnet_header_logo.png`**（頁首用）；加 **`--replace-master`** 會一併裁切更新 **`assets/jjnet_logo.png`** |
| `report` | Cortex XDR 月報 Word（MITRE：`[TAxxxx] · Txxxx.xxx`；§三 **Top 10**；需連線拉 Issues/Cases） |
| `install-host` | 新主機一鍵安裝（`deploy/install_middleware_host.sh`，`--help`） |
| `compile-check` | `compileall` 快速語法檢查 |
| `notify-test` | 發送一封 SOC 通知測試信（需 `SOC_NOTIFY_*` / `SMTP_*`） |
| `stellar-case` | Stellar：查一筆 Case |
| `stellar-verify` | Stellar API + Jira AIXSOC 連線 |
| `stellar-detail` | Case bundle（alerts、observables、activities、summary） |
| `stellar-jira-dry-run` | Stellar→Jira 預覽；`--create` 才建票 |
| `stellar-sync-dry-run` | Stellar 輪詢一輪，不建票、不進位浮水印 |
| `stellar-poll` | Stellar 輪詢一輪並建 Jira（AIxSOC） |
| `stellar-automation` | 常駐：Stellar 新 case 建票 + Jira→Stellar 狀態回寫（預設 30s，`STELLAR_AUTOMATION_JIRA_WRITEBACK`） |
| `stellar-writeback` | Jira→Stellar：`--issue-key`；`--dry-run` 預覽 PUT |
| `notify-test` | SOC 建票通知測試信（`stellar-jira` 匯出亦含；預設 Stellar 格式） |
| `stellar-darktrace-report` | Stellar **Darktrace** 事件報表（多租戶：`--tenant`、`--product darktrace`、`--month` 或日期區間；輸出 `reports/stellar_*.csv` / `.json`） |
| `stellar-darktrace-monthly` | Stellar **Darktrace 月報 Word**（多租戶：`--tenant`、`--product`、`--month` 或 `--start`/`--end`） |
| `export-stellar-repo` | 匯出獨立 **stellar-jira/** 目錄（含月報模組、多租戶設定範例；不含 Cortex） |
| `git` | 測試 VM → GitHub：`push`（整包）或 **`push-stellar`**（僅 Stellar 線）；見 `./Tools/git help` |
| `serve` | 啟動 FastAPI（等同 `./serve_api`） |

**環境重建**：`bash Tools/setup_env.sh`

詳細維運說明見 **`docs/MAINTENANCE.md`**（**小節 4.3.1：新增 Cortex XDR 來源**）。程式擴充與模組說明見 **`docs/DEVELOPMENT.md`**。
