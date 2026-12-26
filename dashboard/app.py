import os
import json
import duckdb
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
from delivery_anim import inject_background_rider, render_delivery_trend_chart

st.set_page_config(
    page_title="Zippto Night Owl — Analytics & Experiment Dashboard",
    page_icon="🦉",
    layout="wide",
)
inject_background_rider()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "zippto.duckdb")
SUMMARY_PATH = os.path.join(ROOT, "analysis_summary.json")

ALL_CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
ALL_BANDS = [
    "Night (00-04)",
    "Morning (06-12)",
    "Afternoon (12-18)",
    "Evening Peak (18-22)",
    "Late Night (22-24)",
]
ALL_WEEKS_POST = list(range(9, 17))
ALL_WEEKS_FULL = list(range(1, 17))
ALL_GROUPS = ["control", "free_delivery"]

POS_COLOR = "#16a34a"
NEG_COLOR = "#dc2626"
ORDERS_COLOR = "#2563eb"
GMV_COLOR = "#f59e0b"
NIGHT_COLOR = "#4f46e5"
DAY_COLOR = "#0ea5e9"


@st.cache_resource
def get_conn():
    return duckdb.connect(DB_PATH, read_only=True)


@st.cache_data
def load_summary():
    with open(SUMMARY_PATH) as f:
        return json.load(f)


def sql_in(vals, quote=True):
    if quote:
        return "(" + ", ".join(f"'{v}'" for v in vals) + ")"
    return "(" + ", ".join(str(v) for v in vals) + ")"


def format_inr_cr(v: float) -> str:
    if abs(v) >= 1e7:
        return f"₹{v / 1e7:.2f} Cr"
    if abs(v) >= 1e5:
        return f"₹{v / 1e5:.2f} L"
    return f"₹{v:,.0f}"


def cm_colors(series):
    return [POS_COLOR if float(v) >= 0 else NEG_COLOR for v in series]


def make_orders_gmv_chart(df, x_col, title, x_label, height=400):
    max_ord = float(df["orders"].max()) if len(df) else 1.0
    max_gmv_l = float((df["net_gmv"] / 1e5).max()) if len(df) else 1.0
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=df[x_col],
            y=df["orders"],
            name="Overall Orders",
            marker_color=ORDERS_COLOR,
            text=df["orders"].map(lambda v: f"{int(v):,}"),
            textposition="inside",
            insidetextanchor="middle",
            textfont=dict(color="white", size=11),
            hovertemplate="%{x}<br>Orders: %{y:,}<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=df[x_col],
            y=df["net_gmv"] / 1e5,
            name="Net GMV (₹ Lakhs)",
            mode="lines+markers+text",
            line=dict(color=GMV_COLOR, width=3),
            marker=dict(size=9, color=GMV_COLOR, line=dict(color="white", width=1.5)),
            text=(df["net_gmv"] / 1e5).map(lambda v: f"₹{v:.1f}L"),
            textposition="top center",
            textfont=dict(color="#b45309", size=11),
            hovertemplate="%{x}<br>Net GMV: ₹%{y:.2f}L<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title=dict(text=title, y=0.97, x=0.0, xanchor="left"),
        height=height,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
        margin=dict(t=86, b=58, l=45, r=45),
        barmode="group",
    )
    fig.update_xaxes(title_text=x_label, automargin=True)
    fig.update_yaxes(title_text="Overall Orders", secondary_y=False, showgrid=True, range=[0, max_ord * 1.28])
    fig.update_yaxes(title_text="Net GMV (₹ Lakhs)", secondary_y=True, showgrid=False, range=[0, max_gmv_l * 1.32])
    return fig


def make_cm_bar(df, x_col, y_col, title, x_label, height=360):
    vals = df[y_col].fillna(0.0)
    fig = go.Figure(
        go.Bar(
            x=df[x_col],
            y=vals,
            marker_color=cm_colors(vals),
            text=vals.map(lambda v: f"{'−₹' if v < 0 else '₹'}{abs(v):.1f}"),
            textposition="outside",
            hovertemplate="%{x}<br>CM / Order: ₹%{y:.2f}<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_color="#64748b", line_width=1)
    fig.update_layout(
        title=title,
        xaxis_title=x_label,
        yaxis_title="CM / Order (₹)",
        height=height,
        margin=dict(t=55, b=40, l=40, r=20),
    )
    return fig


def render_kpi_strip(where_clause, sel_cities, sel_bands, sel_weeks, sel_groups, show_fixed_note=True):
    kpi_sql = f"""
    SELECT
        COUNT(*) AS orders,
        COALESCE(SUM(gmv), 0.0) AS gross_gmv,
        COALESCE(SUM(refund_gmv), 0.0) AS refund_gmv,
        COALESCE(SUM(net_gmv), 0.0) AS net_gmv,
        COALESCE(AVG(gmv), 0.0) AS aov,
        COALESCE(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 0.0) AS on_time_pct,
        COALESCE(100.0 * SUM(refund_gmv) / NULLIF(SUM(gmv), 0), 0.0) AS refund_pct,
        COALESCE(SUM(net_revenue_pre_refund - rider_cost - packaging_cost), 0.0) AS total_var_cm,
        COALESCE(SUM(CASE WHEN is_night THEN 1 ELSE 0 END), 0) AS night_orders
    FROM clean_delivered_orders
    WHERE {where_clause}
    """
    kpi = con.execute(kpi_sql).df().iloc[0]

    rep = con.execute(f"""
    WITH u AS (
        SELECT customer_id, COUNT(*) AS n
        FROM clean_delivered_orders
        WHERE {where_clause}
        GROUP BY 1
    )
    SELECT COALESCE(100.0 * AVG(CASE WHEN n >= 2 THEN 1.0 ELSE 0.0 END), 0.0) AS repeat_pct,
           COUNT(*) AS buyers
    FROM u
    """).df().iloc[0]

    post_weeks = [w for w in sel_weeks if w >= 9]
    if "Night (00-04)" in sel_bands and post_weeks:
        raw_store_cost = float(con.execute(f"""
        SELECT COALESCE(SUM(night_store_cost_inr), 0.0)
        FROM night_store_nights
        WHERE city IN {sql_in(sel_cities)}
          AND week_num IN {sql_in(post_weeks, quote=False)}
        """).fetchone()[0])
    else:
        raw_store_cost = 0.0
    grp_share = len(sel_groups) / 2.0
    alloc_store_cost = raw_store_cost * grp_share
    total_cm = float(kpi["total_var_cm"]) - alloc_store_cost
    cm_per_order = total_cm / kpi["orders"] if kpi["orders"] else 0.0

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Overall Orders", f"{int(kpi['orders']):,}", f"{int(kpi['night_orders']):,} night", delta_color="off", delta_arrow="off")
    c2.metric("Net GMV", format_inr_cr(kpi["net_gmv"]), f"Gross {format_inr_cr(kpi['gross_gmv'])}", delta_color="off", delta_arrow="off")
    c3.metric("AOV (GMV)", f"₹{kpi['aov']:,.0f}", f"Refund {kpi['refund_pct']:.2f}%", delta_color="off", delta_arrow="off")
    c4.metric(
        "CM / Order",
        f"{'−₹' if cm_per_order < 0 else '₹'}{abs(cm_per_order):,.2f}",
        f"Total {format_inr_cr(total_cm)}",
        delta_color="normal" if cm_per_order >= 0 else "inverse",
        delta_arrow="off",
    )
    c5.metric("Repeat Rate", f"{rep['repeat_pct']:.1f}%", f"{int(rep['buyers']):,} buyers", delta_color="off", delta_arrow="off")
    c6.metric("On-Time %", f"{kpi['on_time_pct']:.1f}%")

    if show_fixed_note and len(sel_groups) == 1 and "Night (00-04)" in sel_bands and post_weeks:
        st.caption("Note: Fixed night store cost (₹2,300/store-night) is prorated 50% when filtering to a single experiment group.")

    return alloc_store_cost, grp_share


# --- Load Data ---
con = get_conn()
summary = load_summary()

# Initialize session state for page and entity drill-downs
if "page" not in st.session_state:
    st.session_state.page = "Overview"
if "selected_city" not in st.session_state:
    st.session_state.selected_city = "All Cities"
if "selected_band" not in st.session_state:
    st.session_state.selected_band = "All Hour Bands"
if "selected_week" not in st.session_state:
    st.session_state.selected_week = "All Weeks"

# --- Sidebar Navigation ---
st.sidebar.title("🦉 Zippto Night Owl")
st.sidebar.caption("Post-launch: Sep 28 – Nov 22, 2026 (W9–W16, IST)")

PAGES = [
    "Overview",
    "City",
    "Hour Band",
    "Week",
    "Experiment & Novelty",
    "Habit & Forecast",
    "Data Quality",
    "12 Questions",
    "Ask the Data",
]
page = st.sidebar.radio("Pages", PAGES, key="page")

st.sidebar.divider()
st.sidebar.subheader("Global Experiment Filter")
sel_groups = st.sidebar.multiselect("Experiment Group", ALL_GROUPS, default=ALL_GROUPS)
if not sel_groups:
    st.sidebar.warning("Select at least one experiment group.")
    st.stop()


# ============================================================================
# PAGE 1: OVERVIEW
# ============================================================================
if page == "Overview":
    st.title("Zippto Night Owl: Profitability & Experiment Dashboard")
    st.markdown(
        "Settling the CFO vs. Growth debate with cleaned IST data "
        "(`316,981` delivered orders over 16 weeks; `173,726` since launch, `29,343` night orders)."
    )

    where_all = f"is_since_launch AND experiment_group IN {sql_in(sel_groups)}"
    alloc_sc, grp_share = render_kpi_strip(where_all, ALL_CITIES, ALL_BANDS, ALL_WEEKS_POST, sel_groups)

    st.divider()
    st.subheader("Quick Jump to Dedicated Views")
    q1, q2, q3 = st.columns(3)
    with q1:
        with st.container(border=True):
            st.markdown("### 🏙️ City View")
            st.caption("Click any city to view its dedicated graph with Overall Orders, Net GMV, Hour Bands, Weekly trend & Store drill-down.")
            if st.button("Open City Page →", use_container_width=True, key="go_city"):
                st.session_state.page = "City"
                st.rerun()
    with q2:
        with st.container(border=True):
            st.markdown("### 🕒 Hour Band View")
            st.caption("Compare Night (00–04) vs Day bands across Overall Orders, Net GMV, hourly curve (00–23), and CM/order.")
            if st.button("Open Hour Band Page →", use_container_width=True, key="go_band"):
                st.session_state.page = "Hour Band"
                st.rerun()
    with q3:
        with st.container(border=True):
            st.markdown("### 📅 Week View")
            st.caption("Track Overall Orders, Net GMV, and Night vs Day trends week-by-week (W9–W16 or full 16 weeks).")
            if st.button("Open Week Page →", use_container_width=True, key="go_week"):
                st.session_state.page = "Week"
                st.rerun()

    st.subheader("Post-Launch Snapshot: Overall Orders & Net GMV by City")
    city_ov = con.execute(f"""
    SELECT
        o.city,
        COUNT(*) AS orders,
        SUM(o.net_gmv) AS net_gmv,
        SUM(o.net_revenue_pre_refund - o.rider_cost - o.packaging_cost) AS var_cm
    FROM clean_delivered_orders o
    WHERE {where_all}
    GROUP BY 1
    ORDER BY net_gmv DESC
    """).df()
    sc_city = con.execute(f"""
    SELECT city, SUM(night_store_cost_inr) * {grp_share} AS store_cost
    FROM night_store_nights GROUP BY 1
    """).df()
    city_ov = city_ov.merge(sc_city, on="city", how="left")
    city_ov["cm_per_order"] = (city_ov["var_cm"] - city_ov["store_cost"]) / city_ov["orders"]

    render_delivery_trend_chart(
        city_ov, "city", "orders", "net_gmv",
        "🛵 Live Delivery Fleet Trend — Overall Orders & Net GMV by City",
        height=320,
    )
    col_l, col_r = st.columns(2)
    with col_l:
        st.plotly_chart(
            make_orders_gmv_chart(city_ov, "city", "Overall Orders & Net GMV by City", "City"),
            use_container_width=True,
        )
    with col_r:
        st.plotly_chart(
            make_cm_bar(city_ov, "city", "cm_per_order", "Blended CM / Order by City (Green ≥ 0)", "City"),
            use_container_width=True,
        )


# ============================================================================
# PAGE 2: CITY (Dedicated Page with Clickable City Selector & Graphs)
# ============================================================================
elif page == "City":
    st.title("🏙️ City Analysis — Overall Orders & Net GMV")
    st.caption("Click a city below (or click a bar in the city chart) to inspect that city's overall orders, Net GMV, trends, hour bands, and stores.")

    sel_bands = st.sidebar.multiselect("Hour Band", ALL_BANDS, default=ALL_BANDS)
    sel_weeks = st.sidebar.multiselect("Week", ALL_WEEKS_POST, default=ALL_WEEKS_POST, format_func=lambda w: f"W{w}")
    if not sel_bands or not sel_weeks:
        st.warning("Select at least one Hour Band and Week in the sidebar.")
        st.stop()

    # Clickable City buttons row
    btn_cols = st.columns(len(ALL_CITIES) + 1)
    city_options = ["All Cities"] + ALL_CITIES
    for col, cname in zip(btn_cols, city_options):
        is_active = (st.session_state.selected_city == cname)
        if col.button(
            cname,
            type="primary" if is_active else "secondary",
            use_container_width=True,
            key=f"city_btn_{cname}",
        ):
            st.session_state.selected_city = cname
            st.rerun()

    active_city = st.session_state.selected_city
    active_cities_list = ALL_CITIES if active_city == "All Cities" else [active_city]
    where_city_page = f"""
        is_since_launch
        AND city IN {sql_in(active_cities_list)}
        AND hour_band IN {sql_in(sel_bands)}
        AND week_num IN {sql_in(sel_weeks, quote=False)}
        AND experiment_group IN {sql_in(sel_groups)}
    """

    alloc_sc, grp_share = render_kpi_strip(
        where_city_page, active_cities_list, sel_bands, sel_weeks, sel_groups
    )

    if active_city == "All Cities":
        st.subheader("All Cities Comparison — Click any City Bar or Button Above")
        city_df = con.execute(f"""
        SELECT
            city,
            COUNT(*) AS orders,
            SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
            SUM(gmv) AS gross_gmv,
            SUM(refund_gmv) AS refund_gmv,
            SUM(net_gmv) AS net_gmv,
            AVG(gmv) AS aov,
            100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct,
            SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS var_cm,
            SUM(CASE WHEN is_night THEN net_revenue_pre_refund - rider_cost - packaging_cost ELSE 0.0 END) AS night_var_cm
        FROM clean_delivered_orders
        WHERE is_since_launch
          AND hour_band IN {sql_in(sel_bands)}
          AND week_num IN {sql_in(sel_weeks, quote=False)}
          AND experiment_group IN {sql_in(sel_groups)}
        GROUP BY 1
        ORDER BY net_gmv DESC
        """).df()
        sc_city = con.execute(f"""
        SELECT city, SUM(night_store_cost_inr) * {grp_share} AS store_cost
        FROM night_store_nights
        WHERE week_num IN {sql_in(sel_weeks, quote=False)}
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

        render_delivery_trend_chart(
            city_df, "city", "orders", "net_gmv",
            "🛵 Live Delivery Fleet Trend — Overall Orders & Net GMV across Cities",
            height=320,
        )

        # Interactive clickable chart (selecting a city bar drills into that city!)
        fig_sel = make_orders_gmv_chart(
            city_df, "city", "Overall Orders & Net GMV by City (click a bar to drill down)", "City", height=410
        )
        event = st.plotly_chart(fig_sel, use_container_width=True, on_select="rerun", selection_mode="points", key="city_bar_select")
        if event and event.selection and event.selection.points:
            clicked_x = event.selection.points[0].get("x")
            if clicked_x in ALL_CITIES:
                st.session_state.selected_city = clicked_x
                st.rerun()

        c_l, c_r = st.columns(2)
        with c_l:
            st.plotly_chart(
                make_cm_bar(city_df, "city", "cm_per_order", "Overall CM / Order by City (₹)", "City"),
                use_container_width=True,
            )
        with c_r:
            if "Night (00-04)" in sel_bands and city_df["night_orders"].sum() > 0:
                st.plotly_chart(
                    make_cm_bar(city_df, "city", "night_cm_per_order", "Night-Only CM / Order by City (₹)", "City"),
                    use_container_width=True,
                )
            else:
                fig_ot = px.bar(
                    city_df, x="city", y="on_time_pct", text=city_df["on_time_pct"].map(lambda v: f"{v:.1f}%"),
                    title="On-Time % by City", color_discrete_sequence=[ORDERS_COLOR],
                )
                fig_ot.update_layout(height=360)
                st.plotly_chart(fig_ot, use_container_width=True)

        disp_city = city_df[[
            "city", "orders", "night_orders", "net_gmv", "aov", "on_time_pct", "cm_per_order", "night_cm_per_order"
        ]].copy()
        disp_city["net_gmv"] = disp_city["net_gmv"].round(0)
        disp_city["aov"] = disp_city["aov"].round(2)
        disp_city["on_time_pct"] = disp_city["on_time_pct"].round(1)
        disp_city["cm_per_order"] = disp_city["cm_per_order"].round(2)
        disp_city["night_cm_per_order"] = disp_city["night_cm_per_order"].round(2)
        st.dataframe(disp_city, use_container_width=True, hide_index=True)

    else:
        # Dedicated single-city deep dive!
        st.subheader(f"📍 {active_city} — Overall Orders & Net GMV Deep-Dive")

        wk_city = con.execute(f"""
        SELECT
            week_num,
            'W' || week_num AS week_label,
            COUNT(*) AS orders,
            SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
            SUM(CASE WHEN NOT is_night THEN 1 ELSE 0 END) AS day_orders,
            SUM(net_gmv) AS net_gmv,
            SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS var_cm
        FROM clean_delivered_orders
        WHERE {where_city_page}
        GROUP BY 1, 2
        ORDER BY 1
        """).df()
        sc_wk = con.execute(f"""
        SELECT week_num, SUM(night_store_cost_inr) * {grp_share} AS store_cost
        FROM night_store_nights
        WHERE city = '{active_city}' AND week_num IN {sql_in(sel_weeks, quote=False)}
        GROUP BY 1
        """).df()
        wk_city = wk_city.merge(sc_wk, on="week_num", how="left").fillna({"store_cost": 0.0})
        if "Night (00-04)" not in sel_bands:
            wk_city["store_cost"] = 0.0
        wk_city["cm_per_order"] = (wk_city["var_cm"] - wk_city["store_cost"]) / wk_city["orders"]

        hb_city = con.execute(f"""
        SELECT
            hour_band,
            MIN(order_hour_ist) AS min_hr,
            COUNT(*) AS orders,
            SUM(net_gmv) AS net_gmv,
            AVG(gmv) AS aov,
            SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS var_cm
        FROM clean_delivered_orders
        WHERE {where_city_page}
        GROUP BY 1
        ORDER BY min_hr
        """).df()
        city_sc_tot = float(wk_city["store_cost"].sum())
        hb_city["cm_per_order"] = np.where(
            hb_city["hour_band"] == "Night (00-04)",
            (hb_city["var_cm"] - city_sc_tot) / hb_city["orders"],
            hb_city["var_cm"] / hb_city["orders"],
        )

        render_delivery_trend_chart(
            wk_city, "week_label", "orders", "net_gmv",
            f"🛵 {active_city}: Live Delivery Riders — Weekly Overall Orders & Net GMV",
            height=315,
        )
        render_delivery_trend_chart(
            hb_city, "hour_band", "orders", "net_gmv",
            f"🛵 {active_city}: Live Delivery Riders — Hour Band Surge & Drop",
            height=315,
        )

        c_l, c_r = st.columns(2)
        with c_l:
            st.plotly_chart(
                make_orders_gmv_chart(
                    wk_city, "week_label", f"{active_city}: Weekly Overall Orders & Net GMV", "Week"
                ),
                use_container_width=True,
            )
        with c_r:
            st.plotly_chart(
                make_orders_gmv_chart(
                    hb_city, "hour_band", f"{active_city}: Overall Orders & Net GMV by Hour Band", "Hour Band (IST)"
                ),
                use_container_width=True,
            )

        c_l2, c_r2 = st.columns(2)
        with c_l2:
            st.plotly_chart(
                make_cm_bar(
                    hb_city, "hour_band", "cm_per_order", f"{active_city}: CM / Order by Hour Band (₹)", "Hour Band (IST)"
                ),
                use_container_width=True,
            )
        with c_r2:
            fig_dn = go.Figure()
            fig_dn.add_trace(go.Bar(x=wk_city["week_label"], y=wk_city["day_orders"], name="Day Orders", marker_color=DAY_COLOR))
            fig_dn.add_trace(go.Bar(x=wk_city["week_label"], y=wk_city["night_orders"], name="Night Orders", marker_color=NIGHT_COLOR))
            fig_dn.update_layout(
                title=f"{active_city}: Weekly Day vs Night Orders",
                barmode="stack", xaxis_title="Week", yaxis_title="Orders", height=360,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            st.plotly_chart(fig_dn, use_container_width=True)

        st.subheader(f"Store Drill-Down — {active_city}")
        st_df = con.execute(f"""
        SELECT
            store_id, night_enabled,
            COUNT(*) AS orders,
            SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
            ROUND(SUM(net_gmv), 0) AS net_gmv,
            ROUND(AVG(gmv), 2) AS aov,
            ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 1) AS on_time_pct,
            ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_pct,
            ROUND(SUM(net_revenue_pre_refund - rider_cost - packaging_cost), 2) AS var_cm
        FROM clean_delivered_orders
        WHERE {where_city_page}
        GROUP BY 1, 2
        ORDER BY net_gmv DESC
        """).df()
        n_nights_sel = len(sel_weeks) * 7
        st_df["alloc_store_cost"] = np.where(
            st_df["night_enabled"] & ("Night (00-04)" in sel_bands),
            n_nights_sel * 2300.0 * grp_share, 0.0,
        )
        st_df["total_cm"] = (st_df["var_cm"] - st_df["alloc_store_cost"]).round(2)
        st_df["cm_per_order"] = (st_df["total_cm"] / st_df["orders"]).round(2)
        st_df["night_orders_per_sn"] = np.where(
            st_df["night_enabled"], (st_df["night_orders"] / n_nights_sel).round(1), np.nan
        )
        st.dataframe(st_df, use_container_width=True, hide_index=True)


# ============================================================================
# PAGE 3: HOUR BAND (Dedicated Page)
# ============================================================================
elif page == "Hour Band":
    st.title("🕒 Hour Band Analysis — Overall Orders & Net GMV")
    st.caption("Inspect each IST daypart independently: overall orders, Net GMV, hour-by-hour curve (00–23), CM/order, and city split.")

    sel_cities = st.sidebar.multiselect("City", ALL_CITIES, default=ALL_CITIES)
    sel_weeks = st.sidebar.multiselect("Week", ALL_WEEKS_POST, default=ALL_WEEKS_POST, format_func=lambda w: f"W{w}")
    if not sel_cities or not sel_weeks:
        st.warning("Select at least one City and Week in the sidebar.")
        st.stop()

    band_labels = {
        "All Hour Bands": "All",
        "Night (00-04)": "Night",
        "Morning (06-12)": "Morning",
        "Afternoon (12-18)": "Afternoon",
        "Evening Peak (18-22)": "Evening",
        "Late Night (22-24)": "Late",
    }
    band_options = ["All Hour Bands"] + ALL_BANDS
    b_cols = st.columns(len(band_options))
    for col, bname in zip(b_cols, band_options):
        is_active = (st.session_state.selected_band == bname)
        if col.button(band_labels[bname], type="primary" if is_active else "secondary", use_container_width=True, key=f"hb_btn_{bname}"):
            st.session_state.selected_band = bname
            st.rerun()

    active_band = st.session_state.selected_band
    active_bands_list = ALL_BANDS if active_band == "All Hour Bands" else [active_band]
    where_hb = f"""
        is_since_launch
        AND city IN {sql_in(sel_cities)}
        AND hour_band IN {sql_in(active_bands_list)}
        AND week_num IN {sql_in(sel_weeks, quote=False)}
        AND experiment_group IN {sql_in(sel_groups)}
    """

    alloc_sc, grp_share = render_kpi_strip(where_hb, sel_cities, active_bands_list, sel_weeks, sel_groups)

    if active_band == "All Hour Bands":
        hb_df = con.execute(f"""
        SELECT
            hour_band, MIN(order_hour_ist) AS min_hr,
            COUNT(*) AS orders,
            SUM(net_gmv) AS net_gmv,
            AVG(gmv) AS aov,
            100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct,
            100.0 * SUM(refund_gmv) / SUM(gmv) AS refund_pct,
            SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS var_cm
        FROM clean_delivered_orders
        WHERE {where_hb}
        GROUP BY 1 ORDER BY min_hr
        """).df()
        hb_df["cm_per_order"] = np.where(
            hb_df["hour_band"] == "Night (00-04)",
            (hb_df["var_cm"] - alloc_sc) / hb_df["orders"],
            hb_df["var_cm"] / hb_df["orders"],
        )

        render_delivery_trend_chart(
            hb_df, "hour_band", "orders", "net_gmv",
            "🛵 Live Delivery Fleet Trend — Surge by Hour Band (More Riders Climbing ↗, 1 Descending ↘)",
            height=320,
        )

        c1, c2 = st.columns(2)
        with c1:
            fig_hb = make_orders_gmv_chart(hb_df, "hour_band", "Overall Orders & Net GMV by Hour Band (click to drill)", "Hour Band (IST)")
            ev = st.plotly_chart(fig_hb, use_container_width=True, on_select="rerun", selection_mode="points", key="hb_bar_select")
            if ev and ev.selection and ev.selection.points:
                cx = ev.selection.points[0].get("x")
                if cx in ALL_BANDS:
                    st.session_state.selected_band = cx
                    st.rerun()
        with c2:
            st.plotly_chart(make_cm_bar(hb_df, "hour_band", "cm_per_order", "CM / Order by Hour Band (Green ≥ 0)", "Hour Band (IST)"), use_container_width=True)

        hr_df = con.execute(f"""
        SELECT order_hour_ist AS hour, COUNT(*) AS orders, SUM(net_gmv) AS net_gmv
        FROM clean_delivered_orders WHERE {where_hb}
        GROUP BY 1 ORDER BY 1
        """).df()
        st.plotly_chart(make_orders_gmv_chart(hr_df, "hour", "Hour-by-Hour Overall Orders & Net GMV (IST, 04–06 Closed)", "Hour of Day (IST)", height=360), use_container_width=True)
        st.dataframe(hb_df.round(2), use_container_width=True, hide_index=True)

    else:
        st.subheader(f"🕒 {active_band} — Detailed Breakdown")
        city_hb = con.execute(f"""
        SELECT
            city, COUNT(*) AS orders, SUM(net_gmv) AS net_gmv,
            AVG(gmv) AS aov,
            100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct,
            SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS var_cm
        FROM clean_delivered_orders WHERE {where_hb}
        GROUP BY 1 ORDER BY net_gmv DESC
        """).df()
        if active_band == "Night (00-04)":
            sc_c = con.execute(f"""
            SELECT city, SUM(night_store_cost_inr) * {grp_share} AS store_cost
            FROM night_store_nights
            WHERE city IN {sql_in(sel_cities)} AND week_num IN {sql_in(sel_weeks, quote=False)}
            GROUP BY 1
            """).df()
            city_hb = city_hb.merge(sc_c, on="city", how="left").fillna({"store_cost": 0.0})
        else:
            city_hb["store_cost"] = 0.0
        city_hb["cm_per_order"] = (city_hb["var_cm"] - city_hb["store_cost"]) / city_hb["orders"]

        wk_hb = con.execute(f"""
        SELECT week_num, 'W' || week_num AS week_label, COUNT(*) AS orders, SUM(net_gmv) AS net_gmv
        FROM clean_delivered_orders WHERE {where_hb}
        GROUP BY 1, 2 ORDER BY 1
        """).df()

        c1, c2 = st.columns(2)
        with c1:
            st.plotly_chart(make_orders_gmv_chart(city_hb, "city", f"{active_band}: Overall Orders & Net GMV by City", "City"), use_container_width=True)
        with c2:
            st.plotly_chart(make_orders_gmv_chart(wk_hb, "week_label", f"{active_band}: Weekly Overall Orders & Net GMV", "Week"), use_container_width=True)

        st.plotly_chart(make_cm_bar(city_hb, "city", "cm_per_order", f"{active_band}: CM / Order by City (₹)", "City"), use_container_width=True)
        st.dataframe(city_hb.round(2), use_container_width=True, hide_index=True)


# ============================================================================
# PAGE 4: WEEK (Dedicated Page)
# ============================================================================
elif page == "Week":
    st.title("📅 Week Analysis — Overall Orders & Net GMV")
    st.caption("Explore week-by-week Overall Orders, Net GMV, Night vs Day split, and city-level performance for any selected week.")

    sel_cities = st.sidebar.multiselect("City", ALL_CITIES, default=ALL_CITIES)
    sel_bands = st.sidebar.multiselect("Hour Band", ALL_BANDS, default=ALL_BANDS)
    wk_range = st.sidebar.radio("Week Range", ["Post-launch (W9–W16)", "All 16 Weeks (W1–W16)"], index=0)
    show_pre = (wk_range == "All 16 Weeks (W1–W16)")
    if not sel_cities or not sel_bands:
        st.warning("Select at least one City and Hour Band in the sidebar.")
        st.stop()

    avail_weeks = ALL_WEEKS_FULL if show_pre else ALL_WEEKS_POST
    if st.session_state.selected_week != "All Weeks" and st.session_state.selected_week not in avail_weeks:
        st.session_state.selected_week = "All Weeks"

    # Clickable week selector row
    wk_options = ["All Weeks"] + avail_weeks
    if len(wk_options) <= 9:
        w_cols = st.columns(len(wk_options))
        for col, wv in zip(w_cols, wk_options):
            lbl = "All" if wv == "All Weeks" else f"W{wv}"
            if col.button(lbl, type="primary" if st.session_state.selected_week == wv else "secondary", use_container_width=True, key=f"wk_btn_{wv}"):
                st.session_state.selected_week = wv
                st.rerun()
    else:
        picked = st.selectbox("Select Week", wk_options, index=wk_options.index(st.session_state.selected_week), format_func=lambda x: "All Weeks" if x == "All Weeks" else f"W{x}")
        if picked != st.session_state.selected_week:
            st.session_state.selected_week = picked
            st.rerun()

    active_week = st.session_state.selected_week
    active_weeks_list = avail_weeks if active_week == "All Weeks" else [int(active_week)]
    time_filter = "" if show_pre else "AND is_since_launch"
    where_wk = f"""
        city IN {sql_in(sel_cities)}
        AND hour_band IN {sql_in(sel_bands)}
        AND week_num IN {sql_in(active_weeks_list, quote=False)}
        AND experiment_group IN {sql_in(sel_groups)}
        {time_filter}
    """

    alloc_sc, grp_share = render_kpi_strip(where_wk, sel_cities, sel_bands, active_weeks_list, sel_groups)

    if active_week == "All Weeks":
        wk_df = con.execute(f"""
        SELECT
            week_num, 'W' || week_num AS week_label,
            MIN(week_start)::VARCHAR AS week_start,
            COUNT(*) AS orders,
            SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
            SUM(CASE WHEN NOT is_night THEN 1 ELSE 0 END) AS day_orders,
            SUM(net_gmv) AS net_gmv,
            AVG(gmv) AS aov,
            SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS var_cm
        FROM clean_delivered_orders
        WHERE {where_wk}
        GROUP BY 1, 2 ORDER BY 1
        """).df()
        sc_wk = con.execute(f"""
        SELECT week_num, SUM(night_store_cost_inr) * {grp_share} AS store_cost
        FROM night_store_nights
        WHERE city IN {sql_in(sel_cities)}
        GROUP BY 1
        """).df()
        wk_df = wk_df.merge(sc_wk, on="week_num", how="left").fillna({"store_cost": 0.0})
        if "Night (00-04)" not in sel_bands:
            wk_df["store_cost"] = 0.0
        wk_df["cm_per_order"] = (wk_df["var_cm"] - wk_df["store_cost"]) / wk_df["orders"]

        render_delivery_trend_chart(
            wk_df, "week_label", "orders", "net_gmv",
            "🛵 Live Delivery Fleet Trend — Weekly Overall Orders & Net GMV",
            height=320,
        )

        fig_wk = make_orders_gmv_chart(wk_df, "week_label", "Weekly Overall Orders & Net GMV (click a week to drill)", "Week", height=400)
        ev = st.plotly_chart(fig_wk, use_container_width=True, on_select="rerun", selection_mode="points", key="wk_bar_select")
        if ev and ev.selection and ev.selection.points:
            wx = str(ev.selection.points[0].get("x", ""))
            if wx.startswith("W") and wx[1:].isdigit():
                wn = int(wx[1:])
                if wn in avail_weeks:
                    st.session_state.selected_week = wn
                    st.rerun()

        c1, c2 = st.columns(2)
        with c1:
            fig_dn = go.Figure()
            fig_dn.add_trace(go.Bar(x=wk_df["week_label"], y=wk_df["day_orders"], name="Day Orders", marker_color=DAY_COLOR))
            fig_dn.add_trace(go.Bar(x=wk_df["week_label"], y=wk_df["night_orders"], name="Night Orders", marker_color=NIGHT_COLOR))
            fig_dn.update_layout(title="Day vs Night Orders by Week", barmode="stack", height=360)
            st.plotly_chart(fig_dn, use_container_width=True)
        with c2:
            st.plotly_chart(make_cm_bar(wk_df, "week_label", "cm_per_order", "CM / Order by Week (Green ≥ 0)", "Week"), use_container_width=True)

        st.dataframe(wk_df.round(2), use_container_width=True, hide_index=True)

    else:
        st.subheader(f"📅 Week W{active_week} — City & Hour Band Breakdown")
        c_wk = con.execute(f"""
        SELECT
            city, COUNT(*) AS orders, SUM(net_gmv) AS net_gmv,
            AVG(gmv) AS aov,
            100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct,
            SUM(net_revenue_pre_refund - rider_cost - packaging_cost) AS var_cm
        FROM clean_delivered_orders WHERE {where_wk}
        GROUP BY 1 ORDER BY net_gmv DESC
        """).df()
        if "Night (00-04)" in sel_bands and int(active_week) >= 9:
            sc_c = con.execute(f"""
            SELECT city, SUM(night_store_cost_inr) * {grp_share} AS store_cost
            FROM night_store_nights
            WHERE city IN {sql_in(sel_cities)} AND week_num = {int(active_week)}
            GROUP BY 1
            """).df()
            c_wk = c_wk.merge(sc_c, on="city", how="left").fillna({"store_cost": 0.0})
        else:
            c_wk["store_cost"] = 0.0
        c_wk["cm_per_order"] = (c_wk["var_cm"] - c_wk["store_cost"]) / c_wk["orders"]

        hb_wk = con.execute(f"""
        SELECT hour_band, MIN(order_hour_ist) AS min_hr, COUNT(*) AS orders, SUM(net_gmv) AS net_gmv
        FROM clean_delivered_orders WHERE {where_wk}
        GROUP BY 1 ORDER BY min_hr
        """).df()

        c1, c2 = st.columns(2)
        with c1:
            st.plotly_chart(make_orders_gmv_chart(c_wk, "city", f"W{active_week}: Overall Orders & Net GMV by City", "City"), use_container_width=True)
        with c2:
            st.plotly_chart(make_orders_gmv_chart(hb_wk, "hour_band", f"W{active_week}: Overall Orders & Net GMV by Hour Band", "Hour Band (IST)"), use_container_width=True)

        st.plotly_chart(make_cm_bar(c_wk, "city", "cm_per_order", f"W{active_week}: CM / Order by City (₹)", "City"), use_container_width=True)
        st.dataframe(c_wk.round(2), use_container_width=True, hide_index=True)


# ============================================================================
# PAGE 5: EXPERIMENT & NOVELTY
# ============================================================================
elif page == "Experiment & Novelty":
    st.title("🧪 Free Delivery vs. Control — Decaying Novelty Effect")
    st.markdown(
        "**Randomization Check:** SRM χ² = `0.9147` (`p = 0.339`), City χ² = `2.41` (`p = 0.493`), "
        "Pre-launch orders/user `p = 0.826`. Compliance = **100%** (control ₹25, free_delivery ₹0)."
    )
    nov_df = pd.DataFrame(summary["exp"]["weekly_novelty"])
    col1, col2 = st.columns(2)
    with col1:
        fig_n = go.Figure()
        fig_n.add_trace(go.Scatter(x=nov_df["week_num"], y=nov_df["t_opu"], name="Free Delivery (₹0)", mode="lines+markers", line=dict(width=3, color=ORDERS_COLOR)))
        fig_n.add_trace(go.Scatter(x=nov_df["week_num"], y=nov_df["c_opu"], name="Control (₹25)", mode="lines+markers", line=dict(width=3, color="#64748b")))
        fig_n.update_layout(title="Weekly Night Orders per Assigned User", xaxis_title="Week", yaxis_title="Orders / Assigned User", height=360)
        st.plotly_chart(fig_n, use_container_width=True)
    with col2:
        fig_l = px.bar(
            nov_df, x="week_num", y="lift_pct",
            text=nov_df["lift_pct"].map(lambda v: f"{v:+.1f}%"),
            color=nov_df["p_value"] < 0.05,
            color_discrete_map={True: POS_COLOR, False: "#94a3b8"},
            title="Weekly Lift (%) — Grey = Not Statistically Significant",
            labels={"week_num": "Week", "lift_pct": "Lift (%)"},
        )
        fig_l.update_layout(showlegend=False, height=360)
        st.plotly_chart(fig_l, use_container_width=True)

    st.dataframe(nov_df, use_container_width=True, hide_index=True)
    st.subheader("Full Experiment Metrics (ITT & Customer-Clustered)")
    st.dataframe(pd.DataFrame(summary["exp"]["user_metrics"]), use_container_width=True, hide_index=True)


# ============================================================================
# PAGE 6: HABIT & FORECAST
# ============================================================================
elif page == "Habit & Forecast":
    st.title("📈 Habit Halo Check & 4-Week Demand Forecast")
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Bonus 1: Does Night Ordering Build a Daytime Habit?")
        halo_df = pd.DataFrame(summary["bonus_halo"]["metrics"])
        st.dataframe(halo_df[["metric", "treat_mean", "ctrl_mean", "abs_diff", "ci_lo", "ci_hi", "p_value", "sig_5pct"]], use_container_width=True, hide_index=True)
        st.info("Zero daytime habit halo: Night users placed 3.439 day orders post-launch vs 3.437 for day-only users (p = 0.96). DiD = −0.053 (p = 0.089).")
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
        fig_f.add_trace(go.Scatter(x=fc_d["date"], y=fc_d["forecast"], name="Forecast (W17–W20)", line=dict(color=ORDERS_COLOR, dash="dash", width=2.5)))
        fig_f.update_layout(title="Daily Night Orders: Actual vs Holt-Winters Forecast (MAPE = 3.12%)", height=360)
        st.plotly_chart(fig_f, use_container_width=True)


# ============================================================================
# PAGE 7: DATA QUALITY
# ============================================================================
elif page == "Data Quality":
    st.title("🧹 Data Quality Proof: UTC→IST Shift & Deduplication")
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
    fig_u.add_trace(go.Bar(x=hr_comp["hr"], y=hr_comp["ist_orders"], name="Cleaned IST", marker_color=POS_COLOR))
    fig_u.add_trace(go.Scatter(x=hr_comp["hr"], y=hr_comp["naive_orders"], name="Naive Unconverted", line=dict(color=NEG_COLOR, width=3)))
    fig_u.update_layout(title="Hourly Orders Since Launch: Fixed IST (0 orders 04–06) vs Naive (4,290 phantom orders!)", xaxis_title="Hour of Day", height=400)
    st.plotly_chart(fig_u, use_container_width=True)
    st.dataframe(pd.DataFrame(summary["m1"]["dup_breakdown"]), use_container_width=True, hide_index=True)


# ============================================================================
# PAGE 8: 12 BUSINESS QUESTIONS
# ============================================================================
elif page == "12 Questions":
    st.title("📋 The 12 Business Questions — Answer Table")
    with open(os.path.join(ROOT, "sql", "02_questions_12.sql")) as f:
        sql_raw = f.read()
    q_blocks = [
        ("Q1", "Delivered orders after cleaning (all 16 weeks)", "316,981"),
        ("Q2", "Net GMV by city since launch (ranked)", "1. Bengaluru ₹3.21 Cr | 2. Mumbai ₹2.92 Cr | 3. Gurugram ₹1.70 Cr | 4. Hyderabad ₹1.68 Cr"),
        ("Q3", "Share of orders since launch that are night (%)", "16.89% (29,343 / 173,726)"),
        ("Q4", "Average order value (GMV) since launch", "Night: ₹475.08 | Day: ₹575.30"),
        ("Q5", "On-time % since launch", "Night: 80.31% (15-min SLA) | Day: 66.58% (10-min SLA)"),
        ("Q6", "Contribution margin / order since launch", "Night: −₹21.52 | Day: +₹97.17"),
        ("Q7", "City with most negative night CM / order", "Hyderabad (−₹52.14 / night order; Gurugram −₹50.65)"),
        ("Q8", "Night repeat rate (2+ night orders)", "85.72% (7,687 / 8,968 night buyers)"),
        ("Q9", "Refund rate (refunded GMV / GMV) since launch", "Night: 2.72% | Day: 1.81%"),
        ("Q10", "Duplicate order rows removed", "3,702 total (1,133 exact + 2,569 variant; 3,685 non-test)"),
        ("Q11", "Raw rows stamped in UTC", "102,224 (30.04% of raw rows)"),
        ("Q12", "Night orders / assigned user & lift", "Free: 0.7467 | Control: 0.6501 | Lift: +14.85% (95% CI: +10.1% to +19.8%; W16: −0.03%)"),
    ]
    st.dataframe(pd.DataFrame(q_blocks, columns=["#", "Question", "Answer"]), use_container_width=True, hide_index=True)
    with st.expander("View Full SQL Queries (02_questions_12.sql)"):
        st.code(sql_raw, language="sql")


# ============================================================================
# PAGE 9: ASK THE DATA (CHAT)
# ============================================================================
elif page == "Ask the Data":
    st.title("💬 Bonus 3: Ask the Data (Live DuckDB NL→SQL)")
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
