"""單筆預測延遲量測（AC-1.12：p95 < 500 ms）。需用專案環境執行（會匯入 churn_core）。

用法：python scripts/perf/predict_latency.py --base-url http://localhost:8080 --n 50
超過門檻或請求失敗時結束碼非 0。`request` 與 `percentile_95` 供同目錄其他量測腳本共用。
"""

import argparse
import json
import math
import time
import urllib.request
from collections.abc import Sequence

from churn_core.examples import HIGH_RISK_EXAMPLE

LIMIT_MS = 500.0


def request(url: str, data: bytes | None = None, content_type: str | None = None) -> bytes:
    """送出請求並讀完回應；非 2xx 由 urllib 拋 HTTPError。只接受 http(s)。"""
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"網址需以 http:// 或 https:// 開頭：{url}")
    headers = {"Content-Type": content_type} if content_type else {}
    req = urllib.request.Request(url, data=data, headers=headers)  # noqa: S310
    with urllib.request.urlopen(req, timeout=60) as response:  # noqa: S310
        body: bytes = response.read()
    return body


def timed_ms(url: str, data: bytes | None = None, content_type: str | None = None) -> float:
    started = time.perf_counter()
    request(url, data, content_type)
    return (time.perf_counter() - started) * 1000


def percentile_95(values: Sequence[float]) -> float:
    """最近序位法。"""
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def main() -> int:
    parser = argparse.ArgumentParser(description="單筆預測延遲量測")
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--n", type=int, default=50)
    args = parser.parse_args()
    if args.n < 1:
        parser.error("--n 需大於 0")

    url = f"{args.base_url.rstrip('/')}/api/v1/predictions"
    body = json.dumps(dict(HIGH_RISK_EXAMPLE)).encode()
    durations = [timed_ms(url, body, "application/json") for _ in range(args.n)]
    p95 = percentile_95(durations)
    ok = p95 < LIMIT_MS
    print(
        f"predict n={args.n} min={min(durations):.1f}ms p95={p95:.1f}ms "
        f"max={max(durations):.1f}ms limit<{LIMIT_MS:.0f}ms {'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
