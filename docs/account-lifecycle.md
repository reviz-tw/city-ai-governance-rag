# 會員申請、同意與個人資料管理

## 已實作行為

所有已驗證的 Google 帳號可提出註冊申請，**必須由管理員核准後才能使用**。先以 Google 驗證身分。首次申請或已啟用帳號尚未同意目前版本時，系統才顯示使用條款與個資告知，兩項都勾選並確認後繼續。後端驗證 audience、email_verified、email 與 subject；不信任前端傳入的角色或身份資料。

首次申請同時建立停用的 reader 帳號、Google 身份綁定、同意紀錄及 pending 註冊申請。回應 HTTP 202，清除網站 cookie，不發放 session / MCP 憑證。重新以相同 Google 身份登入可查詢自己的申請狀態及審核回覆。管理員從「工具 → 帳號管理 → 帳號申請」審核，填寫回覆後核准或駁回。核准只授予 reader；編輯與管理權由既有角色管理另外授予。未核准者無法存取研究資料、其他申請或個人 MCP 憑證。

現有已啟用帳號保留原角色，，系統從 `account_profiles` 讀取同意版本與時間，並在 `account_consents` 保留歷次同意紀錄。已同意目前兩項版本的使用者可直接登入。舊 cookie 沒有 session generation 會失效；不會把既有登入或使用推定成同意。這次變更需安排登入更新公告；未取得同意的既有帳號所排程的 Docling 工作，需在重新登入後依作業狀態重試。

## 准入規則

`REGISTRATION_OPEN=true` 僅於首次建立 registration_policy 時初始化成開放申請。往後以資料庫設定為準，不因重啟覆寫管理者設定。

管理員可停止新申請，或限制完整 email / exact domain。網域不自動涵蓋子網域，不接受 `*`。無論名單或網域是否匹配，仍須經管理員核准。現有帳號的存取不因新申請規則變更而自動取消。管理者變更規則須帶 revision，過期畫面回應 409。

## 個人頁與申請

「個人帳號」顯示 Google email、subject、顯示名稱、角色及同意歷程。顯示名稱來自 Google，不作授權依據。條款正式文字位於 `backend/app/policies/account-v1.json`，提供中英文告知；六種介面語言提供控制文字，其他語言可閱讀中英文告知。

使用者可以提出一件待處理申請，類型為停用或個人資料刪除；pending 狀態可以由本人取消。管理員查看並核准或駁回，審核回覆必填。本人不得核准自己的停用，最後一位啟用管理員不能停用。停用與審核保留稽核紀錄。

核准停用會立即撤銷 MCP token 並遞增 session_generation。每次請求檢查帳號狀態，之後即使重新啟用帳號，舊 cookie 仍無法恢復使用，須重新登入。MCP 長連線的工具執行會重新檢查帳號與同意狀態。

## 個人資料刪除範圍

核准刪除先停用，再移除本人對話、摘要及個人 chart / pdf / pptx / translation 工作與物件。執行中對話或工作尚有租約時，申請保留 processing，由既有 `/internal/cleanup` OIDC 排程繼續處理。物件刪除失敗不得標為 completed；停用持續生效，清理可重試。

研究文件、草稿、發布歷史、索引／Docling 研究處理工作不隨個人資料刪除，繼續由管理者依研究資料權責管理。必要的准入 tombstone、身份綁定、同意紀錄、申請回覆及安全稽核保留。不得將此流程稱為全部資料立即刪除。管理者必須在回覆中說明保留資料及理由；備份還原時須重新套用已完成刪除的申請，防止舊資料復活。Google Drive 副本由本人管理。

管理端原有 DELETE 帳號操作改為保留停用 tombstone，避免開放申請後讓已移除帳號自動重新啟用。它不代替個人資料刪除申請。

## 稽核保存與封存

安全事件持續寫入 DB 與結構化日誌。預設每 300 秒累積 10 次登入、准入或 token 失敗時，跨實例共享計數產生一次 `auth.failure_spike`，附 WARNING 嚴重度；不以可偽造的 X-Forwarded-For 實施 IP 封鎖。告警通知通道需由維運配置。

`AUDIT_RETENTION_DAYS=365`（最低 60）控制線上 DB 保存期。只在設定 `AUDIT_ARCHIVE_BUCKET`，且該私有 bucket 已強制禁止公開存取、鎖定足夠長保留期限時封存到期紀錄。每批最多 1,000 筆，驗證各事件 hash、以內容 hash 命名、禁止覆寫、讀回驗證後才刪除 DB 副本。無合格封存、資料校驗不符或上傳錯誤時保留 DB。封存物件繼續受 bucket 保留期限保護。

`TRANSLATION_DIAGNOSTIC_RETENTION_DAYS=30` 僅清理失敗翻譯診斷樣本；不刪除持久譯文、原始文件、對話或發布歷史。發布紀錄持續保存且至少 60 天，沒有 60 天自動刪除。

## 部署及驗證

首次部署由 `store.initialize()` 建立新資料表，沒有把舊帳號自動記為已同意。應先備份 DB，再用候選 revision 驗證及切換流量。回復舊程式不刪除新資料表；須保持封存與刪除紀錄，不能以回復程式恢復被撤銷的帳號。

本機驗證：`PYTHONPATH=backend .venv/bin/python -m pytest -q backend/tests/test_membership.py backend/tests/test_retention.py`；前端：在 web 執行 `npm test`、`npm run build`。正式 Google 登入、通知接收、封存 bucket 與復原演練須另附實際結果。
