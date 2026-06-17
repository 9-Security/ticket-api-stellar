# ticket-api-stellar

**Stellar Cyber → Jira AIxSOC** 中介層（不含 Cortex XDR 線）。

- 設定：`env.example`（由 `env.stellar.example` 產生）
- 工程入口：`./Tools/run`
- 維運：`docs/MAINTENANCE.md`

## 常用指令

```bash
cp env.example .env          # 填 STELLAR_*、JIRA_*
bash Tools/setup_env.sh
./Tools/run stellar-verify
./Tools/run stellar-sync-dry-run
./Tools/run stellar-poll
./Tools/run stellar-automation
```

常駐：`deploy/systemd/ticket-api-stellar-jira.service`
