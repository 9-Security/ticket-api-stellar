# ticket-api

SOC 中介層：**Cortex XDR** → Jira **XSOC**；平行線 **Stellar Cyber** → Jira **AIxSOC**（`STELLAR_*`、§6.6）。設定見 **`env.example`**；工程入口 **`Tools/run`**；維運 **`docs/MAINTENANCE.md`**；擴充 **`docs/DEVELOPMENT.md`**。

---

## 給 AI Agent 的一句話提示（複製貼上即可）

將下面整段貼到新對話的第一則訊息，可讓 Agent 依序載入關鍵脈絡（請把 `<REPO>` 換成實際路徑，例如 `/opt/ticket-api`）：

```
你在維護 Python 專案 ticket-api（路徑 <REPO>）：FastAPI + httpx；Cortex XDR→Jira XSOC（cortex_sources.json、sync_state.sqlite）；Stellar Cyber→Jira AIxSOC（STELLAR_*、stellar_sync_state.sqlite）。請先唯讀閱讀並遵守：<REPO>/.cursor/rules/ticket-api-docs-sync.mdc（變更程式須同步更新文件）、<REPO>/docs/DEVELOPMENT.md、<REPO>/docs/MAINTENANCE.md、<REPO>/env.example、<REPO>/Tools/README.md、<REPO>/app/main.py；Secrets 只在 .env。之後再依使用者任務改程式或文件。
```

單機常用路徑已寫死時，可把 `<REPO>` 直接換成 **`/opt/ticket-api`**（或你的 clone 目錄）。

---

## 本機常用指令

| 指令 | 說明 |
|------|------|
| `./Tools/run help` | 驗證／同步／fetch／**install-host** 等子指令說明 |
| `./Tools/run verify-e2e` | 連線 + 欄位對照（非阻斷）+ 同步 dry-run |
| `sudo ./Tools/run install-host --with-systemd --with-watchdog` | 新 VM：依 `docs/MAINTENANCE.md` **§3.1** 一鍵安裝 |
| `./serve_api` | 啟動 HTTP API（預設 `0.0.0.0:8000`） |
| `./Tools/run export-stellar-repo` | 匯出獨立 **Stellar→Jira** 專案到 `stellar-jira/`（可另開 Git repo） |

詳見 **`docs/MAINTENANCE.md`** 與 **`Tools/README.md`**。
