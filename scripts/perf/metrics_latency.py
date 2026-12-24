"""成效 API 回應時間量測（NFR-3：< 300 ms）。只用標準函式庫。

用法：python scripts/perf/metrics_latency.py --base-url http://localhost:8080
最慢一次超過門檻或請求失敗時結束碼非 0。
"""

import argparse

from predict_latency import percentile_95, timed_ms

LIMIT_MS = 300.0


def main() -> int:
    parser = argparse.ArgumentParser(description="成效 API 回應時間量測")
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--n", type=int, default=20)
    args = parser.parse_args()
    if args.n < 1:
        parser.error("--n 需大於 0")

    url = f"{args.base_url.rstrip('/')}/api/v1/model/metrics"
    durations = [timed_ms(url) for _ in range(args.n)]
    ok = max(durations) < LIMIT_MS
    print(
        f"metrics n={args.n} min={min(durations):.1f}ms p95={percentile_95(durations):.1f}ms "
        f"max={max(durations):.1f}ms limit<{LIMIT_MS:.0f}ms {'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
