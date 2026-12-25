-- ============================================================================
-- Zippto Night Owl: Data Cleaning Pipeline & DuckDB Schema
-- Creates raw views and cleaned analytical tables in zippto.duckdb
-- ============================================================================

-- 1. Load raw tables
CREATE OR REPLACE TABLE raw_orders AS
SELECT * FROM read_csv_auto('data/orders.csv', header=true, all_varchar=false,
    types={'created_at': 'VARCHAR', 'promo_code': 'VARCHAR', 'is_test': 'BOOLEAN'});

CREATE OR REPLACE TABLE dim_customers AS
SELECT * FROM read_csv_auto('data/customers.csv', header=true);

CREATE OR REPLACE TABLE dim_stores AS
SELECT * FROM read_csv_auto('data/stores.csv', header=true);

CREATE OR REPLACE TABLE dim_riders AS
SELECT * FROM read_csv_auto('data/riders.csv', header=true);

CREATE OR REPLACE TABLE dim_experiment AS
SELECT * FROM read_csv_auto('data/experiment_assignment.csv', header=true);

CREATE OR REPLACE TABLE cost_rider_by_hour AS
SELECT * FROM read_csv_auto('data/cost_rider_by_hour.csv', header=true);

-- 2. Stage 1: Standardize city spellings, convert UTC timestamps to IST, normalize promo_code
CREATE OR REPLACE TABLE stg_orders AS
SELECT
    order_id,
    customer_id,
    store_id,
    rider_id,
    city AS city_raw,
    CASE lower(trim(city))
        WHEN 'bengaluru' THEN 'Bengaluru'
        WHEN 'bangalore' THEN 'Bengaluru'
        WHEN 'blr'       THEN 'Bengaluru'
        WHEN 'mumbai'    THEN 'Mumbai'
        WHEN 'bombay'    THEN 'Mumbai'
        WHEN 'gurugram'  THEN 'Gurugram'
        WHEN 'gurgaon'   THEN 'Gurugram'
        WHEN 'hyderabad' THEN 'Hyderabad'
        WHEN 'hyd'       THEN 'Hyderabad'
        ELSE trim(city)
    END AS city,
    created_at AS created_at_raw,
    source_system,
    (source_system = 'legacy_pos' OR created_at LIKE '%Z') AS is_utc_raw,
    CASE
        WHEN source_system = 'legacy_pos' OR created_at LIKE '%Z'
            THEN strptime(replace(created_at, 'Z', ''), '%Y-%m-%dT%H:%M:%S') + INTERVAL 330 MINUTE
        ELSE CAST(created_at AS TIMESTAMP)
    END AS created_at_ist,
    status,
    gmv,
    discount,
    delivery_fee,
    NULLIF(trim(COALESCE(promo_code, '')), '') AS promo_code,
    promised_minutes,
    delivered_minutes,
    is_test
FROM raw_orders;

-- 3. Stage 2: Deduplicate on order_id (preferring canonical app/IST row and clean city spelling)
-- Note: Exact dupes (1,133), city-variant dupes, and UTC/IST source-variant dupes
-- are all collapsed into 1 row per unique order_id (3,702 excess rows removed total;
-- 3,685 non-test excess rows if test orders are filtered first).
CREATE OR REPLACE TABLE dedup_orders AS
WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY
                CASE WHEN source_system = 'app' THEN 0 ELSE 1 END,
                CASE WHEN city_raw = city THEN 0 ELSE 1 END,
                created_at_ist ASC
        ) AS rn
    FROM stg_orders
)
SELECT * EXCLUDE (rn)
FROM ranked
WHERE rn = 1;

-- 4. Stage 3: Filter out internal test orders (is_test = TRUE, all have O-prefix 'T0...' & customer 'C_TEST...')
CREATE OR REPLACE TABLE clean_all_events AS
SELECT *
FROM dedup_orders
WHERE NOT is_test;

-- 5. Separate refund rows (linked by base_order_id = replace(order_id, '-R', ''))
CREATE OR REPLACE TABLE clean_refunds AS
SELECT
    replace(order_id, '-R', '') AS order_id,
    order_id AS refund_row_id,
    created_at_ist AS refunded_at_ist,
    gmv AS refund_gmv_neg,
    abs(gmv) AS refund_gmv
FROM clean_all_events
WHERE status = 'REFUNDED';

-- 6. Final cleaned DELIVERED orders table enriched with dimensions, refunds, flags, and costs
CREATE OR REPLACE TABLE clean_delivered_orders AS
SELECT
    o.order_id,
    o.customer_id,
    o.store_id,
    o.rider_id,
    o.city,
    o.created_at_ist,
    CAST(o.created_at_ist AS DATE) AS order_date_ist,
    EXTRACT(hour FROM o.created_at_ist)::INT AS order_hour_ist,
    -- Week 1 starts Mon 2026-08-03; Launch Week 9 starts Mon 2026-09-28
    (FLOOR(DATEDIFF('day', DATE '2026-08-03', CAST(o.created_at_ist AS DATE)) / 7.0)::INT + 1) AS week_num,
    DATE '2026-08-03' + (FLOOR(DATEDIFF('day', DATE '2026-08-03', CAST(o.created_at_ist AS DATE)) / 7.0)::INT * 7) AS week_start,
    EXTRACT(isodow FROM o.created_at_ist)::INT AS iso_dow,
    (o.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS is_since_launch,
    (EXTRACT(hour FROM o.created_at_ist) >= 0 AND EXTRACT(hour FROM o.created_at_ist) < 4) AS is_night,
    CASE
        WHEN EXTRACT(hour FROM o.created_at_ist) BETWEEN 0 AND 3 THEN 'Night (00-04)'
        WHEN EXTRACT(hour FROM o.created_at_ist) BETWEEN 4 AND 5 THEN 'Early Morning (04-06)'
        WHEN EXTRACT(hour FROM o.created_at_ist) BETWEEN 6 AND 11 THEN 'Morning (06-12)'
        WHEN EXTRACT(hour FROM o.created_at_ist) BETWEEN 12 AND 17 THEN 'Afternoon (12-18)'
        WHEN EXTRACT(hour FROM o.created_at_ist) BETWEEN 18 AND 21 THEN 'Evening Peak (18-22)'
        ELSE 'Late Night (22-24)'
    END AS hour_band,
    o.source_system AS kept_source_system,
    o.gmv,
    o.discount,
    o.delivery_fee,
    o.promo_code,
    o.promised_minutes,
    o.delivered_minutes,
    (o.delivered_minutes <= o.promised_minutes) AS is_on_time,
    COALESCE(r.refund_gmv, 0.0) AS refund_gmv,
    (r.refund_gmv IS NOT NULL) AS is_refunded,
    (o.gmv - COALESCE(r.refund_gmv, 0.0)) AS net_gmv,
    s.night_enabled,
    c.signup_date,
    e.experiment_group,
    cr.rider_cost_per_order AS rider_cost,
    7.0 AS packaging_cost,
    -- Revenue before night store cost:
    -- 22% of (GMV - discount) + delivery_fee
    0.22 * (o.gmv - o.discount) + o.delivery_fee AS net_revenue_pre_refund,
    -- Also track refund-adjusted revenue for sensitivity analysis
    0.22 * (o.gmv - o.discount - COALESCE(r.refund_gmv, 0.0)) + o.delivery_fee AS net_revenue_post_refund
FROM clean_all_events o
LEFT JOIN clean_refunds r ON o.order_id = r.order_id
LEFT JOIN dim_stores s ON o.store_id = s.store_id
LEFT JOIN dim_customers c ON o.customer_id = c.customer_id
LEFT JOIN dim_experiment e ON o.customer_id = e.customer_id
LEFT JOIN cost_rider_by_hour cr ON EXTRACT(hour FROM o.created_at_ist)::INT = cr.hour
WHERE o.status = 'DELIVERED';

-- 7. Store-nights spine (all 16 night-enabled stores x 56 nights since launch = 896 store-nights)
CREATE OR REPLACE TABLE night_store_nights AS
WITH dates AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM generate_series(DATE '2026-09-28', DATE '2026-11-22', INTERVAL 1 DAY) t(d)
),
ns_orders AS (
    SELECT
        store_id,
        order_date_ist AS night_date,
        COUNT(*) AS night_orders
    FROM clean_delivered_orders
    WHERE is_since_launch AND is_night
    GROUP BY 1, 2
)
SELECT
    s.store_id,
    s.city,
    d.night_date,
    (FLOOR(DATEDIFF('day', DATE '2026-08-03', d.night_date) / 7.0)::INT + 1) AS week_num,
    2300.0 AS night_store_cost_inr,
    COALESCE(o.night_orders, 0) AS night_orders
FROM dim_stores s
CROSS JOIN dates d
LEFT JOIN ns_orders o ON s.store_id = o.store_id AND d.night_date = o.night_date
WHERE s.night_enabled = TRUE;

-- 8. Also retain clean cancelled orders for diagnostic checks
CREATE OR REPLACE TABLE clean_cancelled_orders AS
SELECT o.*, s.night_enabled, e.experiment_group
FROM clean_all_events o
LEFT JOIN dim_stores s ON o.store_id = s.store_id
LEFT JOIN dim_experiment e ON o.customer_id = e.customer_id
WHERE o.status = 'CANCELLED';
