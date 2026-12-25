import os
import json
import duckdb
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(
    page_title="Zippto Night Owl — Analytics & Experiment Dashboard",
    page_icon="🦉",
    layout="wide",
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "zippto.duckdb")
SUMMARY_PATH = os.path.join(ROOT, "analysis_summary.json")


@st.cache_resource
def get_conn():
    return duckdb.connect(DB_PATH, read_only=True)


@st.cache_data
def load_summary():
    with open(SUMMARY_PATH) as f:
        return json.load(f)


con = get_conn()
summary = load_summary()

# --- Sidebar Filters ---
st.sidebar.title("🦉 Zippto Night Owl")
st.sidebar.caption("Post-launch period: Sep 28 – Nov 22, 2026 (Weeks 9–16, IST)")

all_cities = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
all_bands = [
    "Night (00-04)",
    "Morning (06-12)",
    "Afternoon (12-18)",
    "Evening Peak (18-22)",
    "Late Night (22-24)",
]
all_weeks = list(range(9, 17))
all_groups = ["control", "free_delivery"]

sel_cities = st.sidebar.multiselect("City", all_cities, default=all_cities)
sel_bands = st.sidebar.multiselect("Hour Band", all_bands, default=all_bands)
sel_weeks = st.sidebar.multiselect("Week", all_weeks, default=all_weeks, format_func=lambda w: f"W{w}")
sel_groups = st.sidebar.multiselect("Experiment Group", all_groups, default=all_groups)

if not sel_cities or not sel_bands or not sel_weeks or not sel_groups:
    st.warning("Please select at least one value in every filter.")
    st.stop()


def sql_in(vals, quote=True):
    if quote:
        return "(" + ", ".join(f"'{v}'" for v in vals) + ")"
    return "(" + ", ".join(str(v) for v in vals) + ")"


where_clause = f"""
    is_since_launch
    AND city IN {sql_in(sel_cities)}
    AND hour_band IN {sql_in(sel_bands)}
    AND week_num IN {sql_in(sel_weeks, quote=False)}
    AND experiment_group IN {sql_in(sel_groups)}
"""

# --- Header ---
st.title("Zippto Night Owl: Profitability & Experiment Dashboard")
st.markdown(
    "Settling the CFO vs. Growth debate with cleaned IST data (`316,981` delivered orders over 16 weeks; "
    "`173,726` since launch, `29,343` night orders)."
)

# --- KPI Strip (exact filtered SQL) ---
kpi_sql = f"""
SELECT
    COUNT(*) AS orders,
    SUM(gmv) AS gross_gmv,
    SUM(refund_gmv) AS refund_gmv,
    SUM(net_gmv) AS net_gmv,
    AVG(gmv) AS aov,
    100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct,
    100.0 * SUM(refund_gmv) / NULLIF(SUM(gmv), 0) AS refund_pct,
    SUM(CASE WHEN is_night THEN net_revenue_pre_refund - rider_cost - packaging_cost ELSE 0.0 END) AS night_var_cm,
    SUM(CASE WHEN NOT is_night THEN net_revenue_pre_refund - rider_cost - packaging_cost ELSE 0.0 END) AS day_var_cm,
    SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS total_var_cm,
    SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders
FROM clean_delivered_orders
WHERE {where_clause}
"""
kpi = con.execute(kpi_sql).df().iloc[0]

rep_sql = f"""
WITH u AS (
    SELECT customer_id, COUNT(*) AS n
    FROM clean_delivered_orders
    WHERE {where_clause}
    GROUP BY 1
)
SELECT 100.0 * AVG(CASE WHEN n >= 2 THEN 1.0 ELSE 0.0 END) AS repeat_pct,
       COUNT(*) AS buyers
FROM u
"""
rep = con.execute(rep_sql).df().iloc[0]

# Allocate fixed store cost ONLY when Night (00-04) is selected and scaled by experiment group share
store_cost_sql = f"""
SELECT COALESCE(SUM(night_store_cost_inr), 0.0) AS store_cost
FROM night_store_nights
WHERE city IN {sql_in(sel_cities)}
  AND week_num IN {sql_in(sel_weeks, quote=False)}
"""
raw_store_cost = float(con.execute(store_cost_sql).fetchone()[0]) if "Night (00-04)" in sel_bands else 0.0
# If filtering to one experiment group, prorate fixed store cost by group share of assigned users
grp_share = len(sel_groups) / 2.0
alloc_store_cost = raw_store_cost * grp_share
total_cm = float(kpi["total_var_cm"]) - alloc_store_cost
cm_per_order = total_cm / kpi["orders"] if kpi["orders"] else 0.0

c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Delivered Orders", f"{int(kpi['orders']):,}", f"{int(kpi['night_orders']):,} night")
c2.metric("Net GMV", f"₹{kpi['net_gmv']/1e7:.2f} Cr", f"Gross ₹{kpi['gross_gmv']/1e7:.2f} Cr")
c3.metric("AOV (GMV)", f"₹{kpi['aov']:,.0f}", f"Refund {kpi['refund_pct']:.2f}%")
c4.metric("CM / Order", f"₹{cm_per_order:,.2f}", f"Total ₹{total_cm/1e5:,.1f}L")
c5.metric("Repeat Rate", f"{rep['repeat_pct']:.1f}%", f"{int(rep['buyers']):,} buyers")
c6.metric("On-Time %", f"{kpi['on_time_pct']:.1f}%")

if len(sel_groups) == 1 and "Night (00-04)" in sel_bands:
    st.caption("Note: When filtering to a single experiment group, fixed night store cost (₹2,300/store-night) is prorated 50% across the 2 arms.")

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "Unit Economics & Drill-Down",
    "Experiment & Novelty Effect",
    "Habit & 4-Week Forecast",
    "Data Quality (UTC→IST)",
    "12 Business Questions",
    "Ask the Data (Chat)",
])

with tab1:
    st.subheader("Contribution Margin Waterfall & City Breakdown")
    col_l, col_r = st.columns(2)

    with col_l:
        hb_df = con.execute(f"""
        SELECT
            hour_band, MIN(order_hour_ist) AS min_hr,
            COUNT(*) AS orders,
            ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS var_cm_per_ord,
            ROUND(SUM(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS total_var_cm
        FROM clean_delivered_orders
        WHERE {where_clause}
        GROUP BY 1 ORDER BY min_hr
        """).df()
        if "Night (00-04)" in sel_bands and len(hb_df[hb_df["hour_band"] == "Night (00-04)"]) > 0:
            hb_df["cm_per_order"] = np.where(
                hb_df["hour_band"] == "Night (00-04)",
                (hb_df["total_var_cm"] - alloc_store_cost) / hb_df["orders"],
                hb_df["var_cm_per_ord"],
            )
        else:
            hb_df["cm_per_order"] = hb_df["var_cm_per_ord"]
        fig_hb = px.bar(
            hb_df, x="hour_band", y="cm_per_order",
            color="cm_per_order", color_continuous_scale=["#dc2626", "#f59e0b", "#16a34a"],
            text=hb_df["cm_per_order"].map(lambda v: f"₹{v:.1f}"),
            title="Contribution Margin per Order by Hour Band (₹)",
            labels={"hour_band": "Hour Band (IST)", "cm_per_order": "CM / Order (₹)"},
        )
        fig_hb.update_layout(coloraxis_showscale=False, height=380)
        st.plotly_chart(fig_hb, use_container_width=True)

    with col_r:
        city_df = con.execute(f"""
        SELECT
            o.city,
            COUNT(*) AS orders,
            SUM(o.net_gmv) AS net_gmv,
            AVG(o.gmv) AS aov,
            100.0 * AVG(CASE WHEN o.is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct,
            SUM(CASE WHEN o.is_night THEN o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost ELSE 0.0 END) AS night_var_cm,
            SUM(CASE WHEN o.is_night THEN 1 ELSE 0 END) AS night_orders,
            SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) AS var_cm
        FROM clean_delivered_orders o
        WHERE {where_clause}
        GROUP BY 1
        """).df()
        sc_city = con.execute(f"""
        SELECT city, SUM(night_store_cost_inr) * {grp_share} AS store_cost
        FROM night_store_nights
        WHERE city IN {sql_in(sel_cities)} AND week_num IN {sql_in(sel_weeks, quote=False)}
        GROUP BY 1
        """).df()
        city_df = city_df.merge(sc_city, on="city", how="left").fillna({"store_cost": 0.0})
        if "Night (00-04)" not in sel_bands:
            city_df["store_cost"] = 0.0
        city_df["cm_per_order"] = (city_df["var_cm"] - city_df["store_cost"]) / city_df["orders"]
        city_df["night_cm_per_order"] = np.where(
            city_df["night_orders"] > 0,
            (city_df["night_var_cm"] - city_df["store_cost"]) / city_df["night_orders"],
            np.nan,
        )
        fig_c = px.bar(
            city_df.sort_values("cm_per_order", ascending=False),
            x="city", y="cm_per_order",
            text=city_df.sort_values("cm_per_order", ascending=False)["cm_per_order"].map(lambda v: f"₹{v:.1f}"),
            color="cm_per_order", color_continuous_scale=["#dc2626", "#f59e0b", "#16a34a"],
            title="Filtered CM / Order by City (₹)",
        )
        fig_c.update_layout(coloraxis_showscale=False, height=380)
        st.plotly_chart(fig_c, use_container_width=True)

    st.subheader("Store Drill-Down (Filtered Selection)")
    drill_city = st.selectbox("Drill into City (Stores)", ["All Selected"] + sel_cities)
    d_city_sql = f"city IN {sql_in(sel_cities)}" if drill_city == "All Selected" else f"city = '{drill_city}'"
    store_df = con.execute(f"""
    SELECT
        o.store_id, o.city, o.night_enabled,
        COUNT(*) AS orders,
        SUM(CASE WHEN o.is_night THEN 1 ELSE 0 END) AS night_orders,
        ROUND(AVG(o.gmv), 2) AS aov,
        ROUND(100.0 * AVG(CASE WHEN o.is_on_time THEN 1.0 ELSE 0.0 END), 1) AS on_time_pct,
        ROUND(100.0 * SUM(o.refund_gmv) / SUM(o.gmv), 2) AS refund_pct,
        ROUND(SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost), 2) AS var_cm
    FROM clean_delivered_orders o
    WHERE is_since_launch AND {d_city_sql}
      AND hour_band IN {sql_in(sel_bands)}
      AND week_num IN {sql_in(sel_weeks, quote=False)}
      AND experiment_group IN {sql_in(sel_groups)}
    GROUP BY 1, 2, 3
    ORDER BY var_cm DESC
    """).df()
    n_nights_sel = len(sel_weeks) * 7
    store_df["alloc_store_cost"] = np.where(
        store_df["night_enabled"] & ("Night (00-04)" in sel_bands),
        n_nights_sel * 2300.0 * grp_share, 0.0
    )
    store_df["total_cm"] = (store_df["var_cm"] - store_df["alloc_store_cost"]).round(2)
    store_df["cm_per_order"] = (store_df["total_cm"] / store_df["orders"]).round(2)
    store_df["night_orders_per_sn"] = np.where(
        store_df["night_enabled"], (store_df["night_orders"] / n_nights_sel).round(1), np.nan
    )
    st.dataframe(store_df, use_container_width=True, hide_index=True)

with tab2:
    st.subheader("Free Delivery vs. Control — Decaying Novelty Effect")
    st.markdown(
        "**Randomization Check:** SRM χ² = `0.9147` (`p = 0.339`), City χ² = `2.41` (`p = 0.493`), "
        "Pre-launch orders/user `p = 0.826`. Compliance = **100%** (control ₹25, free_delivery ₹0)."
    )
    nov_df = pd.DataFrame(summary["exp"]["weekly_novelty"])
    col1, col2 = st.columns(2)
    with col1:
        fig_n = go.Figure()
        fig_n.add_trace(go.Scatter(x=nov_df["week_num"], y=nov_df["t_opu"], name="Free Delivery (₹0)", mode="lines+markers", line=dict(width=3, color="#2563eb")))
        fig_n.add_trace(go.Scatter(x=nov_df["week_num"], y=nov_df["c_opu"], name="Control (₹25)", mode="lines+markers", line=dict(width=3, color="#64748b")))
        fig_n.update_layout(title="Weekly Night Orders per Assigned User", xaxis_title="Week", yaxis_title="Orders / Assigned User", height=360)
        st.plotly_chart(fig_n, use_container_width=True)
    with col2:
        fig_l = px.bar(
            nov_df, x="week_num", y="lift_pct",
            text=nov_df["lift_pct"].map(lambda v: f"{v:+.1f}%"),
            color=nov_df["p_value"] < 0.05,
            color_discrete_map={True: "#16a34a", False: "#94a3b8"},
            title="Weekly Lift (%) — Grey = Not Statistically Significant",
            labels={"week_num": "Week", "lift_pct": "Lift (%)"},
        )
        fig_l.update_layout(showlegend=False, height=360)
        st.plotly_chart(fig_l, use_container_width=True)

    st.dataframe(nov_df, use_container_width=True, hide_index=True)

    st.subheader("Full Experiment Metrics (ITT & Customer-Clustered)")
    st.dataframe(pd.DataFrame(summary["exp"]["user_metrics"]), use_container_width=True, hide_index=True)

with tab3:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Bonus 1: Does Night Ordering Build a Daytime Habit?")
        halo_df = pd.DataFrame(summary["bonus_halo"]["metrics"])
        st.dataframe(halo_df[["metric", "treat_mean", "ctrl_mean", "abs_diff", "ci_lo", "ci_hi", "p_value", "sig_5pct"]], use_container_width=True, hide_index=True)
        st.info("Zero daytime habit halo: Night users placed 3.439 day orders post-launch vs 3.437 for day-only users (p = 0.96). DiD = -0.053 (p = 0.089).")

    with col2:
        st.subheader("Bonus 2: 4-Week Night Demand Forecast (W17–W20)")
        hist_d = con.execute("""
        SELECT order_date_ist::VARCHAR AS date, COUNT(*) AS actual
        FROM clean_delivered_orders WHERE is_since_launch AND is_night
        GROUP BY 1 ORDER BY 1
        """).df()
        fc_d = pd.DataFrame(summary["bonus_forecast"]["daily_all"])
        fig_f = go.Figure()
        fig_f.add_trace(go.Scatter(x=hist_d["date"], y=hist_d["actual"], name="Actual (W9–W16)", line=dict(color="#1e293b")))
        fig_f.add_trace(go.Scatter(x=fc_d["date"], y=fc_d["hi95"], mode="lines", line=dict(width=0), showlegend=False))
        fig_f.add_trace(go.Scatter(x=fc_d["date"], y=fc_d["lo95"], mode="lines", line=dict(width=0), fill="tonexty", fillcolor="rgba(37,99,235,0.18)", name="95% PI"))
        fig_f.add_trace(go.Scatter(x=fc_d["date"], y=fc_d["forecast"], name="Forecast (W17–W20)", line=dict(color="#2563eb", dash="dash", width=2.5)))
        fig_f.update_layout(title="Daily Night Orders: Actual vs Holt-Winters Forecast (MAPE = 3.12%)", height=360)
        st.plotly_chart(fig_f, use_container_width=True)

with tab4:
    st.subheader("Data Quality Proof: UTC→IST Shift Across Closed Hours (04:00–06:00)")
    hr_comp = con.execute("""
    WITH d AS (
        SELECT
            EXTRACT(hour FROM created_at_ist)::INT AS ist_hr,
            EXTRACT(hour FROM CASE WHEN is_utc_raw THEN strptime(replace(created_at_raw, 'Z', ''), '%Y-%m-%dT%H:%M:%S') ELSE created_at_ist END)::INT AS naive_hr
        FROM clean_all_events
        WHERE status='DELIVERED' AND created_at_ist >= TIMESTAMP '2026-09-28 00:00:00'
    )
    SELECT h.hr, COALESCE(i.n, 0) AS ist_orders, COALESCE(nv.n, 0) AS naive_orders
    FROM (SELECT unnest(range(0, 24)) AS hr) h
    LEFT JOIN (SELECT ist_hr AS hr, COUNT(*) AS n FROM d GROUP BY 1) i ON h.hr = i.hr
    LEFT JOIN (SELECT naive_hr AS hr, COUNT(*) AS n FROM d GROUP BY 1) nv ON h.hr = nv.hr
    ORDER BY h.hr
    """).df()
    fig_u = go.Figure()
    fig_u.add_trace(go.Bar(x=hr_comp["hr"], y=hr_comp["ist_orders"], name="Cleaned IST", marker_color="#16a34a"))
    fig_u.add_trace(go.Scatter(x=hr_comp["hr"], y=hr_comp["naive_orders"], name="Naive Unconverted", line=dict(color="#dc2626", width=3)))
    fig_u.update_layout(title="Hourly Orders Since Launch: Fixed IST (0 orders 04–06) vs Naive (4,290 phantom orders!)", xaxis_title="Hour of Day", height=400)
    st.plotly_chart(fig_u, use_container_width=True)
    st.dataframe(pd.DataFrame(summary["m1"]["dup_breakdown"]), use_container_width=True, hide_index=True)

with tab5:
    st.subheader("The 12 Business Questions — Answer Table")
    with open(os.path.join(ROOT, "sql", "02_questions_12.sql")) as f:
        sql_raw = f.read()
    q_blocks = [
        ("Q1", "Delivered orders after cleaning (all 16 weeks)", "316,981"),
        ("Q2", "Net GMV by city since launch (ranked)", "1. Bengaluru ₹3.21 Cr | 2. Mumbai ₹2.92 Cr | 3. Gurugram ₹1.70 Cr | 4. Hyderabad ₹1.68 Cr"),
        ("Q3", "Share of orders since launch that are night (%)", "16.89% (29,343 / 173,726)"),
        ("Q4", "Average order value (GMV) since launch", "Night: ₹475.08 | Day: ₹575.30"),
        ("Q5", "On-time % since launch", "Night: 80.31% (15-min SLA) | Day: 66.58% (10-min SLA)"),
        ("Q6", "Contribution margin / order since launch", "Night: -₹21.52 | Day: +₹97.17"),
        ("Q7", "City with most negative night CM / order", "Hyderabad (-₹52.14 / night order; Gurugram -₹50.65)"),
        ("Q8", "Night repeat rate (2+ night orders)", "85.72% (7,687 / 8,968 night buyers)"),
        ("Q9", "Refund rate (refunded GMV / GMV) since launch", "Night: 2.72% | Day: 1.81%"),
        ("Q10", "Duplicate order rows removed", "3,702 total (1,133 exact + 2,569 variant; 3,685 non-test)"),
        ("Q11", "Raw rows stamped in UTC", "102,224 (30.04% of raw rows)"),
        ("Q12", "Night orders / assigned user & lift", "Free: 0.7467 | Control: 0.6501 | Lift: +14.85% (95% CI: +10.1% to +19.8%; W16: -0.03%)"),
    ]
    st.dataframe(pd.DataFrame(q_blocks, columns=["#", "Question", "Answer"]), use_container_width=True, hide_index=True)
    with st.expander("View Full SQL Queries (02_questions_12.sql)"):
        st.code(sql_raw, language="sql")

with tab6:
    st.subheader("Bonus 3: Ask the Data (Live DuckDB NL→SQL)")
    st.caption("Ask a question in plain English (or click a preset) — runs verified SQL live against zippto.duckdb!")
    presets = [
        "Which store has the best night contribution margin?",
        "What is the night refund rate by city?",
        "Show weekly night orders for free delivery vs control",
        "Which city has the lowest on-time % at night?",
        "What is the variable CM per order with vs without NIGHT15?",
        "How many orders were cancelled at night vs day?",
    ]
    choice = st.selectbox("Quick questions", ["-- Choose or type below --"] + presets)
    q_in = st.text_input("Or ask your own question:", value="" if choice.startswith("--") else choice)

    def nl_to_sql(text: str):
        t = text.lower()
        if "store" in t and ("best" in t or "margin" in t or "profit" in t or "worst" in t):
            order = "ASC" if "worst" in t else "DESC"
            return "Store Night Unit Economics", f"""
                SELECT o.store_id, o.city, COUNT(*) AS night_orders,
                       ROUND(COUNT(*) / 56.0, 2) AS orders_per_sn,
                       ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost), 2) AS var_cm_per_order,
                       ROUND(AVG(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) - (2300.0 * 56 / COUNT(*)), 2) AS cm_per_order
                FROM clean_delivered_orders o
                WHERE is_since_launch AND is_night
                GROUP BY 1, 2 ORDER BY cm_per_order {order}
            """
        if "refund" in t:
            return "Refund Rate by City (Night vs Day)", """
                SELECT city,
                       CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS daypart,
                       COUNT(*) AS orders,
                       ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_gmv_pct
                FROM clean_delivered_orders WHERE is_since_launch
                GROUP BY 1, 2 ORDER BY 2 DESC, 4 DESC
            """
        if "weekly" in t or "novelty" in t or "free" in t or "control" in t:
            return "Weekly Night Orders: Free Delivery vs Control", """
                SELECT week_num, experiment_group, COUNT(*) AS night_orders,
                       ROUND(AVG(gmv), 2) AS aov,
                       ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS var_cm_per_order
                FROM clean_delivered_orders WHERE is_since_launch AND is_night
                GROUP BY 1, 2 ORDER BY 1, 2
            """
        if "on-time" in t or "ontime" in t or "late" in t:
            return "Night On-Time % by City", """
                SELECT city, COUNT(*) AS night_orders,
                       ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
                       ROUND(AVG(delivered_minutes), 2) AS avg_deliv_min
                FROM clean_delivered_orders WHERE is_since_launch AND is_night
                GROUP BY 1 ORDER BY on_time_pct ASC
            """
        if "night15" in t or "promo" in t or "discount" in t:
            return "Promo Code Impact (Night Orders)", """
                SELECT COALESCE(promo_code, 'NONE') AS promo_code,
                       COUNT(*) AS night_orders,
                       ROUND(AVG(gmv), 2) AS avg_gmv,
                       ROUND(AVG(discount), 2) AS avg_discount,
                       ROUND(AVG(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS var_cm_per_order
                FROM clean_delivered_orders WHERE is_since_launch AND is_night
                GROUP BY 1 ORDER BY 2 DESC
            """
        if "cancel" in t:
            return "Cancellation Rate (Night vs Day)", """
                SELECT CASE WHEN EXTRACT(hour FROM created_at_ist) BETWEEN 0 AND 3 THEN 'Night' ELSE 'Day' END AS daypart,
                       COUNT(*) AS placed_orders,
                       SUM(CASE WHEN status='CANCELLED' THEN 1 ELSE 0 END) AS cancelled,
                       ROUND(100.0 * AVG(CASE WHEN status='CANCELLED' THEN 1.0 ELSE 0.0 END), 2) AS cancel_rate_pct
                FROM clean_all_events
                WHERE created_at_ist >= TIMESTAMP '2026-09-28 00:00:00'
                  AND status IN ('DELIVERED', 'CANCELLED')
                GROUP BY 1 ORDER BY 1 DESC
            """
        return "Overview Summary by City (Night, Since Launch)", """
            SELECT city, COUNT(*) AS night_orders,
                   ROUND(SUM(net_gmv), 0) AS net_gmv,
                   ROUND(AVG(gmv), 2) AS aov,
                   ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct
            FROM clean_delivered_orders WHERE is_since_launch AND is_night
            GROUP BY 1 ORDER BY 2 DESC
        """

    if q_in.strip():
        title, sql = nl_to_sql(q_in)
        st.markdown(f"**{title}**")
        df_res = con.execute(sql).df()
        st.dataframe(df_res, use_container_width=True, hide_index=True)
        with st.expander("Generated SQL"):
            st.code(sql.strip(), language="sql")
