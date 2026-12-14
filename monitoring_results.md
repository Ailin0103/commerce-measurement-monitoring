# Monitoring and Incident Diagnosis

**Synthetic replay.** Two incidents were injected into 56 days of traffic.

| Day | Alerted metric | Change vs. baseline | Largest negative segment | Likely diagnosis |
| --- | --- | ---: | --- | --- |
| 50 | Ad Credits | -13.6% | live / legacy | Callback delivery failure |
| 53 | Paid Orders | -25.0% | search / current | Lower visit-to-order conversion |
| 53 | Net Gmv | -23.7% | search / current | Lower visit-to-order conversion |
| 53 | Ad Credits | -24.5% | search / legacy | Lower visit-to-order conversion |

The detector alerted on 2 unique days. 0 alerted days fell outside the two injected incidents.

On day 50, the legacy live client stopped sending attribution callbacks. The commerce order and net GMV monitors stayed within their alert thresholds. The shared SQL audit found delivery errors in the segment with the largest ad-credit decline.

On day 53, search visits stayed within their normal range while visit-to-order conversion fell. Commerce orders and net GMV triggered alerts. This was a business incident in the simulation.

Alerts use a 12% drop from the median of four prior same weekdays. Ad credits and net GMV use the T+7 payment cohort and are suitable for mature reporting, with seven days of settlement lag. Net GMV excludes refunds received by T+7. The paid-order count includes completed payments even if they later refund. Segment contributions use changes from a same-weekday mean and serve as diagnostic leads. This replay measures alert coverage and false-alert days, without estimating human investigation time.
