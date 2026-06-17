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

日誌：`/var/log/ticket_api_stellar.log`

## Webhook（可選）

`./serve_api` 後 `POST /v1/webhooks/jira-stellar`（需 `STELLAR_WEBHOOK_TOKEN` 或 `SYNC_API_TOKEN`）。

## 安全

機密僅放在 `.env`，勿提交 Git。
