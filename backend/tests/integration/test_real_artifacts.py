"""T14：以進版控的 `models/` 真實模型，在行程內以 TestClient 走完 API。

涵蓋 AC-1.3／1.4（等級）、AC-2.1～2.4（因素）、AC-3.6（成效 API 與檔案一致）、
AC-1.12／6.9／NFR-3（回應時間）。行程內量測不含網路與 Docker，門檻沿用 AC 上限，
實測值遠低於上限，避免受 CI 機器影響而不穩。
"""

import hashlib
import json
import math
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from churn_api.main import create_app
from churn_api.settings import Settings
from churn_core.examples import HIGH_RISK_EXAMPLE, LOW_RISK_EXAMPLE
from churn_core.schema import FEATURES

PREDICT_URL = "/api/v1/predictions"
BATCH_URL = "/api/v1/predictions/batch"
METRICS_URL = "/api/v1/model/metrics"
EXAMPLES = {"high": HIGH_RISK_EXAMPLE, "low": LOW_RISK_EXAMPLE}


@pytest.fixture(scope="module")
def client(real_models_dir: Path) -> Iterator[TestClient]:
    """整個模組共用一個載入真實模型的服務（載入與暖機只做一次）。"""
    app = create_app(Settings(_env_file=None, model_dir=real_models_dir))  # type: ignore[call-arg]
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _predict(client: TestClient, payload: dict[str, Any]) -> dict[str, Any]:
    response = client.post(PREDICT_URL, json=payload)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _upload(client: TestClient, content: bytes) -> dict[str, Any]:
    response = client.post(BATCH_URL, files={"file": ("batch.csv", content, "text/csv")})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _read_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return data


# ------------------------------------------------------------------ 模型產物


def test_every_artifact_matches_manifest_hash(real_models_dir: Path) -> None:
    """含 metrics.json（啟動時不驗雜湊），避免成效數字被手改而沒人發現。"""
    files = _read_json(real_models_dir / "manifest.json")["files"]
    assert set(files) == {"churn_mlp.keras", "preprocessor.json", "explainer.json", "metrics.json"}
    for name, expected in files.items():
        actual = hashlib.sha256((real_models_dir / name).read_bytes()).hexdigest()
        assert actual == expected, f"雜湊不符：{name}"


def test_service_loads_the_committed_model(client: TestClient, real_models_dir: Path) -> None:
    health = client.get("/api/v1/health")
    assert health.status_code == 200, health.text
    assert health.json()["model_loaded"] is True
    manifest = _read_json(real_models_dir / "manifest.json")
    assert health.json()["model"]["version"] == manifest["model_version"]


# ------------------------------------------------------------------ 等級與因素


@pytest.mark.parametrize(("kind", "level"), [("high", "high"), ("low", "low")])
def test_example_risk_level(client: TestClient, kind: str, level: str) -> None:
    """AC-1.3、AC-1.4。"""
    body = _predict(client, dict(EXAMPLES[kind]))
    assert body["risk_level"] == level, body["probability"]
    if level == "high":
        assert body["probability"] >= body["risk_thresholds"]["high"]
    else:
        assert body["probability"] < body["risk_thresholds"]["medium"]


@pytest.mark.parametrize(
    ("kind", "label", "direction"),
    [("high", "合約類型：月繳", "increase"), ("low", "合約類型：兩年約", "decrease")],
)
def test_contract_factor_direction(
    client: TestClient, kind: str, label: str, direction: str
) -> None:
    """AC-2.3。"""
    factors = {f["label"]: f for f in _predict(client, dict(EXAMPLES[kind]))["top_factors"]}
    assert label in factors, list(factors)
    assert factors[label]["direction"] == direction
    assert (factors[label]["impact"] > 0) is (direction == "increase")


def test_factor_lists_differ_between_examples(client: TestClient) -> None:
    """AC-2.3：兩組清單不同。"""
    high, low = (
        {f["feature"] for f in _predict(client, dict(EXAMPLES[k]))["top_factors"]}
        for k in ("high", "low")
    )
    assert high != low


@pytest.mark.parametrize("kind", ["high", "low"])
def test_factors_are_five_sorted_readable_and_repeatable(client: TestClient, kind: str) -> None:
    """AC-2.1、2.2、2.4。"""
    first = _predict(client, dict(EXAMPLES[kind]))
    factors = first["top_factors"]
    assert len(factors) == 5
    magnitudes = [abs(f["impact"]) for f in factors]
    assert magnitudes == sorted(magnitudes, reverse=True)
    for factor in factors:
        assert "：" in factor["label"]
        assert "=" not in factor["label"] and "_" not in factor["label"]
        assert factor["direction"] == ("increase" if factor["impact"] > 0 else "decrease")
    assert _predict(client, dict(EXAMPLES[kind])) == first


def test_concurrent_requests_give_identical_results(client: TestClient) -> None:
    """高、低風險交錯同時送出，結果不可互相污染。"""
    expected = {kind: _predict(client, dict(payload)) for kind, payload in EXAMPLES.items()}
    kinds = ["high", "low"] * 20
    with ThreadPoolExecutor(max_workers=8) as pool:
        bodies = list(pool.map(lambda kind: _predict(client, dict(EXAMPLES[kind])), kinds))
    assert bodies == [expected[kind] for kind in kinds]


# ------------------------------------------------------------------ 成效 API


def test_metrics_api_equals_committed_file(client: TestClient, real_models_dir: Path) -> None:
    """AC-3.6。"""
    response = client.get(METRICS_URL)
    assert response.status_code == 200, response.text
    assert response.json() == _read_json(real_models_dir / "metrics.json")


def test_metrics_agree_with_manifest(client: TestClient, real_models_dir: Path) -> None:
    """成效數字需來自同一次訓練：版本相同、指標等於 manifest 未四捨五入值。"""
    body = client.get(METRICS_URL).json()
    manifest = _read_json(real_models_dir / "manifest.json")
    assert body["model_version"] == manifest["model_version"]
    assert body["trained_at"] == manifest["trained_at"]
    for model in body["models"]:
        raw = manifest["unrounded_metrics"][model["key"]]
        for name, value in model["metrics"].items():
            assert math.isclose(value, raw[name], abs_tol=5e-5), f"{model['key']}.{name}"
        matrix = model["confusion_matrix"]
        assert sum(matrix.values()) == body["dataset"]["test_size"]
        assert math.isclose(
            matrix["tp"] / (matrix["tp"] + matrix["fn"]), model["metrics"]["recall"], abs_tol=5e-5
        )


# ------------------------------------------------------------------ 回應時間


def _timed(call: Callable[[], object]) -> float:
    started = time.perf_counter()
    call()
    return time.perf_counter() - started


def test_single_prediction_p95_under_500ms(client: TestClient) -> None:
    """AC-1.12（行程內）。"""
    durations = sorted(_timed(lambda: _predict(client, dict(HIGH_RISK_EXAMPLE))) for _ in range(50))
    assert durations[math.ceil(0.95 * len(durations)) - 1] < 0.5


def test_batch_1000_rows_under_10s_and_matches_single(
    client: TestClient, make_csv: Callable[..., bytes]
) -> None:
    """AC-6.9（行程內）；批次機率與單筆 API 一致。"""
    examples = [dict(HIGH_RISK_EXAMPLE), dict(LOW_RISK_EXAMPLE)]
    rows = [examples[i % 2] for i in range(1000)]
    content = make_csv(rows, columns=list(FEATURES))
    result: dict[str, Any] = {}
    elapsed = _timed(lambda: result.update(_upload(client, content)))

    assert elapsed < 10
    assert result["summary"]["total"] == 1000
    assert result["summary"]["high"] == result["summary"]["low"] == 500
    singles = [_predict(client, row)["probability"] for row in examples]
    assert [r["probability"] for r in result["results"]] == singles * 500


def test_metrics_response_under_300ms(client: TestClient) -> None:
    """NFR-3（行程內）。"""
    durations = [_timed(lambda: client.get(METRICS_URL).raise_for_status()) for _ in range(10)]
    assert max(durations) < 0.3
