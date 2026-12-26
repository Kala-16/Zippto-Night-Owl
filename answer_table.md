# Zippto Night Owl - Answer Table

| # | Answer | Query logic |
|---|---|---|
| 1 | **316,981** | `SELECT COUNT(*) FROM delivered_cleaned;` |
| 2 | **Bengaluru 32,123,771.74; Mumbai 29,164,027.49; Gurugram 17,017,372.66; Hyderabad 16,815,852.52** (INR) | `SELECT city, SUM(delivered_gmv) + SUM(refund_gmv) FROM cleaned_orders LEFT JOIN refunds ON original_order_id GROUP BY city HAVING original_created_at >= '2026-09-28 00:00 IST' ORDER BY net_gmv DESC;` |
| 3 | **16.8904%** | `100.0 * SUM(is_night) / COUNT(*) FROM delivered_cleaned WHERE created_at_ist >= '2026-09-28 00:00 IST';` |
| 4 | **Night 475.075972; Day 575.300771** (INR) | `SELECT is_night, AVG(gmv) FROM delivered_cleaned WHERE created_at_ist >= '2026-09-28 00:00 IST' GROUP BY is_night;` |
| 5 | **Night 80.312170%; Day 66.584016%** | `SELECT is_night, 100.0 * AVG(delivered_minutes <= promised_minutes) FROM delivered_cleaned WHERE created_at_ist >= '2026-09-28 00:00 IST' GROUP BY is_night;` |
| 6 | **Night -21.5218; Day 97.1743** (INR per order) | Night/day revenue: `22% * (GMV - discount) + delivery_fee`; subtract rider cost by hour and INR 7 packaging. Allocate `2300 * night_enabled_store_nights` across night orders. |
| 7 | **Hyderabad, -52.1431** (INR per night order) | Compute each city's night CM with its night-enabled store-nights, then `ORDER BY night_cm ASC LIMIT 1`. |
| 8 | **85.7159%** | `SELECT 100.0 * COUNT_IF(night_order_count >= 2) / COUNT(*) FROM (SELECT customer_id, COUNT(*) AS night_order_count FROM delivered_cleaned WHERE is_night AND created_at_ist >= '2026-09-28 00:00 IST' GROUP BY customer_id);` |
| 9 | **Night 2.718752%; Day 1.810398%** | `100.0 * SUM(ABS(refund_gmv)) / SUM(delivered_gmv)`, mapped to the original order's night/day flag, by night/day. |
| 10 | **3,702** | `COUNT(raw rows) - COUNT(DISTINCT order_id)` |
| 11 | **102,224** | `COUNT(*) FROM raw_orders WHERE created_at LIKE '%Z';` |
| 12 | **Free delivery 0.746706; Control 0.650129 night orders per assigned user; Lift 14.8550%** | Join since-launch night delivered orders to `experiment_assignment`; divide night orders by assigned users in the group; `lift = (free/control - 1) * 100`. |
