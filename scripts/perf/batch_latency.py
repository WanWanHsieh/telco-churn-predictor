"""批次預測延遲量測（AC-6.9：1,000 筆 < 10 秒）。需用專案環境執行（會匯入 churn_core）。

用法：python scripts/perf/batch_latency.py --base-url http://localhost:8080 --rows 1000
超過門檻、回傳筆數不符或請求失敗時結束碼非 0。
"""

import argparse
import csv
import io
import json
import time

from predict_latency import request

from churn_core.examples import HIGH_RISK_EXAMPLE, LOW_RISK_EXAMPLE
from churn_core.schema import FEATURES

LIMIT_S = 10.0
BOUNDARY = "perf-boundary-7d1f"


def build_multipart(rows: int) -> bytes:
    """高、低風險範例交錯的 CSV，包成 multipart/form-data。"""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(FEATURES), restval="")
    writer.writeheader()
    examples = (HIGH_RISK_EXAMPLE, LOW_RISK_EXAMPLE)
    writer.writerows(dict(examples[i % 2]) for i in range(rows))
    head = (
        f"--{BOUNDARY}\r\n"
        'Content-Disposition: form-data; name="file"; filename="perf.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    )
    return (head + buffer.getvalue() + f"\r\n--{BOUNDARY}--\r\n").encode()


def main() -> int:
    parser = argparse.ArgumentParser(description="批次預測延遲量測")
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--rows", type=int, default=1000)
    args = parser.parse_args()
    if args.rows < 1:
        parser.error("--rows 需大於 0")

    url = f"{args.base_url.rstrip('/')}/api/v1/predictions/batch"
    body = build_multipart(args.rows)
    started = time.perf_counter()
    response = request(url, body, f"multipart/form-data; boundary={BOUNDARY}")
    elapsed = time.perf_counter() - started
    total = json.loads(response)["summary"]["total"]
    ok = elapsed < LIMIT_S and total == args.rows
    print(
        f"batch rows={args.rows} returned={total} elapsed={elapsed:.3f}s "
        f"limit<{LIMIT_S:.0f}s {'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
