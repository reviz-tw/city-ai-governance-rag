# Docling 文件解析與切片

Docling 2.154.0／docling-core 2.108.0 在獨立 worker 執行；網站不安裝 PyTorch 或 OCR 模型。`HybridChunker` 依文件元素、標題、表格結構切片，再以 token 上限拆分或合併。使用 cl100k_base tokenizer 作為明確的切片預算（不是 Vertex embedding tokenizer 的精確替代），預設 768 tokens。原文引用為文件元素範圍，PDF 額外保留頁碼與 bounding box；不宣稱每個拆片有精確的字元位置。

## 2026-11-27 OCR 來源替換（程式已修改，待建置部署驗證）

RapidOCR 使用 PaddleOCR 衍生模型，不符合本專案不得使用中國模型的限制。
改用 `TesseractCliOcrOptions`，由 Debian 套件提供 Tesseract 與官方 tessdata_fast 的
`eng`、`chi_tra`、`chi_sim` 模型，保留英文、繁中與簡中辨識。
辨識語言不代表模型開發來源；其他語言尚未納入此 OCR 設定。

- [Tesseract README](https://github.com/tesseract-ocr/tesseract/blob/main/README.md)：
  起源 HP 英國／美國，2006–2017 由 Google 開發，其後社群維護；Apache-2.0。
- [tessdata_fast README](https://github.com/tesseract-ocr/tessdata_fast/blob/main/README.md)：
  Tesseract 官方模型庫，說明 Debian 的語言套件對應與 Apache-2.0 授權。
- [Docling Slim](https://pypi.org/project/docling-slim/2.154.0/)：改安裝選定功能，
  不使用會隱含安裝 RapidOCR 的 `docling`／`standard` 套件組合。

Python 鎖定清單移除 `docling` 包裝套件與 `rapidocr`，並為 Pillow 13 安全修補同步更新
Docling Slim 2.154.0、Core 2.108.0、Parse 7.28.0、IBM Models 4.0.5、doclang 0.10.1。
已核對官方相依條件；完整容器建置須通過安裝、`pip check` 與實際 OCR smoke test。
容器不再下載 RapidOCR 模型，明確選用 Tesseract，不自動切換 OCR。
未啟用程式碼／公式／圖片生成模型或外部插件，預載後設 `HF_HUB_OFFLINE=1`。

`verify_runtime.py` 阻擋舊 OCR 套件／模型目錄、確認三個語言模型存在，並在映像檔
`/opt/docling/ocr-manifest.json` 保存 Tesseract／Debian 套件版本與 traineddata SHA-256。
版本應以成功建置的 manifest 為準，不能把未建置的 apt 依賴寫成已驗證部署版本。
`smoke_test.py` 實際解析英文、繁中、簡中掃描 PDF，檢查辨識文字、OCR 稽核、頁碼、
切片引用與 TXT；任一失敗即中止建置。

版面辨識與 TableFormer 仍使用 Docling 的模型，與本次 OCR 替換分開列管。
[Heron 官方模型卡](https://huggingface.co/docling-project/docling-layout-heron)
指向 [IBM Research 技術報告](https://arxiv.org/html/2509.11720v1)，報告說明模型由
IBM Research 瑞士團隊訓練，也提到 backbone 使用預訓練權重，但未在該段列出完整權重來源。
因此本次不能宣稱「所有模型與上游權重均已完成非中國來源驗證」；
若禁用範圍包含所有上游預訓練權重，正式啟用前仍須補齊該證據。

主 CI/CD 現在先從同一份 checkout 重建並驗證 Docling worker，再以本次 `BUILD_ID`
專屬映像建立 batch Job，並更新既有的私有 HTTP worker，最後驗證及部署後端。
`latest` 僅作建置快取，不再用來選擇 batch 的 base image；batch 仍會拒絕含 RapidOCR 的舊映像。
這修正 2026-11-27 建置 b658c2bc 的 `Forbidden OCR dependency/base image: docling, rapidocr`。
建置成功前不得將 OCR 替換或套件修補標記為已部署。
實際容器測試另發現短掃描頁可能全部被判為章節標題；HybridChunker 啟用
`always_emit_headings`，保留這些文字與原文件引用，並加入純標題 Markdown 回歸測試。
中英文 raster PDF fixture 使用 300 DPI（64 px 字體約 15 pt），保持字詞、頁碼與引用範圍檢查；
原 150 DPI fixture 的約 31 pt 大字在中文 OCR 出現低信心誤字。這不代表所有字型與尺寸均無誤，
實際文件仍依 OCR 信心與版面覆蓋稽核回報警示。

2026-11-27 以修正後的來源快照執行
[Cloud Build 9c8ab795-0984-48c3-8061-fddc9d61425e](https://console.cloud.google.com/cloud-build/builds;region=asia-east1/9c8ab795-0984-48c3-8061-fddc9d61425e?project=tdf-ocf)，
17 個步驟全部成功：後端 336 項測試、Worker `pip check`、禁止套件檢查、中英文 OCR／引用／純標題
smoke test、Batch parser smoke test，以及部署後驗證均通過。HTTP worker revision 為
`city-docling-worker-00013-87g`；Batch 使用本次建置映像，後端 100% 流量已切至
`city-rag-backend-dev-b-9c8ab795-0984-48c3-8061-fddc9d61425e`。
這是來源快照建置，儲存庫內的 CI/CD 與解析器修正仍需 commit／push，才會套用到後續觸發。

新的 OCR policy 使舊 PDF 候選稿不能重用或套用，後端亦拒收舊 worker 的 PDF 結果。
既有已發布結果與人工審閱紀錄保留，不自動重跑或改寫；需要重解析的文件依下方流程處理。

## 啟用

1. 將文件處理服務以 `infra/cloudbuild.docling.yaml` 部署到既有網站所在的 GCP project。服務保持 private、並僅授予網站實際 service account `roles/run.invoker`。初始配置 2 CPU／4 GiB、concurrency 1，後續依實測調整。
2. 部署含 pipeline 轉接的網站版本，將 `DOCLING_SERVICE_URL` 設為 worker URL。網站以 OIDC 身分呼叫，不使用第三方文件服務。
3. 本機操作可設定 `DOCLING_PYTHON` 為獨立環境的 Python，使用同一份 converter。依 `backend/docling_worker/requirements.txt` 安裝依賴；HF_HOME、TORCH_HOME、TIKTOKEN_CACHE_DIR 應指向可寫的模型快取。模型／tokenizer 首次下載不包含文件上傳。

配置服務時，新匯入文件使用 Docling 結果；未配置時保留原匯入流程並顯示未啟用。明確要求 Docling 但服務缺失、解析失敗或部分轉換時會報錯，不會悄悄改用字數切片後標記為 Docling。

## 未 review 文件批次重跑

`backend/scripts/rechunk_unreviewed.py --cloud` 先產生名單；加 `--apply` 才進行解析與草稿更新。`--workers 3` 可並行處理，`DOCLING_PERSISTENT=1` 可讓本機解析器重用模型；`--only DOCUMENT_ID` 可限制文件，`--report PATH` 保存逐件結果。雲端使用操作人目前的 hcchien@reviz.tw IAM 授權、核對既有 tdf-ocf 資料庫 instance，憑證僅在記憶體。遇到過期授權須先重新登入。

任何人的人工 review 紀錄（含舊版本）均保護該文件；pending 發布、原始 hash 改變或 draft revision 改變也會阻止更新。產生的候選稿有解析版本、tokenizer、切片上限、來源 blocks、原始 hash、base revision 與操作人紀錄。

僅原始自動草稿、或仍等同已知原始切片結果的發布草稿，批次可自動套用。已有人工內容或切片安排則保留原草稿，另存候選稿供編輯者預覽。套用前再次鎖定文件並檢查 review／版本。

套用會保存原草稿快照、附加新的不可變來源 blocks（舊 block IDs 保留）、再保存新草稿 revision。原始檔案、hash、review、發布版本與搜尋索引均不變。重新執行相同版本與參數時，已套用且未變更的 Docling 草稿會跳過。

管理介面可背景產生候選稿、查看原文、預覽與套用。儲存後仍須檢查差異，再明確送出索引；本次重跑不自動發布或標記已 review。舊 DOC 由 Docling 透過隔離的 LibreOffice 轉換後解析，原檔與 hash 不變；純文字依原有段落建立 Docling 文件元素再切片。新文件上傳仍限制 20 MiB；既有原始文件可處理至 256 MiB，大型雲端原檔由 private worker 直接讀取指定來源 bucket 的 documents/ 或既有 artifacts bucket 的 managed-originals/ 路徑，避免 Cloud Run HTTP request 大小限制。其他不支援格式或解析錯誤會記錄失敗，不能假裝成功。

## 部署後背景重跑

`--cloud --enqueue` 將尚未完成的文件交給部署後的 Cloud Tasks／Docling pipeline；已更新文件會跳過，可重用的候選稿會直接套用或保留人工草稿。批次任務由管理員建立，解析完成後僅對未 review 且未人工修改的草稿自動套用，保護規則與本機重跑相同。

`DOCLING_TASKS_QUEUE` 可指定獨立的文件處理 queue，建議 maxConcurrentDispatches=2，配合處理器最多兩個 instance；不佔滿原有投影片與 PDF 輸出 queue。任務及結果保存在既有 jobs 表，可從管理介面的「我的產出」查看。排程報告保存 document ID／job ID，供後續核對完成數與失敗原因。

處理器滿載（429）或暫時不可用（5xx）時，背景工作保留原始檔與草稿並記錄失敗，預設不重試。解析錯誤不會標記成功。

批次重跑建議 maxConcurrentDispatches=1，以免大量 PDF 同時耗盡處理器容量。容量不足與連線中斷會延後重試（最多 144 次，最長間隔 10 分鐘）；rechunk 工作紀錄保留 7 天。線上 runtime service account 必須在指定 Docling queue 具有 roles/cloudtasks.enqueuer，才能建立延後任務。

PDF backend 明確指定 PyPdfiumDocumentBackend（pypdfium2），解析結果與候選稿記錄 pdf_backend；PDFium 重新解析不重用舊 backend 的候選稿。OCR、表格辨識與 HybridChunker 設定保持一致。

2026-10-12：新 rechunk 工作預設不自動重試。成功／失敗與 document ID 保存於 jobs；解析採隔離子程序，預設單次 3600 秒（60 分鐘），逾時或取消會終止程序群組；Cloud Run HTTP 的 3600 秒也保留。呼叫端等待 3660 秒，工作 lease 3900 秒。Cloud Tasks 限期 1800 秒，只啟動 city-docling-batch Cloud Run Job，立即返回；Job 逐份執行 queued rechunk 工作，資料庫 advisory lock 避免多次啟動造成並行批次。Job max-retries=0，不挑選 failed 工作；整批 Job 上限 24 小時。日誌包含 request_id、來源 hash、PDF 頁數、轉換／切段開始完成、每 30 秒執行 heartbeat、失敗原因與耗時；不記錄全文。

2026-10-12：遠端解析改為 application/x-ndjson 串流。每 15 秒回傳執行訊息，避免無資料的 HTTP 連線達到 Cloud Run 對外閒置 20 分鐘上限。解析仍為 3600 秒，呼叫端整體限期 3660 秒；socket 無資料 90 秒視為斷線。串流結束但沒有 completed 結果不得標記成功。呼叫端會關閉回應，服務端在斷線時取消解析 task，終止程序群組並等待清理後才釋放鎖；docling_process_stopped 在失敗紀錄之前輸出。串流失敗記錄不自動重試。

Cloud Run 代理不一定會將下游斷線即時傳給容器，因此串流另外使用 artifact bucket 的 docling-leases/<UUID>.json 存活標記。呼叫端接收進度時更新標記；處理器每 15 秒核對，標記逾 45 秒或不存在時終止程序群組。失敗時呼叫端撤銷标記並等待程序停止的 .stopped.json 確認（最多 75 秒）；無法收到確認會記錄 cleanup_ack_missing。正常完成也清除標記。標記不包含文件全文，不改動來源、草稿或發布內容。

2026-10-13：90分鐘批次解析直接在 city-docling-batch Job 容器內執行，不經過有60分鐘上限的HTTP服務。模型與後端套件以不同Python環境隔離；解析子程序5400秒、呼叫端等待5460秒（多60秒清理餘裕），lease為呼叫端上限加240秒。整批Job上限24小時以容納逐份執行，max-retries=0、6Gi、2CPU；逾時會終止程序群組再記錄失敗。一般HTTP服務上限仍為3600秒，不可設5400秒；此批次不走該服務。
