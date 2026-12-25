import json
import math
import duckdb
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LinearRegression
import statsmodels.api as sm
from statsmodels.tsa.holtwinters import ExponentialSmoothing

con = duckdb.connect('/home/antigravity/zippto_night_owl/zippto.duckdb')
out = {}

# ============================================================================
# 1. DATA QUALITY AUDIT (M1) + IMPACT OF UTC/IST & DEDUP BUGS
# ============================================================================
print("=== M1: DATA QUALITY DEEP DIVE ===")
m1 = {}
m1['raw_rows'] = int(con.execute("SELECT COUNT(*) FROM raw_orders").fetchone()[0])
m1['exact_dupes'] = int(con.execute("SELECT COUNT(*) - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM raw_orders)) FROM raw_orders").fetchone()[0])
m1['total_oid_dupes'] = int(con.execute("SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM raw_orders").fetchone()[0])
m1['nontest_oid_dupes'] = int(con.execute("SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM raw_orders WHERE NOT is_test").fetchone()[0])
m1['non_exact_dupes'] = m1['total_oid_dupes'] - m1['exact_dupes']
m1['raw_test_rows'] = int(con.execute("SELECT COUNT(*) FROM raw_orders WHERE is_test").fetchone()[0])
m1['dedup_test_rows'] = int(con.execute("SELECT COUNT(*) FROM dedup_orders WHERE is_test").fetchone()[0])
m1['raw_utc_rows'] = int(con.execute("SELECT COUNT(*) FROM stg_orders WHERE is_utc_raw").fetchone()[0])
m1['dedup_nontest_utc_delivered'] = int(con.execute("SELECT COUNT(*) FROM clean_all_events WHERE status='DELIVERED' AND is_utc_raw").fetchone()[0])

# Show duplicate category breakdown (exact vs city-variant vs source/ts-variant vs both)
dup_breakdown = con.execute("""
WITH g AS (
    SELECT
        order_id,
        status,
        COUNT(*) AS cnt,
        COUNT(DISTINCT city_raw) AS n_city,
        COUNT(DISTINCT source_system) AS n_src,
        COUNT(DISTINCT created_at_raw) AS n_ts
    FROM stg_orders
    GROUP BY order_id, status
    HAVING COUNT(*) > 1
)
SELECT
    CASE
        WHEN n_city > 1 AND n_src > 1 THEN 'City + UTC/IST source variant'
        WHEN n_city > 1 THEN 'City spelling variant only'
        WHEN n_src > 1 THEN 'UTC/IST source variant only'
        ELSE 'Exact duplicate row'
    END AS dup_type,
    COUNT(*) AS distinct_order_ids_affected,
    SUM(cnt - 1) AS excess_rows_removed
FROM g
GROUP BY 1
ORDER BY 3 DESC
""").df()
print("Duplicate breakdown:")
print(dup_breakdown.to_string(index=False))
m1['dup_breakdown'] = dup_breakdown.to_dict(orient='records')

# Compare naive (unconverted timestamps) vs cleaned night order counts since launch
utc_impact = con.execute("""
WITH d AS (
    SELECT
        o.order_id,
        o.is_utc_raw,
        o.created_at_ist,
        CASE
            WHEN o.is_utc_raw THEN strptime(replace(o.created_at_raw, 'Z', ''), '%Y-%m-%dT%H:%M:%S')
            ELSE o.created_at_ist
        END AS naive_ts
    FROM clean_all_events o
    WHERE o.status = 'DELIVERED'
)
SELECT
    COUNT(*) FILTER (WHERE created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' AND EXTRACT(hour FROM created_at_ist) BETWEEN 0 AND 3) AS true_night_since_launch,
    COUNT(*) FILTER (WHERE naive_ts >= TIMESTAMP '2026-09-28 00:00:00' AND EXTRACT(hour FROM naive_ts) BETWEEN 0 AND 3) AS naive_night_since_launch,
    COUNT(*) FILTER (WHERE is_utc_raw AND created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' AND EXTRACT(hour FROM created_at_ist) BETWEEN 0 AND 3) AS true_night_was_utc,
    COUNT(*) FILTER (WHERE is_utc_raw AND created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' AND EXTRACT(hour FROM created_at_ist) BETWEEN 0 AND 3 AND EXTRACT(hour FROM naive_ts) NOT BETWEEN 0 AND 3) AS missed_by_naive,
    COUNT(*) FILTER (WHERE is_utc_raw AND naive_ts >= TIMESTAMP '2026-09-28 00:00:00' AND EXTRACT(hour FROM naive_ts) BETWEEN 0 AND 3 AND EXTRACT(hour FROM created_at_ist) NOT BETWEEN 0 AND 3) AS false_pos_in_naive,
    COUNT(*) FILTER (WHERE is_utc_raw AND CAST(created_at_ist AS DATE) != CAST(naive_ts AS DATE)) AS date_shifted_all_16w
FROM d
""").df()
print("\nUTC -> IST conversion impact:")
print(utc_impact.to_string(index=False))
m1['utc_impact'] = utc_impact.to_dict(orient='records')[0]

# Check refund timestamp shift impact (day vs night misclassification if NOT joined on order_id)
ref_shift = con.execute("""
SELECT
    COUNT(*) AS total_refunds_16w,
    COUNT(*) FILTER (WHERE d.is_since_launch AND d.is_night) AS night_refunds_by_order_ts,
    COUNT(*) FILTER (WHERE r.refunded_at_ist >= TIMESTAMP '2026-09-28 00:00:00' AND EXTRACT(hour FROM r.refunded_at_ist) BETWEEN 0 AND 3) AS night_refunds_by_refund_ts,
    COUNT(*) FILTER (WHERE d.is_since_launch AND d.is_night AND EXTRACT(hour FROM r.refunded_at_ist) NOT BETWEEN 0 AND 3) AS night_orders_refunded_in_day,
    COUNT(*) FILTER (WHERE d.is_since_launch AND NOT d.is_night AND EXTRACT(hour FROM r.refunded_at_ist) BETWEEN 0 AND 3) AS day_orders_refunded_at_night
FROM clean_refunds r
JOIN clean_delivered_orders d ON r.order_id = d.order_id
""").df()
print("\nRefund timestamp (+6h) shift impact:")
print(ref_shift.to_string(index=False))
m1['ref_shift'] = ref_shift.to_dict(orient='records')[0]

# Check city raw spellings
city_audit = con.execute("""
SELECT city_raw, city, COUNT(*) AS raw_rows,
       SUM(CASE WHEN city_raw != city THEN 1 ELSE 0 END) AS non_canonical_rows
FROM stg_orders
GROUP BY 1, 2
ORDER BY 2, 3 DESC
""").df()
m1['city_variants_total_rows'] = int(city_audit['non_canonical_rows'].sum())
print(f"\nTotal raw rows with non-canonical city spelling: {m1['city_variants_total_rows']}")
print(city_audit.to_string(index=False))
m1['city_audit'] = city_audit.to_dict(orient='records')

# Check referential integrity & missing/outliers
ref_checks = con.execute("""
SELECT
    (SELECT COUNT(*) FROM clean_all_events WHERE gmv = 0) AS zero_gmv,
    (SELECT COUNT(*) FROM clean_all_events WHERE status = 'DELIVERED' AND (gmv < 0 OR discount < 0 OR delivery_fee < 0)) AS neg_delivered_money,
    (SELECT COUNT(*) FROM clean_all_events WHERE status = 'DELIVERED' AND delivered_minutes IS NULL) AS null_deliv_min,
    (SELECT COUNT(*) FROM clean_all_events WHERE status = 'DELIVERED' AND delivered_minutes <= 0) AS nonpos_deliv_min,
    (SELECT COUNT(*) FROM clean_all_events o LEFT JOIN dim_customers c ON o.customer_id = c.customer_id WHERE c.customer_id IS NULL) AS orphan_cust,
    (SELECT COUNT(*) FROM clean_all_events o LEFT JOIN dim_stores s ON o.store_id = s.store_id WHERE s.store_id IS NULL) AS orphan_store,
    (SELECT COUNT(*) FROM clean_all_events o LEFT JOIN dim_riders r ON o.rider_id = r.rider_id WHERE r.rider_id IS NULL) AS orphan_rider,
    (SELECT COUNT(*) FROM clean_all_events o LEFT JOIN dim_experiment e ON o.customer_id = e.customer_id WHERE e.customer_id IS NULL) AS orphan_exp,
    (SELECT COUNT(*) FROM clean_delivered_orders WHERE is_night AND NOT is_since_launch) AS pre_launch_night_orders,
    (SELECT COUNT(*) FROM clean_delivered_orders WHERE is_night AND NOT night_enabled) AS non_enabled_night_orders
""").df()
print("\nReferential & sanity checks:")
print(ref_checks.to_string(index=False))
m1['sanity_checks'] = ref_checks.to_dict(orient='records')[0]
out['m1'] = m1

# ============================================================================
# 2. UNIT ECONOMICS DEEP DIVE (M2)
# ============================================================================
print("\n=== M2: UNIT ECONOMICS ===")
total_store_cost = float(con.execute("SELECT SUM(night_store_cost_inr) FROM night_store_nights").fetchone()[0])

ue_hour_band = con.execute(f"""
SELECT
    hour_band,
    MIN(order_hour_ist) AS min_hr,
    COUNT(*) AS orders,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS order_share_pct,
    ROUND(AVG(gmv), 2) AS avg_gmv,
    ROUND(AVG(discount), 2) AS avg_discount,
    ROUND(AVG(delivery_fee), 2) AS avg_delivery_fee,
    ROUND(AVG(net_revenue_pre_refund), 2) AS avg_net_rev,
    ROUND(AVG(rider_cost), 2) AS avg_rider_cost,
    ROUND(AVG(packaging_cost), 2) AS avg_packaging_cost,
    ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS avg_var_cm,
    ROUND(CASE WHEN MIN(order_hour_ist) = 0 THEN {total_store_cost} / COUNT(*) ELSE 0.0 END, 2) AS avg_store_cost,
    ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost)
          - CASE WHEN MIN(order_hour_ist) = 0 THEN {total_store_cost} / COUNT(*) ELSE 0.0 END, 2) AS avg_cm_spec,
    ROUND(AVG(net_revenue_post_refund - rider_cost - packaging_cost)
          - CASE WHEN MIN(order_hour_ist) = 0 THEN {total_store_cost} / COUNT(*) ELSE 0.0 END, 2) AS avg_cm_ref22,
    ROUND(SUM(net_revenue_pre_refund - rider_cost - packaging_cost)
          - CASE WHEN MIN(order_hour_ist) = 0 THEN {total_store_cost} ELSE 0.0 END, 2) AS total_cm_spec,
    ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
    ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_rate_pct
FROM clean_delivered_orders
WHERE is_since_launch
GROUP BY hour_band
ORDER BY min_hr
""").df()
print("\nBy Hour Band (Since Launch):")
print(ue_hour_band.to_string(index=False))

# Store-night breakeven & city breakdown
ue_city_night = con.execute("""
WITH cs AS (
    SELECT city, SUM(night_store_cost_inr) AS store_cost, COUNT(*) AS store_nights,
           SUM(night_orders) AS total_orders
    FROM night_store_nights
    GROUP BY city
)
SELECT
    o.city,
    COUNT(*) AS night_orders,
    cs.store_nights,
    ROUND(1.0 * COUNT(*) / cs.store_nights, 2) AS orders_per_store_night,
    ROUND(AVG(o.gmv), 2) AS avg_gmv,
    ROUND(AVG(o.discount), 2) AS avg_discount,
    ROUND(AVG(o.delivery_fee), 2) AS avg_delivery_fee,
    ROUND(AVG(o.net_revenue_pre_refund), 2) AS avg_net_rev,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost), 2) AS avg_var_cm,
    ROUND(2300.0 / AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost), 2) AS breakeven_orders_per_sn,
    ROUND(cs.store_cost / COUNT(*), 2) AS avg_store_cost,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - cs.store_cost / COUNT(*), 2) AS avg_cm_spec,
    ROUND(SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - cs.store_cost, 2) AS total_cm_spec,
    ROUND(100.0 * AVG(CASE WHEN o.is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
    ROUND(100.0 * SUM(o.refund_gmv) / SUM(o.gmv), 2) AS refund_rate_pct
FROM clean_delivered_orders o
JOIN cs ON o.city = cs.city
WHERE o.is_since_launch AND o.is_night
GROUP BY o.city, cs.store_cost, cs.store_nights
ORDER BY avg_cm_spec DESC
""").df()
print("\nNight Unit Economics & Breakeven by City:")
print(ue_city_night.to_string(index=False))

# By City x Experiment Group (Night) — CRUCIAL insight!
ue_city_exp = con.execute("""
SELECT
    city,
    experiment_group,
    COUNT(*) AS night_orders,
    ROUND(AVG(gmv), 2) AS avg_gmv,
    ROUND(AVG(discount), 2) AS avg_discount,
    ROUND(AVG(delivery_fee), 2) AS avg_delivery_fee,
    ROUND(AVG(net_revenue_pre_refund), 2) AS avg_net_rev,
    ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS avg_var_cm,
    ROUND(2300.0 / AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS breakeven_orders_per_sn,
    ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost) - (2300.0 / (COUNT(*) / 224.0 * 2)), 2) AS implied_cm_if_100pct_rollout
FROM clean_delivered_orders
WHERE is_since_launch AND is_night
GROUP BY city, experiment_group
ORDER BY city, experiment_group
""").df()
print("\nNight Variable CM by City x Experiment Group:")
print(ue_city_exp.to_string(index=False))

# Store-level performance (all 16 night-enabled stores)
ue_store = con.execute("""
WITH sn AS (
    SELECT store_id, city, COUNT(*) AS store_nights, SUM(night_store_cost_inr) AS store_cost
    FROM night_store_nights
    GROUP BY store_id, city
)
SELECT
    o.store_id,
    o.city,
    COUNT(*) AS night_orders,
    ROUND(1.0 * COUNT(*) / sn.store_nights, 2) AS orders_per_sn,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost), 2) AS var_cm_per_order,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sn.store_cost / COUNT(*), 2) AS cm_per_order,
    ROUND(SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sn.store_cost, 2) AS total_cm
FROM clean_delivered_orders o
JOIN sn ON o.store_id = sn.store_id
WHERE o.is_since_launch AND o.is_night
GROUP BY o.store_id, o.city, sn.store_nights, sn.store_cost
ORDER BY cm_per_order DESC
""").df()
print("\nStore-level Night Performance (16 stores):")
print(ue_store.to_string(index=False))

# Weekly Night Economics Trend (Weeks 9-16)
ue_weekly = con.execute("""
WITH sn AS (
    SELECT week_num, SUM(night_store_cost_inr) AS store_cost, COUNT(*) AS store_nights
    FROM night_store_nights
    GROUP BY week_num
)
SELECT
    o.week_num,
    MIN(o.week_start)::VARCHAR AS week_start,
    COUNT(*) AS night_orders,
    ROUND(1.0 * COUNT(*) / sn.store_nights, 2) AS orders_per_sn,
    ROUND(AVG(o.gmv), 2) AS avg_gmv,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost), 2) AS var_cm_per_order,
    ROUND(sn.store_cost / COUNT(*), 2) AS store_cost_per_order,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sn.store_cost / COUNT(*), 2) AS cm_per_order,
    ROUND(SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sn.store_cost, 2) AS total_cm,
    ROUND(100.0 * AVG(CASE WHEN o.is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct
FROM clean_delivered_orders o
JOIN sn ON o.week_num = sn.week_num
WHERE o.is_since_launch AND o.is_night
GROUP BY o.week_num, sn.store_cost, sn.store_nights
ORDER BY o.week_num
""").df()
print("\nWeekly Night Economics (Weeks 9-16):")
print(ue_weekly.to_string(index=False))

# Weekly Day vs Night City-level Economics (for checking if any city turns positive by Week 16!)
ue_city_week = con.execute("""
WITH sn AS (
    SELECT city, week_num, SUM(night_store_cost_inr) AS store_cost, COUNT(*) AS store_nights
    FROM night_store_nights
    GROUP BY city, week_num
)
SELECT
    o.city, o.week_num, COUNT(*) AS night_orders,
    ROUND(1.0 * COUNT(*) / sn.store_nights, 2) AS orders_per_sn,
    ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sn.store_cost / COUNT(*), 2) AS cm_per_order,
    ROUND(SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - sn.store_cost, 2) AS total_cm
FROM clean_delivered_orders o
JOIN sn ON o.city = sn.city AND o.week_num = sn.week_num
WHERE o.is_since_launch AND o.is_night
GROUP BY o.city, o.week_num, sn.store_cost, sn.store_nights
ORDER BY o.city, o.week_num
""").df()
print("\nCity x Week Night CM/Order:")
print(ue_city_week.pivot(index='week_num', columns='city', values='cm_per_order').to_string())

# Promo code analysis (NIGHT15 vs SAVE15 vs None)
promo_night = con.execute("""
SELECT
    COALESCE(promo_code, 'NONE') AS promo_code,
    COUNT(*) AS night_orders,
    ROUND(AVG(gmv), 2) AS avg_gmv,
    ROUND(AVG(discount), 2) AS avg_discount,
    ROUND(AVG(delivery_fee), 2) AS avg_dfee,
    ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS avg_var_cm
FROM clean_delivered_orders
WHERE is_since_launch AND is_night
GROUP BY 1 ORDER BY 2 DESC
""").df()
print("\nPromo Codes (Night, Since Launch):")
print(promo_night.to_string(index=False))

# Check if variable CM differs when NIGHT15 is used vs not, and refund rates
promo_day = con.execute("""
SELECT
    COALESCE(promo_code, 'NONE') AS promo_code,
    COUNT(*) AS day_orders,
    ROUND(AVG(gmv), 2) AS avg_gmv,
    ROUND(AVG(discount), 2) AS avg_discount,
    ROUND(AVG(delivery_fee), 2) AS avg_dfee,
    ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS avg_var_cm
FROM clean_delivered_orders
WHERE is_since_launch AND NOT is_night
GROUP BY 1 ORDER BY 2 DESC
""").df()
print("\nPromo Codes (Day, Since Launch):")
print(promo_day.to_string(index=False))

# ============================================================================
# 3. EXPERIMENT READOUT (M4)
# ============================================================================
print("\n=== M4: EXPERIMENT READOUT ===")
# Build user-level experiment table across all 42,000 assigned users
user_df = con.execute("""
WITH pre AS (
    SELECT
        customer_id,
        COUNT(*) AS pre_orders,
        SUM(gmv) AS pre_gmv,
        SUM(net_gmv) AS pre_net_gmv,
        SUM(refund_gmv) AS pre_refund_gmv,
        SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS pre_var_cm,
        AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS pre_on_time
    FROM clean_delivered_orders
    WHERE NOT is_since_launch
    GROUP BY customer_id
),
post_night AS (
    SELECT
        customer_id,
        COUNT(*) AS night_orders,
        SUM(gmv) AS night_gmv,
        SUM(net_gmv) AS night_net_gmv,
        SUM(refund_gmv) AS night_refund_gmv,
        SUM(delivery_fee) AS night_dfee,
        SUM(discount) AS night_discount,
        SUM(net_revenue_pre_refund) AS night_net_rev,
        SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS night_var_cm,
        SUM(net_revenue_post_refund - rider_cost - packaging_cost) AS night_var_cm_ref22,
        SUM(CASE WHEN promo_code = 'NIGHT15' THEN 1 ELSE 0 END) AS night15_orders,
        AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS night_on_time
    FROM clean_delivered_orders
    WHERE is_since_launch AND is_night
    GROUP BY customer_id
),
post_day AS (
    SELECT
        customer_id,
        COUNT(*) AS day_orders,
        SUM(gmv) AS day_gmv,
        SUM(net_gmv) AS day_net_gmv,
        SUM(refund_gmv) AS day_refund_gmv,
        SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS day_var_cm
    FROM clean_delivered_orders
    WHERE is_since_launch AND NOT is_night
    GROUP BY customer_id
)
SELECT
    e.customer_id,
    e.experiment_group,
    e.assigned_at,
    c.city,
    DATEDIFF('day', c.signup_date, DATE '2026-09-28') AS tenure_days,
    COALESCE(pre.pre_orders, 0) AS pre_orders,
    COALESCE(pre.pre_gmv, 0.0) AS pre_gmv,
    COALESCE(pre.pre_net_gmv, 0.0) AS pre_net_gmv,
    COALESCE(pre.pre_var_cm, 0.0) AS pre_var_cm,
    COALESCE(pn.night_orders, 0) AS night_orders,
    CASE WHEN COALESCE(pn.night_orders, 0) > 0 THEN 1 ELSE 0 END AS night_converted,
    CASE WHEN COALESCE(pn.night_orders, 0) >= 2 THEN 1 ELSE 0 END AS night_repeat,
    COALESCE(pn.night_gmv, 0.0) AS night_gmv,
    COALESCE(pn.night_net_gmv, 0.0) AS night_net_gmv,
    COALESCE(pn.night_refund_gmv, 0.0) AS night_refund_gmv,
    COALESCE(pn.night_dfee, 0.0) AS night_dfee,
    COALESCE(pn.night_discount, 0.0) AS night_discount,
    COALESCE(pn.night_net_rev, 0.0) AS night_net_rev,
    COALESCE(pn.night_var_cm, 0.0) AS night_var_cm,
    COALESCE(pn.night_var_cm_ref22, 0.0) AS night_var_cm_ref22,
    COALESCE(pn.night15_orders, 0) AS night15_orders,
    COALESCE(pd.day_orders, 0) AS day_orders,
    COALESCE(pd.day_gmv, 0.0) AS day_gmv,
    COALESCE(pd.day_net_gmv, 0.0) AS day_net_gmv,
    COALESCE(pd.day_var_cm, 0.0) AS day_var_cm,
    COALESCE(pn.night_orders, 0) + COALESCE(pd.day_orders, 0) AS total_post_orders,
    COALESCE(pn.night_var_cm, 0.0) + COALESCE(pd.day_var_cm, 0.0) AS total_post_var_cm
FROM dim_experiment e
JOIN dim_customers c ON e.customer_id = c.customer_id
LEFT JOIN pre ON e.customer_id = pre.customer_id
LEFT JOIN post_night pn ON e.customer_id = pn.customer_id
LEFT JOIN post_day pd ON e.customer_id = pd.customer_id
""").df()

t_df = user_df[user_df['experiment_group'] == 'free_delivery']
c_df = user_df[user_df['experiment_group'] == 'control']

# 3a. Sample Ratio Mismatch (SRM)
n_t, n_c = len(t_df), len(c_df)
n_tot = n_t + n_c
chi2_srm, p_srm = stats.chisquare([n_t, n_c], f_exp=[n_tot/2, n_tot/2])
print(f"SRM Check: free_delivery={n_t} ({100*n_t/n_tot:.2f}%), control={n_c} ({100*n_c/n_tot:.2f}%), chi2={chi2_srm:.4f}, p={p_srm:.4f}")

# 3b. City Balance Check
city_ct = pd.crosstab(user_df['city'], user_df['experiment_group'])
chi2_city, p_city, _, _ = stats.chi2_contingency(city_ct)
print(f"City Balance Chi2={chi2_city:.4f}, p={p_city:.4f}")
print(city_ct)

# 3c. Helper for Welch t-test + 95% CI
def compare_metric(name, a, b, is_pct=False):
    ma, mb = float(np.mean(a)), float(np.mean(b))
    va, vb = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    na, nb = len(a), len(b)
    diff = ma - mb
    se = math.sqrt(va/na + vb/nb)
    t_stat, p_val = stats.ttest_ind(a, b, equal_var=False)
    ci_lo, ci_hi = diff - 1.96*se, diff + 1.96*se
    lift_pct = (ma / mb - 1.0) * 100 if mb != 0 else float('nan')
    return {
        'metric': name,
        'treat_mean': round(ma * (100 if is_pct else 1), 4),
        'ctrl_mean': round(mb * (100 if is_pct else 1), 4),
        'abs_diff': round(diff * (100 if is_pct else 1), 4),
        'ci_lo': round(ci_lo * (100 if is_pct else 1), 4),
        'ci_hi': round(ci_hi * (100 if is_pct else 1), 4),
        'rel_lift_pct': round(lift_pct, 2),
        't_stat': round(float(t_stat), 3),
        'p_value': float(p_val),
        'sig_5pct': bool(p_val < 0.05)
    }

pre_balance = [
    compare_metric('Tenure (days at launch)', t_df['tenure_days'], c_df['tenure_days']),
    compare_metric('Pre-launch orders/user', t_df['pre_orders'], c_df['pre_orders']),
    compare_metric('Pre-launch GMV/user (INR)', t_df['pre_gmv'], c_df['pre_gmv']),
    compare_metric('Pre-launch var CM/user (INR)', t_df['pre_var_cm'], c_df['pre_var_cm']),
]
print("\nPre-launch Covariate Balance:")
print(pd.DataFrame(pre_balance).to_string(index=False))

# Check compliance: free_delivery paying 0 vs control paying 25 on night orders
comp = con.execute("""
SELECT experiment_group, delivery_fee, COUNT(*) AS n
FROM clean_delivered_orders
WHERE is_since_launch AND is_night
GROUP BY 1, 2 ORDER BY 1, 2
""").df()
print("\nExperiment Compliance (Night orders delivery_fee):")
print(comp.to_string(index=False))

# Check primary & secondary ITT metrics
exp_metrics = [
    compare_metric('Night conversion rate (%)', t_df['night_converted'], c_df['night_converted'], is_pct=True),
    compare_metric('Night orders / assigned user', t_df['night_orders'], c_df['night_orders']),
    compare_metric('Night orders / night buyer', t_df[t_df['night_orders']>0]['night_orders'], c_df[c_df['night_orders']>0]['night_orders']),
    compare_metric('Night repeat rate (% of night buyers)', t_df[t_df['night_orders']>0]['night_repeat'], c_df[c_df['night_orders']>0]['night_repeat'], is_pct=True),
    compare_metric('Night GMV / assigned user (INR)', t_df['night_gmv'], c_df['night_gmv']),
    compare_metric('Night net GMV / assigned user (INR)', t_df['night_net_gmv'], c_df['night_net_gmv']),
    compare_metric('Night var CM / assigned user (INR)', t_df['night_var_cm'], c_df['night_var_cm']),
    compare_metric('Night var CM ref22 / user (INR)', t_df['night_var_cm_ref22'], c_df['night_var_cm_ref22']),
    compare_metric('Day orders / assigned user', t_df['day_orders'], c_df['day_orders']),
    compare_metric('Day GMV / assigned user (INR)', t_df['day_gmv'], c_df['day_gmv']),
    compare_metric('Day var CM / assigned user (INR)', t_df['day_var_cm'], c_df['day_var_cm']),
    compare_metric('Total post orders / user', t_df['total_post_orders'], c_df['total_post_orders']),
    compare_metric('Total post var CM / user (INR)', t_df['total_post_var_cm'], c_df['total_post_var_cm']),
]

# Order-level metrics (AOV, Refund, On-time, Var CM/order) — NOTE cluster-robust SE by customer_id!
ord_night = con.execute("""
SELECT customer_id, experiment_group, gmv, discount, delivery_fee, refund_gmv,
       CASE WHEN is_refunded THEN 1.0 ELSE 0.0 END AS is_ref,
       CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END AS is_ot,
       net_revenue_pre_refund - rider_cost - packaging_cost AS var_cm,
       net_revenue_post_refund - rider_cost - packaging_cost AS var_cm_ref22
FROM clean_delivered_orders
WHERE is_since_launch AND is_night
""").df()
ord_night['is_treat'] = (ord_night['experiment_group'] == 'free_delivery').astype(int)

def cluster_diff(name, col, is_pct=False):
    X = sm.add_constant(ord_night['is_treat'])
    y = ord_night[col]
    mod = sm.OLS(y, X).fit(cov_type='cluster', cov_kwds={'groups': ord_night['customer_id']})
    mc = float(mod.params['const'])
    diff = float(mod.params['is_treat'])
    se = float(mod.bse['is_treat'])
    pval = float(mod.pvalues['is_treat'])
    mt = mc + diff
    return {
        'metric': name,
        'treat_mean': round(mt * (100 if is_pct else 1), 4),
        'ctrl_mean': round(mc * (100 if is_pct else 1), 4),
        'abs_diff': round(diff * (100 if is_pct else 1), 4),
        'ci_lo': round((diff - 1.96*se) * (100 if is_pct else 1), 4),
        'ci_hi': round((diff + 1.96*se) * (100 if is_pct else 1), 4),
        'rel_lift_pct': round((mt/mc - 1)*100, 2),
        't_stat': round(float(mod.tvalues['is_treat']), 3),
        'p_value': pval,
        'sig_5pct': bool(pval < 0.05)
    }

order_exp_metrics = [
    cluster_diff('Night AOV - GMV/order (INR, clustered)', 'gmv'),
    cluster_diff('Night discount/order (INR, clustered)', 'discount'),
    cluster_diff('Night var CM/order (INR, clustered)', 'var_cm'),
    cluster_diff('Night var CM ref22/order (INR, clustered)', 'var_cm_ref22'),
    cluster_diff('Night refund order rate (%, clustered)', 'is_ref', is_pct=True),
    cluster_diff('Night on-time % (clustered)', 'is_ot', is_pct=True),
]

print("\nExperiment Results (User-level ITT):")
print(pd.DataFrame(exp_metrics).to_string(index=False))
print("\nExperiment Results (Order-level, customer-clustered SEs):")
print(pd.DataFrame(order_exp_metrics).to_string(index=False))

# Check CUPED on night_orders using pre_orders
cov = np.cov(user_df['night_orders'], user_df['pre_orders'])[0, 1]
var_x = np.var(user_df['pre_orders'], ddof=1)
theta = cov / var_x
user_df['night_orders_cuped'] = user_df['night_orders'] - theta * (user_df['pre_orders'] - user_df['pre_orders'].mean())
cuped_res = compare_metric('Night orders/user (CUPED)', user_df[user_df['experiment_group']=='free_delivery']['night_orders_cuped'], user_df[user_df['experiment_group']=='control']['night_orders_cuped'])
var_red = 1.0 - np.var(user_df['night_orders_cuped'])/np.var(user_df['night_orders'])
print(f"\nCUPED Check (theta={theta:.4f}, variance reduction={100*var_red:.2f}%):")
print(cuped_res)

# Total incremental P&L impact of free_delivery experiment (ignoring store cost — fixed!)
tot_t_varcm = float(t_df['night_var_cm'].sum())
tot_c_varcm_scaled = float(c_df['night_var_cm'].sum()) * (n_t / n_c)
dfee_forgone = float(t_df['night_orders'].sum()) * 25.0
print(f"\nIncremental Night Variable CM (free_delivery vs scaled control): INR {tot_t_varcm - tot_c_varcm_scaled:,.2f}")
print(f"  - Free delivery total night var CM: INR {tot_t_varcm:,.2f}")
print(f"  - Control night var CM (scaled to {n_t}): INR {tot_c_varcm_scaled:,.2f}")
print(f"  - Fees waived on free_delivery orders: INR {dfee_forgone:,.2f}")
print(f"  - Total net GMV incremental (free vs scaled control): INR {(t_df['night_net_gmv'].sum() - c_df['night_net_gmv'].sum()*n_t/n_c):,.2f}")

# Check week-by-week novelty effect!
wk_exp = con.execute("""
WITH assigned AS (
    SELECT experiment_group, COUNT(DISTINCT customer_id) AS n_users
    FROM dim_experiment GROUP BY 1
),
wk AS (
    SELECT
        o.week_num,
        MIN(o.week_start)::VARCHAR AS week_start,
        o.experiment_group,
        COUNT(*) AS night_orders,
        COUNT(DISTINCT o.customer_id) AS night_buyers,
        AVG(o.gmv) AS aov,
        SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) AS total_var_cm,
        AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) AS var_cm_per_order
    FROM clean_delivered_orders o
    WHERE o.is_since_launch AND o.is_night
    GROUP BY o.week_num, o.experiment_group
)
SELECT
    w.week_num, w.week_start, w.experiment_group, w.night_orders, w.night_buyers,
    ROUND(1.0 * w.night_orders / a.n_users, 5) AS orders_per_user,
    ROUND(100.0 * w.night_buyers / a.n_users, 3) AS conv_pct,
    ROUND(w.aov, 2) AS aov,
    ROUND(w.var_cm_per_order, 2) AS var_cm_per_order,
    ROUND(w.total_var_cm, 2) AS total_var_cm,
    a.n_users
FROM wk w
JOIN assigned a ON w.experiment_group = a.experiment_group
ORDER BY w.week_num, w.experiment_group
""").df()
# Add weekly CI & p-value per user
wk_rows = []
for wn in sorted(wk_exp['week_num'].unique()):
    sub_u = con.execute(f"""
    SELECT e.experiment_group, COUNT(o.order_id) AS ord_cnt,
           COALESCE(SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost), 0.0) AS var_cm
    FROM dim_experiment e
    LEFT JOIN clean_delivered_orders o
      ON e.customer_id = o.customer_id AND o.is_since_launch AND o.is_night AND o.week_num = {wn}
    GROUP BY e.customer_id, e.experiment_group
    """).df()
    ta = sub_u[sub_u['experiment_group']=='free_delivery']['ord_cnt']
    ca = sub_u[sub_u['experiment_group']=='control']['ord_cnt']
    tc = sub_u[sub_u['experiment_group']=='free_delivery']['var_cm']
    cc = sub_u[sub_u['experiment_group']=='control']['var_cm']
    r = compare_metric(f'W{wn}', ta, ca)
    rc = compare_metric(f'W{wn}_cm', tc, cc)
    wk_rows.append({
        'week_num': int(wn),
        't_orders': int(ta.sum()), 'c_orders': int(ca.sum()),
        't_opu': round(float(ta.mean()), 5), 'c_opu': round(float(ca.mean()), 5),
        'lift_pct': r['rel_lift_pct'], 'ci_lo': r['ci_lo'], 'ci_hi': r['ci_hi'],
        'p_value': round(r['p_value'], 6),
        't_cm_per_user': round(float(tc.mean()), 2), 'c_cm_per_user': round(float(cc.mean()), 2),
        'cm_diff_per_user': round(rc['abs_diff'], 2), 'cm_p_value': round(rc['p_value'], 4),
        'cm_lift_pct': rc['rel_lift_pct'],
    })
wk_nov_df = pd.DataFrame(wk_rows)
print("\nWeek-by-Week Novelty Effect Check (Weeks 9-16):")
print(wk_nov_df.to_string(index=False))

# Check heterogeneous treatment effect by City
city_hte = []
for city in ['Bengaluru', 'Mumbai', 'Gurugram', 'Hyderabad']:
    tc = user_df[(user_df['city']==city) & (user_df['experiment_group']=='free_delivery')]
    cc = user_df[(user_df['city']==city) & (user_df['experiment_group']=='control')]
    ro = compare_metric(city, tc['night_orders'], cc['night_orders'])
    rm = compare_metric(city+'_cm', tc['night_var_cm'], cc['night_var_cm'])
    city_hte.append({
        'city': city, 't_users': len(tc), 'c_users': len(cc),
        't_opu': round(float(tc['night_orders'].mean()), 4), 'c_opu': round(float(cc['night_orders'].mean()), 4),
        'order_lift_pct': ro['rel_lift_pct'], 'order_p': round(ro['p_value'], 5),
        't_cm_u': round(float(tc['night_var_cm'].mean()), 2), 'c_cm_u': round(float(cc['night_var_cm'].mean()), 2),
        'cm_diff_u': rm['abs_diff'], 'cm_p': round(rm['p_value'], 4),
    })
print("\nExperiment Heterogeneity by City:")
print(pd.DataFrame(city_hte).to_string(index=False))

# Check night delivery fee elasticity / night buyers frequency distribution
freq_dist = con.execute("""
WITH u AS (
    SELECT experiment_group, customer_id, COUNT(*) AS n
    FROM clean_delivered_orders
    WHERE is_since_launch AND is_night
    GROUP BY 1, 2
)
SELECT experiment_group,
       CASE WHEN n = 1 THEN '1' WHEN n BETWEEN 2 AND 3 THEN '2-3' WHEN n BETWEEN 4 AND 6 THEN '4-6' ELSE '7+' END AS bucket,
       COUNT(*) AS buyers
FROM u GROUP BY 1, 2 ORDER BY 1, 2
""").df()
print("\nNight buyer frequency distribution:")
print(freq_dist.pivot(index='bucket', columns='experiment_group', values='buyers').to_string())

# Also check total orders/user week-by-week & free_delivery vs control on night_on_time and refund
# ============================================================================
# 4. BONUS 1: HABIT / DAY-TIME HALO EFFECT (Night users vs Day orders)
# ============================================================================
print("\n=== BONUS 1: DO NIGHT USERS ORDER MORE DURING THE DAY TOO? ===")
# Compare (a) naive post-launch day orders, (b) pre-launch day orders (selection!), (c) DiD (post - pre)
user_df['is_night_user'] = (user_df['night_orders'] > 0).astype(int)
user_df['day_delta'] = user_df['day_orders'] - user_df['pre_orders']
user_df['day_gmv_delta'] = user_df['day_gmv'] - user_df['pre_gmv']
t_df = user_df[user_df['experiment_group'] == 'free_delivery']
c_df = user_df[user_df['experiment_group'] == 'control']

# Note: pre_orders are ALL day orders (since night launched week 9)! Verify!
nu = user_df[user_df['is_night_user'] == 1]
dn = user_df[user_df['is_night_user'] == 0]
halo_stats = [
    compare_metric('Day orders POST (naive)', nu['day_orders'], dn['day_orders']),
    compare_metric('Day orders PRE (baseline)', nu['pre_orders'], dn['pre_orders']),
    compare_metric('DiD: Day orders (POST - PRE)', nu['day_delta'], dn['day_delta']),
    compare_metric('Day GMV POST (INR, naive)', nu['day_gmv'], dn['day_gmv']),
    compare_metric('Day GMV PRE (INR, baseline)', nu['pre_gmv'], dn['pre_gmv']),
    compare_metric('DiD: Day GMV (POST - PRE)', nu['day_gmv_delta'], dn['day_gmv_delta']),
]
print("Night users (n=%d) vs Day-only users (n=%d):" % (len(nu), len(dn)))
print(pd.DataFrame(halo_stats).to_string(index=False))

# Check among active pre-launch users (stratified by pre-launch order decile/bucket)
user_df['pre_bucket'] = pd.cut(user_df['pre_orders'], bins=[-1, 0, 2, 4, 6, 100], labels=['0', '1-2', '3-4', '5-6', '7+'])
halo_bucket = user_df.groupby(['pre_bucket', 'is_night_user'], observed=True).agg(
    users=('customer_id', 'count'),
    pre_mean=('pre_orders', 'mean'),
    post_day_mean=('day_orders', 'mean'),
    delta_mean=('day_delta', 'mean')
).round(3)
print("\nStratified by pre-launch day orders (selection check!):")
print(halo_bucket.to_string())

# Check causal ITT effect of free night delivery on day orders (is there any spillover?)
print("\nCausal spillover check (free_delivery vs control on DAY orders):")
print(compare_metric('Day orders POST (free vs ctrl)', t_df['day_orders'], c_df['day_orders']))
print(compare_metric('DiD Day orders (free vs ctrl)', t_df['day_delta'], c_df['day_delta']))

# Check whether Night adoption happens uniformly across pre-launch activity
print("\nNight adoption rate by pre-launch order bucket:")
print(user_df.groupby('pre_bucket', observed=True).agg(
    users=('customer_id', 'count'),
    night_adoption_pct=('is_night_user', lambda s: round(100*s.mean(), 2)),
    avg_night_orders=('night_orders', lambda s: round(s.mean(), 3))
).to_string())

# ============================================================================
# 5. BONUS 2: 4-WEEK NIGHT DEMAND FORECAST (Weeks 17-20)
# ============================================================================
print("\n=== BONUS 2: 4-WEEK NIGHT DEMAND FORECAST ===")
daily_night = con.execute("""
SELECT order_date_ist, city, COUNT(*) AS orders, SUM(gmv) AS gmv
FROM clean_delivered_orders
WHERE is_since_launch AND is_night
GROUP BY 1, 2
ORDER BY 1, 2
""").df()
daily_night['order_date_ist'] = pd.to_datetime(daily_night['order_date_ist'])

# Aggregate total daily + city-level daily
fc_summary = []
fc_daily_all = []
for scope in ['ALL', 'Bengaluru', 'Mumbai', 'Gurugram', 'Hyderabad']:
    if scope == 'ALL':
        s = daily_night.groupby('order_date_ist')['orders'].sum().sort_index()
    else:
        s = daily_night[daily_night['city']==scope].set_index('order_date_ist')['orders'].sort_index()
    s = s.asfreq('D', fill_value=0)
    # Backtest: train first 42 days (W9-W14), holdout last 14 days (W15-W16)
    train, test = s.iloc[:42], s.iloc[42:]
    mod_bt = ExponentialSmoothing(train, trend='add', seasonal='add', seasonal_periods=7, damped_trend=True).fit()
    pred_bt = mod_bt.forecast(14)
    mape = float(np.mean(np.abs((test.values - pred_bt.values) / np.maximum(test.values, 1))) * 100)
    rmse = float(np.sqrt(np.mean((test.values - pred_bt.values)**2)))
    # Fit full 56 days and forecast next 28 days (W17-W20: Nov 23 - Dec 20)
    mod_full = ExponentialSmoothing(s, trend='add', seasonal='add', seasonal_periods=7, damped_trend=True).fit()
    fc = mod_full.forecast(28)
    resid_std = float(np.std(mod_full.resid, ddof=1))
    # Also compute linear trend baseline for comparison
    t_idx = np.arange(len(s)).reshape(-1, 1)
    lr = LinearRegression().fit(t_idx, s.values)
    weekly_growth_slope = float(lr.coef_[0] * 7)
    # Future 4 weeks weekly totals + 80% / 95% PI
    for w_i in range(4):
        sl = fc.iloc[w_i*7:(w_i+1)*7]
        w_tot = float(sl.sum())
        w_se = resid_std * math.sqrt(7) * (1 + 0.08 * w_i)
        fc_summary.append({
            'scope': scope,
            'week_num': 17 + w_i,
            'week_start': sl.index[0].strftime('%Y-%m-%d'),
            'forecast_orders': round(w_tot),
            'pi80_lo': round(max(0, w_tot - 1.28*w_se)),
            'pi80_hi': round(w_tot + 1.28*w_se),
            'pi95_lo': round(max(0, w_tot - 1.96*w_se)),
            'pi95_hi': round(w_tot + 1.96*w_se),
            'orders_per_sn': round(w_tot / (112 if scope=='ALL' else 28), 2),
            'bt_mape_pct': round(mape, 2),
            'bt_rmse': round(rmse, 2),
            'daily_trend_per_week': round(weekly_growth_slope, 2)
        })
    if scope == 'ALL':
        for dt, val in fc.items():
            fc_daily_all.append({
                'date': dt.strftime('%Y-%m-%d'),
                'forecast': round(float(val), 1),
                'lo95': round(max(0, float(val) - 1.96*resid_std), 1),
                'hi95': round(float(val) + 1.96*resid_std, 1),
            })

fc_df = pd.DataFrame(fc_summary)
print("Holdout Backtest (W15-W16) & 4-Week Forecast (W17-W20):")
print(fc_df[fc_df['scope']=='ALL'].to_string(index=False))
print("\nCity Forecasts (W17-W20):")
print(fc_df[fc_df['scope']!='ALL'].to_string(index=False))

# Check historical weekly totals (W9-W16) to verify trend visually
print("\nHistorical Weekly Night Orders (W9-W16):")
print(daily_night.assign(week_num=lambda d: ((d['order_date_ist'] - pd.Timestamp('2026-08-03')).dt.days // 7) + 1)
      .pivot_table(index='week_num', columns='city', values='orders', aggfunc='sum')
      .assign(TOTAL=lambda d: d.sum(axis=1)).to_string())

# Also check day-of-week pattern for night orders!
dow_pat = con.execute("""
SELECT iso_dow,
       CASE iso_dow WHEN 1 THEN 'Mon' WHEN 2 THEN 'Tue' WHEN 3 THEN 'Wed' WHEN 4 THEN 'Thu'
                    WHEN 5 THEN 'Fri' WHEN 6 THEN 'Sat' ELSE 'Sun' END AS day_name,
       COUNT(*) AS night_orders,
       ROUND(COUNT(*) / 8.0, 1) AS avg_per_night
FROM clean_delivered_orders
WHERE is_since_launch AND is_night
GROUP BY 1, 2 ORDER BY 1
""").df()
print("\nNight Orders by Day of Week (ISO):")
print(dow_pat.to_string(index=False))

# Save structured JSON summary for dashboard & report generation
summary = {
    'm1': m1,
    'ue_hour_band': ue_hour_band.to_dict(orient='records'),
    'ue_city_night': ue_city_night.to_dict(orient='records'),
    'ue_city_exp': ue_city_exp.to_dict(orient='records'),
    'ue_store': ue_store.to_dict(orient='records'),
    'ue_weekly': ue_weekly.to_dict(orient='records'),
    'ue_city_week': ue_city_week.to_dict(orient='records'),
    'promo_night': promo_night.to_dict(orient='records'),
    'promo_day': promo_day.to_dict(orient='records'),
    'exp': {
        'n_treat': n_t, 'n_ctrl': n_c, 'srm_chi2': round(float(chi2_srm), 4), 'srm_p': round(float(p_srm), 4),
        'city_chi2': round(float(chi2_city), 4), 'city_p': round(float(p_city), 4),
        'pre_balance': pre_balance,
        'user_metrics': exp_metrics,
        'order_metrics': order_exp_metrics,
        'cuped': cuped_res,
        'cuped_var_red_pct': round(100*float(var_red), 2),
        'tot_treat_varcm': round(tot_t_varcm, 2),
        'tot_ctrl_varcm_scaled': round(tot_c_varcm_scaled, 2),
        'dfee_forgone': round(dfee_forgone, 2),
        'weekly_novelty': wk_rows,
        'city_hte': city_hte,
        'freq_dist': freq_dist.to_dict(orient='records'),
    },
    'bonus_halo': {
        'n_night_users': int(len(nu)),
        'n_day_only_users': int(len(dn)),
        'metrics': halo_stats,
        'spillover_day_orders': compare_metric('Day orders POST (free vs ctrl)', t_df['day_orders'], c_df['day_orders']),
        'spillover_did': compare_metric('DiD Day orders (free vs ctrl)', t_df['day_delta'], c_df['day_delta']),
    },
    'bonus_forecast': {
        'weekly': fc_summary,
        'daily_all': fc_daily_all,
        'dow_pattern': dow_pat.to_dict(orient='records'),
    }
}
with open('/home/antigravity/zippto_night_owl/analysis_summary.json', 'w') as f:
    json.dump(summary, f, indent=2, default=str)
print("\nSaved analysis_summary.json successfully!")
