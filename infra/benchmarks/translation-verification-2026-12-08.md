# Chunk 翻譯核對開關實測（2026-12-08）

以已部署版本 `80f4bf1` 的 Gemini adapter，在 Cloud Shell 呼叫 Vertex AI `gemini-3.7-flash`（global）。讀取目前已發布、共用文件的真實 chunks，資料庫連線設為唯讀；未修改線上開關或寫入翻譯快取。

每個 chunk 只呼叫模型一次，再將同一份真實 JSON 回應送入核對開啟與關閉兩條處理路徑。共 12 次模型呼叫，無 API 錯誤；下載的完整回應另經本機 adapter 重播，24 次狀態皆與雲端結果一致。

## 結果

| 設定 | 成功提供譯文 | 通過率 |
|---|---:|---:|
| 開啟核對 | 9 / 12 | 75% |
| 關閉核對 | 12 / 12 | 100% |

本次通過率增加 **25 個百分點**。單筆模型呼叫耗時 2.52–7.85 秒，中位數 4.20 秒，12 筆合計 53.23 秒（不含測試環境準備及資料擷取）。

樣本為目的性選樣：4 筆過去曾核對失敗、4 筆含表格分隔符號、4 筆依文件／來源語言分散挑選；其中 6 筆繁中→英文，6 筆文件語言標記為英文→繁中。這不是全資料庫隨機樣本；文件語言使用原有 metadata，沒有另外做語言識別。

## 三筆被核對器拒絕的地方

| 文件 | 原文標記 | Gemini 輸出 | 拒絕原因 |
|---|---|---|---|
| 桃園捷運，第 3 屆第 7 次工作報告 | 肆、 | IV. | `numbers_mismatch`，數字抽取器不識別羅馬數字 |
| 桃園捷運，第 3 屆第 4 次工作報告 | 113 年 9 月 | September 2024 | `numbers_mismatch`，此日期語境未正規化民國紀年 |
| 桃園衛生局，第 3 屆第 5 次工作報告 | （五） | (V) | `numbers_mismatch`，數字抽取器不識別羅馬數字 |

上述拒絕點可解釋為相等數值的表示方式差異；並未對所有譯文做完整人工語意審核。100% 指本次 12 筆可通過處理並提供譯文，不代表翻譯準確率為 100%，也不能外推全站成功率。

## 個別結果

| 文件 | Chunk | 類別 | 開啟核對 | 關閉核對 | 秒 |
|---|---|---|---|---|---:|
| 077 桃園市議會第3屆第7次定期會桃園大眾捷運股份有限公司工作報告.pdf | `b7c59a8e-70c1-4ad4-819f-39df2641c941` | historical_failure | numbers_mismatch | completed | 7.85 |
| 089 桃園市議會第3屆第4次定期會桃園大眾捷運股份有限公司工作報告.pdf | `dlc18` | historical_failure | numbers_mismatch | completed | 4.18 |
| 138 桃園市議會第3屆第5次定期會桃園市政府衛生局工作報告.pdf | `dlc27` | historical_failure | numbers_mismatch | completed | 5.29 |
| 數位發展部(2026)公部門人工智慧應用參考手冊(政府應用參考手冊).pdf | `dlc76` | historical_failure | completed | completed | 3.88 |
| Mapeo - AI + democracia.docx | `c46` | table | completed | completed | 3.92 |
| Mapeo - AI + democracia.docx | `c8` | table | completed | completed | 4.51 |
| 高雄市一站式AI智慧客服(20260924).docx | `dlc10` | table | completed | completed | 4.22 |
| 高雄市一站式AI智慧客服(20260924).docx | `dlc5` | table | completed | completed | 5.19 |
| Applications of AI in digital governance services for local taxes-a case of the local tax bureau of taichung city government..pdf | `2184c5e3-4e77-4e61-8209-41cb0ce861bf` | language_diversity | completed | completed | 2.52 |
| 高雄市政府（2026）AI登高・智慧領雄：高雄數位轉型進行式（政府計劃書）.pdf | `dlc54` | language_diversity | completed | completed | 3.36 |
| 04_VLM Benchmark for Smart City Governance — Versio_RAG清理版.txt | `c11` | language_diversity | completed | completed | 2.75 |
| 06_Linker Vision Uses Vision AI to Optimize City Op_RAG清理版.txt | `c5` | language_diversity | completed | completed | 5.56 |

完整原文、譯文、模型 JSON 與診斷：`translation-verification-2026-12-08.json`。
可重跑的測試工具：`backend/scripts/translation_verification_probe.py`（最多 24 筆，預設 12 筆）。

部署 revision：`city-rag-backend-dev-b-ec2aa2ae-e429-4069-8a8c-1b5de2c4c30b`。
