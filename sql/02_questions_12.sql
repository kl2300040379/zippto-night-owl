-- ============================================================================
-- Zippto Night Owl: All 12 Business Questions (Cleaned Data, IST, Post-Launch)
-- Definitions:
--   Night = 00:00 <= hour(created_at_ist) < 04:00 IST, Day = everything else
--   Since launch = created_at_ist >= '2026-09-28 00:00:00' IST (Weeks 9-16)
--   Gross margin on goods = 22%, packaging = INR 7/order, night store cost = INR 2,300/store-night
-- ============================================================================

-- Q1: How many delivered orders are there after cleaning (all 16 weeks)?
SELECT 'Q01' AS q, COUNT(*) AS delivered_orders_all_16w
FROM clean_delivered_orders;

-- Q2: Net GMV (GMV minus refunds) by city since launch, ranked
SELECT
    city,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS gross_gmv,
    ROUND(SUM(refund_gmv), 2) AS total_refunds,
    ROUND(SUM(net_gmv), 2) AS net_gmv,
    RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS gmv_rank
FROM clean_delivered_orders
WHERE is_since_launch
GROUP BY city
ORDER BY net_gmv DESC;

-- Q3: Share of orders since launch that are night orders (%)
SELECT
    COUNT(*) AS total_orders_since_launch,
    SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
    SUM(CASE WHEN NOT is_night THEN 1 ELSE 0 END) AS day_orders,
    ROUND(100.0 * SUM(CASE WHEN is_night THEN 1 ELSE 0 END) / COUNT(*), 4) AS night_share_pct
FROM clean_delivered_orders
WHERE is_since_launch;

-- Q4: Average order value (GMV) of night and day orders since launch
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS avg_gmv_aov,
    ROUND(AVG(net_gmv), 2) AS avg_net_gmv
FROM clean_delivered_orders
WHERE is_since_launch
GROUP BY is_night
ORDER BY is_night DESC;

-- Q5: On-time % (delivered_minutes <= promised_minutes) for night and day orders since launch
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart,
    COUNT(*) AS orders,
    SUM(CASE WHEN is_on_time THEN 1 ELSE 0 END) AS on_time_orders,
    ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 4) AS on_time_pct,
    ROUND(AVG(delivered_minutes), 2) AS avg_delivered_min,
    ROUND(AVG(promised_minutes), 2) AS avg_promised_min
FROM clean_delivered_orders
WHERE is_since_launch
GROUP BY is_night
ORDER BY is_night DESC;

-- Q6: Contribution margin per order for night and day orders since launch
-- (net revenue after discounts, minus rider cost, packaging, and night store cost incl. zero-order store-nights)
WITH store_cost_total AS (
    SELECT SUM(night_store_cost_inr) AS total_night_store_cost,
           COUNT(*) AS total_store_nights,
           SUM(CASE WHEN night_orders = 0 THEN 1 ELSE 0 END) AS zero_order_store_nights
    FROM night_store_nights
)
SELECT
    CASE WHEN o.is_night THEN 'Night' ELSE 'Day' END AS daypart,
    COUNT(*) AS orders,
    ROUND(AVG(o.gmv), 2) AS avg_gmv,
    ROUND(AVG(o.discount), 2) AS avg_discount,
    ROUND(AVG(o.delivery_fee), 2) AS avg_delivery_fee,
    ROUND(AVG(o.net_revenue_pre_refund), 2) AS avg_net_rev_spec,
    ROUND(AVG(o.rider_cost), 2) AS avg_rider_cost,
    ROUND(AVG(o.packaging_cost), 2) AS avg_packaging_cost,
    ROUND(CASE WHEN o.is_night THEN MAX(sc.total_night_store_cost) / COUNT(*) ELSE 0.0 END, 2) AS avg_store_cost,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost)
          - CASE WHEN o.is_night THEN MAX(sc.total_night_store_cost) / COUNT(*) ELSE 0.0 END, 2) AS cm_per_order_spec,
    -- Also show sensitivity subtracting 22% of refunds (i.e. net revenue on unrefunded GMV)
    ROUND(AVG(o.net_revenue_post_refund - o.rider_cost - o.packaging_cost)
          - CASE WHEN o.is_night THEN MAX(sc.total_night_store_cost) / COUNT(*) ELSE 0.0 END, 2) AS cm_per_order_refund_22pct,
    -- And sensitivity subtracting 100% of refund_gmv
    ROUND(AVG(o.net_revenue_pre_refund - o.refund_gmv - o.rider_cost - o.packaging_cost)
          - CASE WHEN o.is_night THEN MAX(sc.total_night_store_cost) / COUNT(*) ELSE 0.0 END, 2) AS cm_per_order_refund_100pct
FROM clean_delivered_orders o
CROSS JOIN store_cost_total sc
WHERE o.is_since_launch
GROUP BY o.is_night
ORDER BY o.is_night DESC;

-- Q7: Which city has the most negative contribution margin per night order?
WITH city_store_cost AS (
    SELECT city, SUM(night_store_cost_inr) AS store_cost, COUNT(*) AS store_nights,
           SUM(CASE WHEN night_orders = 0 THEN 1 ELSE 0 END) AS zero_order_nights
    FROM night_store_nights
    GROUP BY city
)
SELECT
    o.city,
    COUNT(*) AS night_orders,
    sc.store_nights,
    sc.zero_order_nights,
    ROUND(AVG(o.gmv), 2) AS avg_gmv,
    ROUND(AVG(o.net_revenue_pre_refund), 2) AS avg_net_rev,
    ROUND(AVG(o.rider_cost), 2) AS avg_rider_cost,
    ROUND(AVG(o.packaging_cost), 2) AS avg_packaging_cost,
    ROUND(sc.store_cost / COUNT(*), 2) AS avg_store_cost,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sc.store_cost / COUNT(*), 2) AS cm_per_night_order_spec,
    ROUND(AVG(o.net_revenue_post_refund - o.rider_cost - o.packaging_cost) - sc.store_cost / COUNT(*), 2) AS cm_per_night_order_ref22,
    ROUND(AVG(o.net_revenue_pre_refund - o.refund_gmv - o.rider_cost - o.packaging_cost) - sc.store_cost / COUNT(*), 2) AS cm_per_night_order_ref100,
    ROUND(SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sc.store_cost, 2) AS total_night_cm_spec
FROM clean_delivered_orders o
JOIN city_store_cost sc ON o.city = sc.city
WHERE o.is_since_launch AND o.is_night
GROUP BY o.city, sc.store_cost, sc.store_nights, sc.zero_order_nights
ORDER BY cm_per_night_order_spec ASC;

-- Q8: Night repeat rate (% of night customers since launch with 2+ night orders)
WITH cust_night AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM clean_delivered_orders
    WHERE is_since_launch AND is_night
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS unique_night_customers,
    SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_night_customers,
    ROUND(100.0 * SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*), 4) AS night_repeat_rate_pct
FROM cust_night;

-- Q9: Refund rate (refunded GMV as % of GMV) for night and day orders since launch
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart,
    COUNT(*) AS orders,
    SUM(CASE WHEN is_refunded THEN 1 ELSE 0 END) AS refunded_order_count,
    ROUND(100.0 * AVG(CASE WHEN is_refunded THEN 1.0 ELSE 0.0 END), 4) AS refund_order_rate_pct,
    ROUND(SUM(refund_gmv), 2) AS total_refunded_gmv,
    ROUND(SUM(gmv), 2) AS total_gmv,
    ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 4) AS refund_gmv_rate_pct
FROM clean_delivered_orders
WHERE is_since_launch
GROUP BY is_night
ORDER BY is_night DESC;

-- Q10: Duplicate order rows removed (total raw vs unique order_id, plus exact & non-test breakdown)
SELECT
    (SELECT COUNT(*) FROM raw_orders) AS raw_rows,
    (SELECT COUNT(DISTINCT order_id) FROM raw_orders) AS unique_order_ids,
    (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(DISTINCT order_id) FROM raw_orders) AS duplicate_rows_removed_total,
    (SELECT COUNT(*) FROM raw_orders WHERE NOT is_test) - (SELECT COUNT(DISTINCT order_id) FROM raw_orders WHERE NOT is_test) AS duplicate_rows_removed_non_test,
    (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM raw_orders)) AS exact_duplicate_rows_only;

-- Q11: Raw rows with timestamps stamped in UTC
SELECT
    COUNT(*) AS raw_rows_utc,
    SUM(CASE WHEN created_at LIKE '%Z' THEN 1 ELSE 0 END) AS raw_rows_ending_Z,
    SUM(CASE WHEN source_system = 'legacy_pos' THEN 1 ELSE 0 END) AS raw_rows_legacy_pos,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM raw_orders), 2) AS pct_of_raw
FROM raw_orders
WHERE source_system = 'legacy_pos' OR created_at LIKE '%Z';

-- Q12: Experiment: night orders per assigned user in free_delivery vs control since launch, and % lift
WITH assigned AS (
    SELECT experiment_group, COUNT(DISTINCT customer_id) AS assigned_users
    FROM dim_experiment
    GROUP BY experiment_group
),
night_by_grp AS (
    SELECT
        experiment_group,
        COUNT(*) AS night_orders,
        COUNT(DISTINCT customer_id) AS night_buyers
    FROM clean_delivered_orders
    WHERE is_since_launch AND is_night
    GROUP BY experiment_group
),
rates AS (
    SELECT
        a.experiment_group,
        a.assigned_users,
        COALESCE(n.night_orders, 0) AS night_orders,
        COALESCE(n.night_buyers, 0) AS night_buyers,
        1.0 * COALESCE(n.night_orders, 0) / a.assigned_users AS night_orders_per_user,
        100.0 * COALESCE(n.night_buyers, 0) / a.assigned_users AS night_conv_pct
    FROM assigned a
    LEFT JOIN night_by_grp n ON a.experiment_group = n.experiment_group
)
SELECT
    experiment_group,
    assigned_users,
    night_orders,
    night_buyers,
    ROUND(night_orders_per_user, 6) AS night_orders_per_user,
    ROUND(night_conv_pct, 4) AS night_conv_pct,
    ROUND(100.0 * (night_orders_per_user / (SELECT night_orders_per_user FROM rates WHERE experiment_group = 'control') - 1.0), 4) AS lift_pct_vs_control
FROM rates
ORDER BY experiment_group DESC;
