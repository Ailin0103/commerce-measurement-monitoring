"""Build an offline dashboard from the order-level audit."""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    totals = defaultdict(Counter)
    with (ROOT / "audit.csv").open(newline="") as file:
        for row in csv.DictReader(file):
            counts = totals[row["snapshot"], row["pipeline"]]
            counts["rows"] += 1
            counts["expected"] += int(row["expected_credit"])
            counts["observed"] += int(row["observed_credit"])
            counts["cause", row["diagnosis"]] += 1

    data = {}
    highest_rate = highest_count = 0
    for snapshot in ("T+1", "T+7"):
        baseline, revised = (totals[snapshot, pipeline] for pipeline in ("baseline", "revised"))
        if any(not counts["rows"] or not counts["expected"] for counts in (baseline, revised)):
            raise ValueError(f"{snapshot} requires audited orders and expected credits in both pipelines")
        metrics = {"aggregate": [], "orders": []}
        for counts in (baseline, revised):
            metrics["aggregate"].append(100 * abs(counts["observed"] - counts["expected"]) / counts["expected"])
            metrics["orders"].append(100 * (1 - counts["cause", "matched"] / counts["rows"]))
        labels = {key[1] for key in baseline.keys() | revised.keys() if isinstance(key, tuple)}
        causes = sorted(
            ((label.replace("_", " ").capitalize(),
              baseline["cause", label], revised["cause", label])
             for label in labels - {"matched"}),
            key=lambda row: (-row[1], row[0]),
        )
        highest_rate = max(highest_rate, *metrics["aggregate"], *metrics["orders"])
        highest_count = max(highest_count, *(max(row[1:]) for row in causes))
        data[snapshot] = {**metrics, "causes": causes}
    data["rateScale"] = 5 * (int(highest_rate // 5) + 1)
    data["causeScale"] = 500 * (int(highest_count // 500) + 1)
    template = (ROOT / "dashboard_template.html").read_text(encoding="utf-8")
    (ROOT / "dashboard.html").write_text(
        template.replace("__AUDIT_DATA__", json.dumps(data).replace("<", "\\u003c")),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
