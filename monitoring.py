"""Replay reporting and commerce incidents through a shared order contract."""
import csv
from collections import Counter, defaultdict
from html import escape
from statistics import median
import random
import sqlite3

from run import ROOT, SCHEMA, WINDOW

DAYS = 56
CHANNELS = ("recommendation", "search", "live")
VERSIONS = ("legacy", "current")
METRICS = ("paid orders", "net GMV", "ad credits")
REPORT_NAME = "monitoring_results.md"


def generate(db):
    rng = random.Random(512)
    order_id = 0
    funnel = {}
    db.execute("CREATE TABLE amounts (order_id INTEGER PRIMARY KEY, amount_cents INTEGER)")
    for day in range(DAYS):
        for channel in CHANNELS:
            for version in VERSIONS:
                traffic = int((410 if day % 7 >= 5 else 350) * rng.uniform(0.95, 1.05))
                rate = 0.07 if day == 52 and channel == "search" else 0.22
                count = sum(rng.random() < rate for _ in range(traffic))
                funnel[day, channel, version] = traffic
                for _ in range(count):
                    order_id += 1
                    paid = 24 * day + 12
                    refund = paid + 48 if rng.random() < 0.07 else None
                    db.execute("INSERT INTO orders VALUES (?, ?, ?, ?, 0, ?, ?)",
                               (order_id, order_id, paid, refund, channel, version))
                    db.execute("INSERT INTO amounts VALUES (?, ?)", (order_id, rng.randrange(3500, 6501)))
                    if rng.random() >= 0.85:
                        continue
                    db.execute("INSERT INTO clicks VALUES (?, ?, ?)", (order_id, order_id, paid - 4))
                    failed = day == 49 and channel == "live" and version == "legacy"
                    db.execute("INSERT INTO telemetry VALUES ('monitor', ?, ?)",
                               (order_id, "delivery_failed" if failed else "delivered"))
                    if not failed:
                        db.execute("INSERT INTO ad_events VALUES ('monitor', ?, ?, ?, 1)",
                                   (order_id, order_id, paid + 1))
                        if refund is not None:
                            db.execute("INSERT INTO ad_events VALUES ('monitor', ?, ?, ?, -1)",
                                       (order_id, order_id, refund))
    return funnel


def measure(db, funnel):
    query = (ROOT / "reconcile.sql").read_text()
    audit = db.execute(query, dict(window_hours=WINDOW, pipeline="monitor",
                                   maturity_hours=168)).fetchall()
    commerce = db.execute("""
        SELECT paid_at / 24, channel, client_version, COUNT(*),
          SUM(CASE WHEN refunded_at IS NULL OR refunded_at > paid_at + 168
              THEN amount_cents ELSE 0 END) / 100.0
        FROM orders JOIN amounts USING (order_id) WHERE is_test = 0
        GROUP BY 1, 2, 3
    """)
    values = defaultdict(Counter)
    causes = defaultdict(Counter)
    for day, channel, version, count, gmv in commerce:
        values[day, channel, version].update({"paid orders": count, "net GMV": gmv})
    for row in audit:
        _, channel, version, day, expected, observed, diagnosis = row
        key = day, channel, version
        values[key].update({"ad credits": observed, "expected credits": expected})
        causes[key][diagnosis] += 1
    for key, traffic in funnel.items():
        values[key]["visits"] = traffic
    return values, causes


def diagnose(values, causes):
    findings = []
    series = []
    for day in range(DAYS):
        totals = {metric: sum(values[day, c, v][metric] for c in CHANNELS for v in VERSIONS)
                  for metric in METRICS}
        series.append(totals)
        if day < 28:
            continue
        history = [day - 7 * lag for lag in range(1, 5)]
        for metric in METRICS:
            expected = median(series[d][metric] for d in history)
            if totals[metric] >= 0.88 * expected:
                continue
            # Mean segment baselines sum exactly to the mean total baseline.
            segments = []
            for channel in CHANNELS:
                for version in VERSIONS:
                    prior = [values[d, channel, version] for d in history]
                    baseline = sum(row[metric] for row in prior) / len(prior)
                    now = values[day, channel, version]
                    segments.append((now[metric] - baseline, channel, version, prior, now))
            _, channel, version, prior, now = min(segments)
            error_count = causes[day, channel, version]["event_delivery_failure"]
            if metric == "ad credits" and error_count >= 10:
                reason = "Callback delivery failure"
            else:
                baseline_visits = sum(row["visits"] for row in prior)
                cv_before = sum(row["paid orders"] for row in prior) / baseline_visits
                cv_now = now["paid orders"] / now["visits"]
                stable_visits = 0.90 <= now["visits"] / (baseline_visits / len(prior)) <= 1.10
                reason = ("Lower visit-to-order conversion" if stable_visits and cv_now < 0.8 * cv_before
                          else "Unresolved; review funnel and reconciliation")
            findings.append((day + 1, metric, totals[metric] / expected - 1, channel, version, reason, error_count))
    return series, findings


def export(series, findings):
    with (ROOT / "daily_metrics.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=["day", *METRICS])
        writer.writeheader()
        writer.writerows(dict(day=day, **row) for day, row in enumerate(series, start=1))
    with (ROOT / "incident_alerts.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["day", "metric", "relative_change", "channel", "version", "diagnosis", "failed_callbacks"])
        writer.writerows(findings)
    table = ["| Day | Alerted metric | Change vs. baseline | Largest negative segment | Likely diagnosis |",
             "| --- | --- | ---: | --- | --- |"]
    for day, metric, delta, channel, version, reason, _ in findings:
        table.append(f"| {day} | {metric.title()} | {delta:+.1%} | {channel} / {version} | {reason} |")
    counts = Counter(day for day, *_ in findings)
    (ROOT / REPORT_NAME).write_text("\n".join([
        "# Monitoring and Incident Diagnosis", "",
        "**Synthetic replay.** Two incidents were injected into 56 days of traffic.", "",
        *table, "",
        f"The detector alerted on {len(counts)} unique days. "
        f"{sum(day not in (50, 53) for day in counts)} alerted days fell outside the two injected incidents.", "",
        "On day 50, the legacy live client stopped sending attribution callbacks. "
        "The commerce order and net GMV monitors stayed within their alert thresholds. "
        "The shared SQL audit found delivery errors in the segment with the largest ad-credit decline.", "",
        "On day 53, search visits stayed within their normal range while visit-to-order conversion fell. "
        "Commerce orders and net GMV triggered alerts. This was a business incident in the simulation.", "",
        "Alerts use a 12% drop from the median of four prior same weekdays. Ad credits and net GMV "
        "use the T+7 payment cohort and are suitable for mature reporting, with seven days of settlement lag. "
        "Net GMV excludes refunds received by T+7. The paid-order count includes completed payments "
        "even if they later refund. Segment contributions use changes from a same-weekday mean and "
        "serve as diagnostic leads. This replay measures alert coverage and false-alert days, "
        "without estimating human investigation time.", "",
    ]), encoding="utf-8")

    charts = []
    for metric in METRICS:
        def point(day):
            x = 42 + 570 * day / (DAYS - 1)
            y = 128 - 104 * series[day][metric] / max_value
            return x, y

        max_value = max(row[metric] for row in series)
        vertices = " ".join(f"{x:.1f},{y:.1f}" for x, y in map(point, range(DAYS)))
        marks = []
        for day, target, delta, channel, version, reason, _ in findings:
            if target == metric:
                x, y = point(day - 1)
                label = escape(f"Day {day}: {metric}, {delta:+.1%}. {channel}/{version}. {reason}.")
                marks.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#a43832"><title>{label}</title></circle>')
        title = escape(metric.title())
        charts.append(f"""<section><h2>{title}</h2><svg viewBox="0 0 630 154" role="img" aria-label="{title}, daily volume across 56 days. Red markers indicate alerts.">
<path d="M42 24V128H612" fill="none" stroke="#a1adb6"/><text x="5" y="30">{max_value:,.0f}</text>
<text x="24" y="130">0</text><text x="42" y="149">Day 1</text><text x="574" y="149">Day 56</text>
<polyline points="{vertices}" fill="none" stroke="#12766c" stroke-width="2.4"/>{''.join(marks)}</svg></section>""")
    alerts = "".join(f"<tr><td>{day}</td><td>{escape(metric.title())}</td><td>{delta:+.1%}</td>"
                     f"<td>{escape(channel)} / {escape(version)}</td><td>{escape(reason)}</td></tr>"
                     for day, metric, delta, channel, version, reason, _ in findings)
    (ROOT / "incident_dashboard.html").write_text(f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Commerce Incident Replay</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f2f5f7;color:#182d40;font:15px/1.55 system-ui,sans-serif}}
main{{max-width:880px;margin:auto;padding:28px 18px}}header{{padding:22px;background:#17354b;color:white;border-radius:14px}}
section{{background:white;border:1px solid #d9e3eb;border-radius:12px;padding:14px 18px;margin-top:12px}}
h1,h2,p{{margin:0 0 8px}}h2{{font-size:1.15rem}}svg{{width:100%;display:block;font-size:11px}}
table{{border-collapse:collapse;width:100%;text-align:left}}td,th{{padding:8px;border-bottom:1px solid #dde5eb}}.table{{overflow:auto}}
</style><main><header><h1>Commerce Incident Replay</h1><p>56 days of synthetic data. Red markers flag declines against a four-week weekday baseline.</p></header>
<section class="table"><h2>Incident alerts</h2><table><thead><tr><th>Day</th><th>Metric</th><th>Change</th><th>Largest negative segment</th><th>Likely diagnosis</th></tr></thead><tbody>{alerts}</tbody></table></section>
{''.join(charts)}</main></html>""", encoding="utf-8")


def main():
    with sqlite3.connect(":memory:") as db:
        db.executescript(SCHEMA)
        funnel = generate(db)
        values, causes = measure(db, funnel)
    series, findings = diagnose(values, causes)
    assert any(day == 50 and metric == "ad credits" and channel == "live" and version == "legacy"
               and reason == "Callback delivery failure"
               for day, metric, _, channel, version, reason, _ in findings)
    assert not any(day == 50 and metric in ("paid orders", "net GMV") for day, metric, *_ in findings)
    assert any(day == 53 and metric == "paid orders" and channel == "search"
               and reason == "Lower visit-to-order conversion"
               for day, metric, _, channel, _, reason, _ in findings)
    export(series, findings)


if __name__ == "__main__":
    main()
