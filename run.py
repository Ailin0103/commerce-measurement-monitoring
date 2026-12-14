"""Replay two attribution pipelines and audit them against commerce orders."""
import csv
import random
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEED = 3287
ORDER_COUNT = 24_000
WINDOW = 7 * 24
SNAPSHOTS = {"T+1": 24, "T+7": 7 * 24}
SCHEMA = """
CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY, user_id INTEGER, paid_at INTEGER, refunded_at INTEGER,
    is_test INTEGER, channel TEXT, client_version TEXT
);
CREATE TABLE clicks (click_id INTEGER PRIMARY KEY, user_id INTEGER, clicked_at INTEGER);
CREATE INDEX clicks_by_user_time ON clicks (user_id, clicked_at);
CREATE TABLE ad_events (
    pipeline TEXT, order_id INTEGER, click_id INTEGER, posted_at INTEGER, delta INTEGER
);
CREATE TABLE telemetry (pipeline TEXT, order_id INTEGER, tracking_status TEXT);
"""


def populate(db):
    rng = random.Random(SEED)
    truth = {}
    for order_id in range(1, ORDER_COUNT + 1):
        paid_at = rng.randrange(21 * 24) + 500
        channel = rng.choice(("recommendation", "search", "live"))
        version = rng.choice(("legacy", "current"))
        fault = rng.choices(
            ("normal", "organic", "late_order", "test", "refund", "lost", "delayed",
             "duplicate", "wrong_click", "unknown"),
            weights=(60, 12, 10, 2, 5, 4, 3, 2, 1, 1),
        )[0]
        repaired = rng.random() < (0.85 if version == "current" else 0.50)
        click_id = 2 * order_id
        if fault != "organic":
            click_time = paid_at - (WINDOW + rng.randint(1, 48) if fault == "late_order"
                                    else rng.randint(1, WINDOW - 1))
            db.executemany("INSERT INTO clicks VALUES (?, ?, ?)", [
                (click_id - 1, order_id, click_time - 1), (click_id, order_id, click_time),
            ])
        refund_at = paid_at + rng.randint(36, 144) if fault == "refund" else None
        db.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (order_id, order_id, paid_at, refund_at, fault == "test", channel, version))
        for pipeline in ("baseline", "revised"):
            active_fault = not (pipeline == "revised" and repaired)
            events = []
            status = "delivered"
            diagnoses = dict.fromkeys(SNAPSHOTS, "matched")
            if fault == "late_order" and active_fault:
                events.append((click_id, paid_at + 1, 1))
                diagnoses = dict.fromkeys(SNAPSHOTS, "window_rule_mismatch")
            elif fault == "test" and active_fault:
                events.append((click_id, paid_at + 1, 1))
                diagnoses = dict.fromkeys(SNAPSHOTS, "test_order_credit")
            elif fault == "refund":
                events.append((click_id, paid_at + 1, 1))
                if active_fault:
                    diagnoses["T+7"] = "missing_refund_reversal"
                else:
                    events.append((click_id, refund_at, -1))
            elif fault == "lost" and active_fault:
                status = "delivery_failed"
                diagnoses = dict.fromkeys(SNAPSHOTS, "event_delivery_failure")
            elif fault == "unknown":
                status = "unknown"
                diagnoses = dict.fromkeys(SNAPSHOTS, "unexplained_gap")
            elif fault == "delayed":
                events.append((click_id, paid_at + 48, 1))
                status = "pending"
                diagnoses["T+1"] = "pending_delivery"
            elif fault == "duplicate" and active_fault:
                events.extend([(click_id, paid_at + 1, 1)] * 2)
                diagnoses = dict.fromkeys(SNAPSHOTS, "duplicate_credit")
            elif fault == "wrong_click" and active_fault:
                events.append((click_id - 1, paid_at + 1, 1))
                diagnoses = dict.fromkeys(SNAPSHOTS, "wrong_click")
            elif fault not in {"organic", "test", "late_order"}:
                events.append((click_id, paid_at + 1, 1))

            db.executemany("INSERT INTO ad_events VALUES (?, ?, ?, ?, ?)",
                           ((pipeline, order_id, *event) for event in events))
            db.execute("INSERT INTO telemetry VALUES (?, ?, ?)", (pipeline, order_id, status))
            for snapshot, label in diagnoses.items():
                truth[pipeline, snapshot, order_id] = label
    return truth


def summarize(rows):
    expected = sum(r["expected_credit"] for r in rows)
    observed = sum(r["observed_credit"] for r in rows)
    mismatches = sum(r["diagnosis"] != "matched" for r in rows)
    net_gap = abs(observed - expected) / expected if expected else None
    return net_gap, mismatches / len(rows)


def main():
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        truth = populate(db)
        query = (ROOT / "reconcile.sql").read_text()
        coverage = {}
        stable_causes = {}
        monitors = []
        correct = checked = 0
        with (ROOT / "audit.csv").open("w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["pipeline", "snapshot", "order_id", "channel", "client_version",
                             "cohort_day", "expected_credit", "observed_credit", "diagnosis"])
            for pipeline in ("baseline", "revised"):
                for snapshot, hours in SNAPSHOTS.items():
                    rows = db.execute(query, dict(window_hours=WINDOW, pipeline=pipeline,
                                                  maturity_hours=hours)).fetchall()
                    assert len(rows) == ORDER_COUNT
                    coverage[pipeline, snapshot] = summarize(rows)
                    groups = defaultdict(list)
                    for row in rows:
                        correct += row["diagnosis"] == truth[pipeline, snapshot, row["order_id"]]
                        checked += 1
                        groups[row["cohort_day"], row["channel"], row["client_version"]].append(row)
                        writer.writerow([pipeline, snapshot, *row])
                    if snapshot == "T+7":
                        stable_causes[pipeline] = Counter(r["diagnosis"] for r in rows)
                        for (day, channel, version), group in sorted(groups.items()):
                            net_gap, row_gap = summarize(group)
                            alert = len(group) >= 100 and row_gap > 0.04
                            monitors.append([pipeline, day, channel, version, len(group),
                                             net_gap, row_gap, int(alert)])
        assert correct == checked
        with (ROOT / "monitor.csv").open("w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["pipeline", "cohort_day", "channel", "client_version",
                             "orders", "aggregate_gap_rate", "order_mismatch_rate", "alert"])
            writer.writerows(monitors)

    lines = [
        "# Ad Attribution and Order Reconciliation", "",
        "**Synthetic replay of 24,000 orders over 21 days.** The same underlying cohort is replayed "
        "through both pipelines. Changes measure the simulated fixes on that cohort.", "",
        "| Pipeline | Snapshot | Aggregate count gap | Order-level mismatch rate |",
        "| --- | --- | ---: | ---: |",
    ]
    for (pipeline, snapshot), (net, order) in coverage.items():
        formatted_net = f"{net:.2%}" if net is not None else "N/A"
        lines.append(f"| {pipeline.title()} | {snapshot} | {formatted_net} | {order:.2%} |")
    baseline, revised = (coverage[p, "T+7"][1] for p in ("baseline", "revised"))
    alerts = Counter(row[0] for row in monitors if row[-1])
    lines.extend([
        "",
        f"The T+7 order-level mismatch rate fell **{100 * (baseline - revised):.2f} percentage points** "
        f"({1 - revised / baseline:.1%} relative). The aggregate count gap can understate problems "
        "when missing and excess credits offset or an order is credited to the wrong click.", "",
        "## T+7 root-cause counts", "",
        "| Diagnosis | Baseline | Revised |", "| --- | ---: | ---: |",
    ])
    causes = set(stable_causes["baseline"]) | set(stable_causes["revised"])
    for label in sorted(causes - {"matched"}):
        lines.append(f"| {label.replace('_', ' ').capitalize()} | "
                     f"{stable_causes['baseline'][label]:,} | {stable_causes['revised'][label]:,} |")
    lines.extend([
        "", "## Validation and monitoring", "",
        f"SQL classifications matched {correct:,} of {checked:,} expected synthetic labels across "
        "both snapshots and both pipelines. This checks the modeled cases. Real error rates "
        "and diagnoses require independent review on production records.", "",
        "The T+7 monitor alerts for a day, channel, and client version with at least 100 orders "
        "and more than 4% order-level mismatches. The thresholds are demonstration settings.",
        f"It flagged {alerts['baseline']} baseline segments and {alerts['revised']} revised segments.", "",
        "T+1 pending credits are tracked separately from delivery failures. T+7 reflects refunds "
        "observed through that cutoff. Organic orders and clicks outside the window are expected "
        "to have zero ad credit. Unexplained gaps remain visible for investigation.", "",
    ])
    (ROOT / "results.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
