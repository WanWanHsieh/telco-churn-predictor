# 測試報告：churn-prediction

## T14 真實模型整合測試與效能量測（2026-12-24）

### 結論
- AC-1.3、1.4、2.3、3.6 通過（行程內，真實模型 `20261120-fc673697`）。
- AC-1.12、6.9、NFR-3：數字遠低於門檻，但**量測環境是本機 uvicorn，不是 AC 指定的 Docker**，Docker 環境未測。
- 未發現正式程式的 bug。

### 量測環境
- 分支 `test/real-model-integration`（與 origin/main 同為 `cc8c1f5`），Windows 11、Python 3.14.10（專案鎖定 3.14.8）。
- 真實模型取自進版控的 `models/`；未啟動 Docker、未下載資料或套件。

### 逐條結果
| 驗收標準 | 測試（`backend/tests/integration/test_real_artifacts.py`） | 結果 |
|---|---|---|
| AC-1.3 高風險範例為「高」 | `test_example_risk_level[high]` | 通過（0.739） |
| AC-1.4 低風險範例為「低」 | `test_example_risk_level[low]` | 通過（0.006） |
| AC-2.1／2.2／2.4 五個因素、排序、中文名稱、可重現 | `test_factors_are_five_sorted_readable_and_repeatable` | 通過 |
| AC-2.3 因素方向與清單不同 | `test_contract_factor_direction`、`test_factor_lists_differ_between_examples` | 通過（月繳 +0.048、兩年約 -0.047） |
| AC-3.6 成效 API 與檔案一致 | `test_metrics_api_equals_committed_file`、`test_metrics_agree_with_manifest` | 通過（僅 API 層；成效頁的顯示未測） |
| AC-1.12 單筆 p95 < 500ms | `test_single_prediction_p95_under_500ms`、`predict_latency.py` | 本機通過；Docker 未測 |
| AC-6.9 批次 1,000 筆 < 10 秒 | `test_batch_1000_rows_under_10s_and_matches_single`、`batch_latency.py` | 本機通過；Docker 未測 |
| NFR-3 成效 API < 300ms | `test_metrics_response_under_300ms`、`metrics_latency.py` | 本機通過；Docker 未測 |
| 產物完整性（補充） | `test_every_artifact_matches_manifest_hash`、`test_service_loads_the_committed_model` | 通過 |
| 併發（補充） | `test_concurrent_requests_give_identical_results`（40 次、8 執行緒） | 通過 |

### 效能數字（本機 uvicorn，單一 worker，`--host localhost --port 8080`）
| 項目 | 結果 | 門檻 |
|---|---|---|
| 單筆 50 次 | min 12.7ms、p95 42.4ms、max 87.5ms | p95 < 500ms |
| 批次 1,000 筆 | 0.100 秒 | < 10 秒 |
| metrics 20 次 | min 3.2ms、p95 26.5ms、max 47.0ms | < 300ms |

- 注意：uvicorn 只綁 `127.0.0.1` 時，Python 用 `localhost` 連線每次多約 2 秒（單筆 p95 2089ms，判為 FAIL）。改用 `127.0.0.1` 或讓服務同時綁 IPv4／IPv6 後消失。推測是先嘗試 `::1` 的退回時間，屬量測環境問題。
- 行程內測試的門檻沿用 AC 上限，實測遠低於上限，對 CI 機器差異有餘裕（CI 上尚未實跑）。

### 執行紀錄
- `uv run --no-sync --offline pytest backend/tests/integration -q`：15 passed。
- 三支效能腳本（`--base-url http://localhost:8080`）：全部 PASS，結束碼 0。
- 全套 `pytest`：519 passed、1 failed（`ml/tests/test_smoke.py::test_python_version`，已知的 3.14.10／3.14.8 差異）。
- `ruff check .`、`ruff format --check .`：通過；`mypy core/src ml/src backend/src backend/tests/integration scripts/perf`：通過。

### 反向驗證（只改 scratchpad 副本，正式檔案未動）
| 故意破壞 | 結果 |
|---|---|
| `preprocessor.json` 多一個空格（雜湊不符） | 12 failed／3 passed |
| `metrics.json` 的 roc_auc 改值 | 2 failed（雜湊、與 manifest 比對）；「API 等於檔案」仍通過，因兩者讀同一份檔 |
| 解釋器歸因正負號反轉 | 2 failed（兩個因素方向測試） |

### 規格與實作不一致、觀察
1. 「表單簡化為六個基本欄位」（T19）不在 main：它在 `origin/feat/project-skeleton`（`f3fc3e6`），該分支另有 T20 單一容器部署。main 的表單仍是 19 欄。API 合約兩邊相同，本次 API 測試不受影響。
2. T19 覆寫 AC-1.1 的「18 個必填」，但 main 的 requirements.md／tasks.md 沒有這項紀錄。
3. AC-1.3 只指定 5 個欄位。固定這 5 欄、其餘欄位窮舉 6,144 種合法組合，約 66% 判為「高」（機率 0.300～0.778）；內建高風險範例通過。AC-1.4 同樣窮舉（兩年約、70 個月、自動扣款、月費 30）全部為「低」。
4. 以 feat 分支的進階欄位預設值組出六欄輸入（手動探測，未寫成測試）：高 0.671「高」、低 0.015「低」，合約因素方向正確。
5. HANDOFF.md 停在 11/20，未提 T19、T20。

### 未測
- Docker 環境（含 nginx 轉發）的效能與行為、CI（Linux）上執行新測試、前端畫面、T15、T18。

### 重跑方式
先啟動服務，再執行 T14 的 Run 指令：

```
.venv/Scripts/python -m uvicorn churn_api.main:app --host localhost --port 8080
```
