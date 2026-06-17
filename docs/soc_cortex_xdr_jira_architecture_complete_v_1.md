# Cortex XDR → Middleware → Jira SOC Ticket System 完整架構

## 架構目標

建立自動化 SOC Ticket 系統：

```text
Cortex XDR Alert
    ↓
Middleware / Integration Layer
    ↓
Case / Dedup / Triage
    ↓
Jira Service Management
    ↓
SOC L1 / L2 Workflow
```

核心原則：

- Cortex XDR = Detection Source
- Middleware = SOC Brain
- Jira = Human Workflow Platform
- Middleware DB = Source of Truth

---

# 一、完整資料流

```text
Cortex XDR REST API
        ↓
Collector Service
        ↓
Raw Incident Storage
        ↓
Triage Engine
        ↓
Dedup Engine
        ↓
Case Manager
        ↓
Jira Connector
        ↓
SOC Queue
        ↓
SOC Analyst
```

---

# 二、Cortex XDR API層

使用官方 REST API：

主要 API：

```text
Get all Incidents
Get Extra Incident Data
Get all Alerts
Update Incident
```

第一版流程：

```text
1. Poll Cortex API
2. Get all Incidents
3. Save raw JSON
4. Get Extra Incident Data
5. Save raw JSON
6. Push to Middleware
```

官方 Incident 常見欄位：

```json
{
 "incident_id":12345,
 "creation_time":1564594008755,
 "modification_time":1566339537617,
 "status":"new",
 "severity":"high",
 "description":"alerts detected",
 "alert_count":6,
 "host_count":2,
 "user_count":1,
 "assigned_user_mail":""
}
```

禁止直接解析所有欄位。

原始 JSON 必須完整保存。

---

# 三、Middleware（核心）

Middleware 不只是 relay。

負責：

|功能|用途|
|---|---|
|API Polling|撈 Cortex 事件|
|Raw 保存|保存完整 JSON|
|Normalize|欄位正規化|
|Dedup|避免重複開單|
|Case Manager|建立內部案件|
|Severity Mapping|轉 Jira priority|
|Retry|API失敗重試|
|Audit|保留處理紀錄|
|Jira Integration|建單/更新|

---

# 四、Middleware DB

不要把 Jira 當資料庫。

真正主資料源：

```text
PostgreSQL
```

建議資料表：

```text
raw_incidents
raw_incident_extra
cases
case_alerts
jira_mapping
processing_logs
```

## raw_incidents

```text
id
incident_id
severity
status
creation_time
raw_json
received_at
```

## raw_incident_extra

```text
id
incident_id
raw_json
received_at
```

## cases

```text
case_id
source
source_incident_id
severity
priority
status
title
first_seen
last_seen
created_at
```

## jira_mapping

```text
case_id
incident_id
jira_key
jira_id
created_at
```

---

# 五、Dedup Engine

第一版：

```text
source + incident_id
```

例如：

```text
cortex_xdr:123456
```

第二版：

```text
source
alert_type
hostname
username
time_window
```

避免：

```text
同事件重複開 Jira
```

---

# 六、Case Manager

不要使用 Jira 當 Case ID。

建立：

```text
CASE-2026-000001
```

Case狀態：

```text
New
Open
L1 Triage
Investigating
Escalated
Containment
Resolved
Closed
False Positive
Duplicate
```

---

# 七、Jira 定位

Jira：

```text
Human Workflow Platform
```

不是：

```text
Security Data Lake
Correlation Engine
```

---

# 八、Jira 專案設定

Project：

```text
SOC
```

Project Type：

```text
IT Service Management
```

Work Type：

```text
[System] Incident
```

---

# 九、Request Types

建立：

```text
Malware Detection
Credential Dumping
Suspicious PowerShell
Lateral Movement
Ransomware Behavior
C2 Beaconing
Suspicious Login
Data Exfiltration
Generic XDR Incident
```

如果無法判斷：

```text
Generic XDR Incident
```

---

# 十、Jira Custom Fields

第一版只保留必要：

|Jira欄位|來源|
|---|---|
|Case ID|Middleware|
|Source|Middleware|
|XDR Incident ID|Cortex|
|Severity|Cortex|
|Status|Cortex|
|Detection Time|Cortex|
|Alert Count|Cortex|
|Host Count|Cortex|
|User Count|Cortex|

暫不建立：

```text
Risk Score
MITRE Technique
Recommendation
Customer
Dedup Key
Correlation Group
```

---

# 十一、Jira Queue

SOC L1 Queue

```jql
status in (Open,"In Progress")
ORDER BY created DESC
```

Critical Alerts

```jql
priority in (High,Highest)
AND status != Closed
ORDER BY created DESC
```

L2 Queue

```jql
status = Escalated
ORDER BY created DESC
```

---

# 十二、Ticket格式

Summary：

```text
[Cortex XDR][High] Incident 12345
```

Description：

```markdown
Case ID: CASE-2026-000001
Source: Cortex XDR
Incident ID:12345
Severity:High
Alert Count:6
Host Count:2

SOC Actions:
1.Review incident
2.Validate hosts
3.Check duplicates
4.Escalate if needed
```

---

# 十三、技術堆疊

MVP：

```text
Python FastAPI
PostgreSQL
Redis
Docker
Celery
Nginx
```

部署：

```text
docker-compose
 ├ api-service
 ├ worker
 ├ scheduler
 ├ postgres
 ├ redis
 └ nginx
```

---

# 十四、開發順序

Step1:

```text
完成 Jira 基礎設定
```

Step2:

```text
完成 Cortex API Collector
```

Step3:

```text
保存 Raw JSON
```

Step4:

```text
Case Manager
```

Step5:

```text
Jira API 建單
```

Step6:

```text
Dedup
```

Step7:

```text
通知與Queue
```

---

# 最終架構

```text
Cortex XDR
    ↓
Middleware
    ├ Raw Store
    ├ Dedup
    ├ Case Engine
    ├ Audit
    └ Jira Connector
            ↓
Jira
    ↓
SOC L1/L2
```

