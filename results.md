# Ad Attribution and Order Reconciliation

**Synthetic replay of 24,000 orders over 21 days.** The same underlying cohort is replayed through both pipelines. Changes measure the simulated fixes on that cohort.

| Pipeline | Snapshot | Aggregate count gap | Order-level mismatch rate |
| --- | --- | ---: | ---: |
| Baseline | T+1 | 8.44% | 23.30% |
| Baseline | T+7 | 19.90% | 25.35% |
| Revised | T+1 | 0.66% | 10.26% |
| Revised | T+7 | 5.42% | 8.95% |

The T+7 order-level mismatch rate fell **16.40 percentage points** (64.7% relative). The aggregate count gap can understate problems when missing and excess credits offset or an order is credited to the wrong click.

## T+7 root-cause counts

| Diagnosis | Baseline | Revised |
| --- | ---: | ---: |
| Duplicate credit | 497 | 153 |
| Event delivery failure | 981 | 316 |
| Missing refund reversal | 1,167 | 362 |
| Test order credit | 485 | 155 |
| Unexplained gap | 257 | 257 |
| Window rule mismatch | 2,464 | 822 |
| Wrong click | 232 | 82 |

## Validation and monitoring

SQL classifications matched 96,000 of 96,000 expected synthetic labels across both snapshots and both pipelines. This checks the modeled cases. Real error rates and diagnoses require independent review on production records.

The T+7 monitor alerts for a day, channel, and client version with at least 100 orders and more than 4% order-level mismatches. The thresholds are demonstration settings.
It flagged 126 baseline segments and 103 revised segments.

T+1 pending credits are tracked separately from delivery failures. T+7 reflects refunds observed through that cutoff. Organic orders and clicks outside the window are expected to have zero ad credit. Unexplained gaps remain visible for investigation.
