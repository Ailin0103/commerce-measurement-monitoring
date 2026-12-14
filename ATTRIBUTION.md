# Ad Attribution and Order Reconciliation

Can an order-level audit distinguish routine attribution differences from tracking failures, and do pipeline fixes reduce mismatches?

This portfolio project uses synthetic ad clicks, commerce orders, callback events, and telemetry. It reconciles ad-side credit against commerce-side expectations and compares a baseline pipeline with simulated fixes on the same underlying cohort. All results are synthetic.

## Run

Requires Python 3.10 or later and its standard library.

```bash
python3 run.py
```

- [reconcile.sql](reconcile.sql) derives expected last-click credit and compares it with signed ad events.
- [results.md](results.md) reports count gaps, order-level mismatches, root causes, and alerts.
- `audit.csv` contains one row per order, pipeline, and snapshot. `monitor.csv` contains mature-cohort metrics by day, channel, and client version.

## Data contract

The reconciliation target is the most recent eligible click by the same user in the seven days before payment. Test orders and orders refunded by the snapshot cutoff should carry zero net credit. Ad conversion events carry +1 credit and reversals carry −1. The audit uses payment cohorts, with separately defined T+1 and T+7 cutoffs.

The aggregate gap is the absolute difference in total expected and observed credit divided by total expected credit. The order-level mismatch rate is the number of incorrect orders divided by the number audited. It also catches wrong-click credit, which leaves the aggregate count unchanged. Alert thresholds and synthetic fault rates are illustrative. The generated cohort avoids identity ambiguity and uses one payment per synthetic user. Production data requires explicit policies for identity resolution, deduplication, longer refund tails, and alert calibration.

## Interactive dashboard

Open [dashboard.html](dashboard.html) in a browser. Switch between T+1 and T+7 to compare the aggregate count gap, the order-level mismatch rate, and the root-cause counts. The two cutoffs share chart scales.

To refresh the dashboard after regenerating the audit, run `python3 run.py` and then `python3 visualize.py`. The dashboard works offline.
