WITH eligible_clicks AS (
    SELECT o.order_id, c.click_id,
           ROW_NUMBER() OVER (
               PARTITION BY o.order_id ORDER BY c.clicked_at DESC, c.click_id DESC
           ) AS click_rank
    FROM orders AS o
    JOIN clicks AS c ON c.user_id = o.user_id
        AND c.clicked_at BETWEEN o.paid_at - :window_hours AND o.paid_at
),
latest_click AS (
    SELECT order_id, click_id FROM eligible_clicks WHERE click_rank = 1
),
observed AS (
    SELECT order_id, SUM(delta) AS net_credit,
           MAX(CASE WHEN delta = 1 THEN click_id END) AS credited_click
    FROM ad_events
    WHERE pipeline = :pipeline
      AND posted_at <= (
          SELECT paid_at + :maturity_hours FROM orders WHERE orders.order_id = ad_events.order_id
      )
    GROUP BY order_id
),
comparison AS (
    SELECT o.order_id, o.channel, o.client_version, o.paid_at / 24 AS cohort_day,
           CASE WHEN c.click_id IS NOT NULL AND o.is_test = 0 AND
                (o.refunded_at IS NULL OR o.refunded_at > o.paid_at + :maturity_hours)
                THEN 1 ELSE 0 END AS expected_credit,
           COALESCE(a.net_credit, 0) AS observed_credit,
           c.click_id AS expected_click,
           a.credited_click,
           o.is_test,
           o.refunded_at IS NOT NULL AND o.refunded_at <= o.paid_at + :maturity_hours AS refund_due,
           t.tracking_status
    FROM orders AS o
    LEFT JOIN latest_click AS c USING (order_id)
    LEFT JOIN observed AS a USING (order_id)
    LEFT JOIN telemetry AS t ON t.order_id = o.order_id AND t.pipeline = :pipeline
)
SELECT order_id, channel, client_version, cohort_day, expected_credit, observed_credit,
       CASE
           WHEN expected_credit = observed_credit
                AND (expected_credit = 0 OR expected_click = credited_click) THEN 'matched'
           WHEN is_test THEN 'test_order_credit'
           WHEN refund_due AND observed_credit > 0 THEN 'missing_refund_reversal'
           WHEN expected_click IS NULL AND observed_credit <> 0 THEN 'window_rule_mismatch'
           WHEN observed_credit > 1 THEN 'duplicate_credit'
           WHEN expected_credit = observed_credit THEN 'wrong_click'
           WHEN tracking_status = 'delivery_failed' THEN 'event_delivery_failure'
           WHEN tracking_status = 'pending' THEN 'pending_delivery'
           ELSE 'unexplained_gap'
       END AS diagnosis
FROM comparison
ORDER BY order_id
