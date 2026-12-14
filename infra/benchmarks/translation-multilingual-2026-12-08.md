# 多語言 Chunk 翻譯實測（2026-12-08）

測試開始：2026-12-08 12:14:28 CST。使用已部署版本 `80f4bf1` 的 Gemini 翻譯 adapter，實際呼叫 Vertex AI `gemini-3.7-flash`（global）。

**結果：7 種目標語言各 10/10，合計 70/70（100%）成功取得譯文。**

`TRANSLATION_VERIFICATION_ENABLED=false`。每筆只呼叫模型一次，未使用快取或重試；70 筆都有完整模型回應及非空譯文。保留輸出格式、segment ID 完整性、空輸出和截斷檢查。

| 目標語言 | 測試筆數 | 成功 | 失敗 | 成功率 | 耗時中位數（秒） | 最慢（秒） |
|---|---:|---:|---:|---:|---:|---:|
| 日文 | 10 | 10 | 0 | 100% | 4.36 | 9.42 |
| 法文 | 10 | 10 | 0 | 100% | 4.30 | 11.61 |
| 西班牙文 | 10 | 10 | 0 | 100% | 3.92 | 10.04 |
| 俄文 | 10 | 10 | 0 | 100% | 4.08 | 10.62 |
| 簡體中文 | 10 | 10 | 0 | 100% | 3.81 | 6.32 |
| 韓文 | 10 | 10 | 0 | 100% | 4.36 | 17.33 |
| 德文 | 10 | 10 | 0 | 100% | 5.12 | 7.45 |

單筆耗時 2.04–17.33 秒，整體中位數 4.25 秒；並行上限 3，批次實際經過 117.7 秒（不含環境準備）。

## 樣本與核對方式

各語言使用完全相同的 10 個已發布、共用文件 chunks，從前次 verification 實測樣本中取文件 metadata 標記為繁中的前 5 筆、標記為英文的前 5 筆。原文長度 336–786 字元，包含 4 筆歷史核對失敗、3 筆表格、3 筆其他文件樣本；部分英文 metadata 文件內含中英混合內容。

下載後逐筆核對來源 SHA-256、10 個 chunk 的跨語言一致性、每筆恰有一個原始模型回應，並將全部 70 份真實回應在本機以相同 adapter、verification 關閉重播，70/70 產生與雲端完全相同的譯文；重播沒有再呼叫 API。

| 文件 | Chunk | 來源 metadata | 字元數 | 七種目標語言結果 |
|---|---|---|---:|---|
| 089 桃園市議會第3屆第4次定期會桃園大眾捷運股份有限公司工作報告.pdf | `dlc18` | zh-TW | 336 | 全部成功 |
| 077 桃園市議會第3屆第7次定期會桃園大眾捷運股份有限公司工作報告.pdf | `b7c59a8e-70c1-4ad4-819f-39df2641c941` | zh-TW | 658 | 全部成功 |
| 138 桃園市議會第3屆第5次定期會桃園市政府衛生局工作報告.pdf | `dlc27` | zh-TW | 786 | 全部成功 |
| 數位發展部(2026)公部門人工智慧應用參考手冊(政府應用參考手冊).pdf | `dlc76` | zh-TW | 514 | 全部成功 |
| 高雄市一站式AI智慧客服(20260924).docx | `dlc10` | zh-TW | 447 | 全部成功 |
| Mapeo - AI + democracia.docx | `c46` | en | 669 | 全部成功 |
| Mapeo - AI + democracia.docx | `c8` | en | 746 | 全部成功 |
| Applications of AI in digital governance services for local taxes-a case of the local tax bureau of taichung city government..pdf | `2184c5e3-4e77-4e61-8209-41cb0ce861bf` | en | 351 | 全部成功 |
| 04_VLM Benchmark for Smart City Governance — Versio_RAG清理版.txt | `c11` | en | 700 | 全部成功 |
| 高雄市政府（2026）AI登高・智慧領雄：高雄數位轉型進行式（政府計劃書）.pdf | `dlc54` | en | 542 | 全部成功 |

## 結果範圍

這次測量的是翻譯 adapter 在關閉 verification 時成功產生可回傳譯文的數量。沒有透過前端逐次點選、測試快取寫入或修改資料庫；沒有變更線上設定。此目的性小樣本不代表全站成功率，也不代表翻譯語意準確率為 100%。此次沒有重跑 verification 開啟的對照組。

完整原文、譯文、模型 JSON、逐筆耗時與執行程式保存在 `translation-multilingual-2026-12-08.json`。重跑程式：`backend/scripts/translation_multilingual_probe.py`。

在具備現有 GCP 權限與 Python 相依套件的環境中執行（會產生 70 次模型呼叫）：

```bash
PYTHONPATH=backend python backend/scripts/translation_multilingual_probe.py \
  --samples infra/benchmarks/translation-verification-2026-12-08.json \
  --output /tmp/translation-multilingual-results.json
```

部署 revision：`city-rag-backend-dev-b-ec2aa2ae-e429-4069-8a8c-1b5de2c4c30b`。
