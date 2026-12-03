# GCP 交付環境核對

日期：2026-12-03，臺灣時間。來源：以使用者開啟的 GCP Console／Cloud Shell 讀回設定；不記錄 secrets。下列「已確認」只適用列出的事實。

| 項目 | 已確認結果 | 證據入口 |
|---|---|---|
| GitHub CI/CD | main commit `724974d3794a7083d6a3c11eae3cd726d8cd04ca`，trigger `city-rag-backend-dev-trigger`，build 成功 | [Cloud Build](https://console.cloud.google.com/cloud-build/builds;region=asia-east1/ce503db8-b0c4-4e79-97b7-a31597b7de7c?project=tdf-ocf) |
| 上線 revision | `city-rag-backend-dev-b-ce503db8-b0c4-4e79-97b7-a31597b7de7c` Ready，100% 流量 | `gcloud run services describe` 選取 status 與服務帳號 |
| 公開登入頁 | 六語選單、中英文告知、未預勾同意、管理員核准規則；讀取時無 console error／warn | [固定網站](https://city-rag-backend-dev-wvswpuk2tq-de.a.run.app/) |
| Cloud SQL | PostgreSQL 17；每日自動備份、保留 7 份；最新 12/03 04:01:59 完成；asia 多地區備份；PITR 停用 | [備份](https://console.cloud.google.com/sql/instances/city-governance-postgres/backups?project=tdf-ocf) |
| 清理排程 | `city-governance-cleanup` Enabled，`15 * * * *` Asia/Taipei，09:15:05 成功，目標 `/internal/cleanup` | [Scheduler](https://console.cloud.google.com/cloudscheduler?project=tdf-ocf) |
| 新稽核封存 | `tdf-ocf-city-governance-audit`；ASIA-EAST1；uniform access=true、public_access_prevention=enforced、retentionPeriod=31536000、isLocked=true | [Bucket](https://console.cloud.google.com/storage/browser/tdf-ocf-city-governance-audit?project=tdf-ocf) |
| 告警政策 | `projects/tdf-ocf/alertPolicies/9047434978695801644`，enabled=true，登入失敗突波與稽核異常過濾條件 | [Alerting](https://console.cloud.google.com/monitoring/alerting?project=tdf-ocf) |
| 通知管道 | `projects/tdf-ocf/notificationChannels/8666403174964695182`，email `hcchien@reviz.tw`，已綁定政策 | `gcloud beta monitoring channels create` 與政策讀回 |
| 通知測試 | `city-governance-handover-test` 日誌已寫入，test=true，test_id=`handover-20261203-1002`，訊息說明非實際攻擊 | 寫入結果 `Created log entry.`；郵件送達待收件人確認 |
| IAM 現況 | compute runtime 原有專案層 storage.admin／storage.objectAdmin，本次未新增權限 | 專案 IAM 唯讀查詢；尚非最小權限配置 |

封存使用設定在本次 build 之後才加入 `infra/env.dev.yaml`，須透過後續 CI/CD 發布並確認。365 天鎖定經使用者明確核准；不得縮短／解除。沒有為測試刪除真實稽核或發布歷史。

尚未驗證：使用者實際同意及 Google 登入後操作、Google Slides 完整匯出、封存到期批次上傳／DB 移除、備份還原演練、TLS 專項掃描、滲透、防毒／防火牆部署、完整供應鏈清冊、正式訓練與驗收。不得以本紀錄聲稱全部交件條件已完成。
