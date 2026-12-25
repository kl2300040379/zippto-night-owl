# Zippto Night Owl — Analytics, Unit Economics & Experiment Report

**Prepared for:** Zippto Leadership (CFO & Growth)  
**Dataset:** `zippto_night_owl_v1.1.zip` (16 weeks: 3 Aug – 22 Nov 2026; Launch Week 9: 28 Sep 2026, 00:00 IST)  
**Engine:** DuckDB SQL (`sql/01_clean_pipeline.sql`, `sql/02_questions_12.sql`) + Python (`analysis_deep.py`)

---

## Executive Summary

Zippto launched midnight-to-4 AM delivery (00:00–04:00 IST) across 4 cities (16 night-enabled stores) on 28 September 2026, waiving the ₹25 delivery fee for a random half of its 42,000 users. **The CFO is right on today's blended P&L** — Night Owl lost **₹6.32 lakh** (**−₹21.52/order**) over 8 weeks — **but wrong to blame the night product universally.** Variable economics are healthy (**+₹48.71/order blended**, **+₹61.99/order at ₹25 fee**). Losses are driven by **two solvable problems**: (1) **Gurugram & Hyderabad** sit ~40% below fixed-cost store breakeven (causing 84% of losses), and (2) **free night delivery's +14.85% lift was purely a decaying novelty effect** that hit **−0.03% (`p = 0.994`) by Week 16** while destroying **₹2.63 lakh** in variable margin. Growth's daytime habit claim is **not supported** (`DiD = −0.053 day orders, p = 0.089`).

**Recommendation:** End free night delivery immediately; keep **Bengaluru & Mumbai** at ₹25 fee; pause or consolidate **Gurugram & Hyderabad** (4→2 hubs). Net swing from status quo: **+₹50.9 lakh/yr** (**−₹41.8L/yr → +₹9.0L to +₹9.5L/yr**).

---

## M1. Data Quality Audit & Cleaning Pipeline

Every raw table (`orders.csv`: 340,249 rows; `customers.csv`: 42,000; `stores.csv`: 28; `riders.csv`: 240; `experiment_assignment.csv`: 42,000) was audited in DuckDB and reconciled end-to-end.

| Issue | Raw Rows Affected | Detection | Fix | Impact If Missed |
|---|---:|---|---|---|
| **Duplicate order rows** | **3,702** excess rows (3,685 non-test) | `COUNT(*) - COUNT(DISTINCT order_id)` | Deduplicate on `order_id`, preferring `app`/IST + canonical city | Naive `SELECT DISTINCT *` catches only **1,133** exact dupes, silently leaving **2,569** variant dupes (1,022 city-variant, 775 UTC/IST-variant, 772 both) |
| **UTC / IST mixed timestamps** | **102,224** raw rows (**30.04%**) | `source_system = 'legacy_pos'` or trailing `'Z'` | Parse UTC and add `+05:30` (`INTERVAL 330 MINUTE`) | **8,769 true night orders** shift out of 00:00–04:00; **4,290 phantom orders** appear in closed hours 04:00–06:00 IST |
| **City spelling variants** | **102,359** raw rows (13 raw strings → 4 cities) | `GROUP BY city` | Trim + lowercase map (`BLR`/`Bangalore`/`bengaluru ` → Bengaluru; `Bombay`/`mumbai` → Mumbai; `Gurgaon`/`gurugram` → Gurugram; `Hyd`/`hyderabad ` → Hyderabad) | Splits city GMV/orders across 3–4 buckets per city |
| **Refund negative rows (`-R`)** | **10,005** unique rows (10,128 raw) | `status = 'REFUNDED'`, negative `gmv` | Strip `-R` suffix (`replace(order_id,'-R','')`) and `LEFT JOIN` to parent `DELIVERED` order (**100.0% match rate**) | Direct `order_id` equality join matches **0** rows! Using refund timestamp (+6h) misclassifies **1,357** night refunds as daytime |
| **Internal test orders** | **917** raw (**900** deduped) | `is_test = TRUE` (`T0...` / `C_TEST...`) | Exclude post-deduplication | Pollutes order counts and breaks `customers.csv` join |
| **Cancelled orders** | **8,661** unique non-test | `status = 'CANCELLED'`, null `delivered_minutes` | Exclude from delivered KPIs; keep separately for audit | Inflates order counts / biases AOV & SLA |

### Row Reconciliation Funnel
* Raw `orders.csv`: **340,249**
* After deduplicating on `order_id` (`−3,702` duplicates): **336,547**
* After removing internal test rows (`−900` unique test rows): **335,647**
  * `DELIVERED`: **316,981** (16 weeks total; **173,726** since launch = **29,343** Night + **144,383** Day)
  * `REFUNDED` (`-R` rows linked to delivered): **10,005**
  * `CANCELLED`: **8,661**
* Post-cleaning referential integrity: **0** zero-GMV rows, **0** null `delivered_minutes` on delivered orders, **0** orphan customers/stores/riders/experiment assignments, **0** pre-launch night orders, **0** night orders at non-night-enabled stores, **0** store-night rows with zero orders (896 store-nights = 16 stores × 56 nights, min 10, max 66 orders).

![UTC to IST Fix Proof](figures/fig1_utc_ist.png)

---

## M2. Unit Economics (Post-Launch: W9–W16)

Cost formula from `cost_sheet.json` & `cost_rider_by_hour.csv`:
$$\text{Net Revenue} = 0.22 \times (\text{GMV} - \text{Discount}) + \text{Delivery Fee}$$
$$\text{Contribution Margin} = \text{Net Revenue} - \text{Rider Cost} - \text{Packaging (₹7)} - \text{Night Store Cost (₹2,300/store-night)}$$

### By Hour Band (Since Launch)

| Hour Band (IST) | Orders | Share | Avg GMV | Avg Disc | Delivery Fee | Net Rev | Rider | Pack | **Var CM** | Store Cost/Ord | **CM / Order (Spec)** | CM (22% Ref Adj) | On-Time % | Refund % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Night (00–04)** | **29,343** | **16.89%** | ₹475.08 | ₹10.84 | ₹11.58 | ₹113.71 | ₹58.00 | ₹7.00 | **+₹48.71** | ₹70.23 | **−₹21.52** | −₹24.36 | 80.31% | 2.72% |
| Morning (06–12) | 30,545 | 17.58% | ₹573.51 | ₹11.63 | ₹15.00 | ₹138.61 | ₹34.00 | ₹7.00 | +₹97.61 | ₹0.00 | **+₹97.61** | +₹95.25 | 66.46% | 1.88% |
| Afternoon (12–18) | 49,634 | 28.57% | ₹577.25 | ₹11.72 | ₹15.00 | ₹139.42 | ₹34.00 | ₹7.00 | +₹98.42 | ₹0.00 | **+₹98.42** | +₹96.14 | 66.91% | 1.79% |
| Evening Peak (18–22) | 49,548 | 28.52% | ₹574.40 | ₹11.78 | ₹15.00 | ₹138.77 | ₹34.00 | ₹7.00 | +₹97.77 | ₹0.00 | **+₹97.77** | +₹95.53 | 66.11% | 1.78% |
| Late Night (22–24) | 14,656 | 8.44% | ₹575.48 | ₹11.74 | ₹15.00 | ₹139.02 | ₹42.00 | ₹7.00 | +₹90.02 | ₹0.00 | **+₹90.02** | +₹87.68 | 67.34% | 1.85% |

*(Note: Total Day CM/order = **+₹97.17**; Night = **−₹21.52** per spec, **−₹24.36** subtracting 22% of refunds, **−₹34.44** if 100% of refunded GMV were treated as COGS loss.)*

### Night Economics & Breakeven by City

| City | Night Orders | Orders / Store-Night | Var CM (Blend) | **CM/Ord (Blend)** | Total Night CM | Var CM (₹25 Ctrl) | Breakeven (₹25 Ctrl) | **W16 Implied CM @ ₹25** |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Bengaluru** | 10,070 | **45.0** | +₹49.39 | **−₹1.77** | −₹17,816 | +₹61.83 | 37.2 / sn | **+₹9.20 / ord** ✅ |
| **Mumbai** | 8,973 | **40.1** | +₹48.01 | **−₹9.41** | −₹84,422 | +₹61.93 | 37.1 / sn | **+₹3.97 / ord** ✅ |
| **Gurugram** | 5,239 | **23.4** | +₹47.68 | **−₹50.65** | −₹265,380 | +₹61.08 | 37.7 / sn | **−₹41.43 / ord** ❌ |
| **Hyderabad** | 5,061 | **22.6** | +₹49.65 | **−₹52.14** | −₹263,896 | +₹63.28 | 36.4 / sn | **−₹45.16 / ord** ❌ |

* **Store-level highlight:** `SBEN01` (Bengaluru) is **already profitable even under blended 50% free delivery** (+₹0.25/order, 46.2 orders/sn). All 4 Bengaluru and 4 Mumbai stores clear breakeven at ₹25 fee in Week 16.
* **Promo drag:** `NIGHT15` (5,317 night orders, avg discount ₹59.82) cuts variable CM from **₹51.21 → ₹37.41** (−₹13.80/order).
* **Are night orders margin-positive?** **No overall** (−₹21.52/order, −₹6.32L), **YES in Bengaluru & Mumbai once free delivery ends.**

![Night Unit Economics & Breakeven Curve](figures/fig2_unit_econ.png)

---

## M3. The 12 Business Questions (Answer Table)

Full reproducible SQL is in [`sql/02_questions_12.sql`](sql/02_questions_12.sql).

| # | Question | Answer | Key SQL Pattern |
|---:|---|---|---|
| **1** | Delivered orders after cleaning (all 16 weeks) | **316,981** | `SELECT COUNT(*) FROM clean_delivered_orders;` |
| **2** | Net GMV (GMV − refunds) by city since launch, ranked | **1. Bengaluru ₹3,21,23,771.74** · **2. Mumbai ₹2,91,64,027.49** · **3. Gurugram ₹1,70,17,372.66** · **4. Hyderabad ₹1,68,15,852.52** | `SUM(gmv - refund_gmv) ... WHERE is_since_launch GROUP BY city ORDER BY 5 DESC` |
| **3** | Share of orders since launch that are night (%) | **16.89%** (`29,343 / 173,726`) | `100.0 * SUM(CASE WHEN is_night THEN 1 ELSE 0 END) / COUNT(*)` |
| **4** | Average order value (GMV) of night and day orders since launch | **Night: ₹475.08** · **Day: ₹575.30** | `AVG(gmv) ... WHERE is_since_launch GROUP BY is_night` |
| **5** | On-time % (`delivered <= promised`) since launch | **Night: 80.31%** (15-min SLA, avg 12.51m) · **Day: 66.58%** (10-min SLA, avg 9.12m) | `100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END)` |
| **6** | Contribution margin / order since launch (incl. store-nights) | **Night: −₹21.52** · **Day: +₹97.17** *(22% ref adj: −₹24.36 / +₹94.88)* | `AVG(net_revenue_pre_refund - rider_cost - packaging_cost) - total_store_cost/COUNT(*)` |
| **7** | City with most negative CM per night order | **Hyderabad (−₹52.14 / night order)** *(Gurugram close 2nd: −₹50.65)* | `GROUP BY city` with city-level `night_store_nights` cost allocation |
| **8** | Night repeat rate (2+ night orders since launch) | **85.72%** (`7,687 / 8,968` night buyers) | `WITH cust_night AS (SELECT customer_id, COUNT(*) n ...)` |
| **9** | Refund rate (refunded GMV % of GMV) since launch | **Night: 2.72%** (`₹3,78,998 / ₹1,39,40,154`) · **Day: 1.81%** (`₹15,03,783 / ₹8,30,63,651`) | `100.0 * SUM(refund_gmv) / SUM(gmv)` |
| **10** | Duplicate order rows removed | **3,702 total** *(1,133 exact + 2,569 variant; 3,685 non-test if test filtered first)* | `COUNT(*) - COUNT(DISTINCT order_id)` on `raw_orders` |
| **11** | Raw rows with timestamps stamped in UTC | **102,224** (`30.04%` of raw rows; all `legacy_pos` / trailing `'Z'`) | `WHERE source_system = 'legacy_pos' OR created_at LIKE '%Z'` |
| **12** | Experiment: night orders/user (free vs control) & % lift | **Free: 0.7467** · **Control: 0.6501** · **Lift: +14.85%** *(95% CI: +10.12% to +19.83%; W16 steady-state: −0.03%)* | `dim_experiment LEFT JOIN clean_delivered_orders` |

---

## M4. Experiment Readout: Free Delivery vs. Control

### Randomization & Integrity Checks
* **SRM Check:** `21,098` free delivery (`50.23%`) vs `20,902` control (`49.77%`), χ² = `0.9147`, **`p = 0.3389` (PASS)**.
* **City Balance:** χ² = `2.4062`, **`p = 0.4925` (PASS)**.
* **Pre-Launch Balance:** Orders/user (`3.408 vs 3.414`, `p = 0.826`), GMV/user (`p = 0.534`), var CM/user (`p = 0.484`).
* **Minor Tenure Imbalance (checked):** `253.6 vs 256.6` days (`−2.95d`, `p = 0.0088`). `corr(tenure, night_orders) = 0.0077`; OLS controlling for `tenure + pre_orders + city` returns **`+0.09683` (`p = 1.50e-10`)**, identical to unadjusted ITT (`+0.09658`).
* **Compliance:** **100%** — all 15,754 free-delivery night orders paid ₹0; all 13,589 control night orders paid ₹25.

### Primary & Secondary Outcomes (8 Weeks Pooled)

| Metric | Free Delivery (₹0) | Control (₹25) | Diff | 95% CI | Rel Lift | p-value |
|---|---:|---:|---:|---|---:|---:|
| Night conversion rate (%) | 21.53% | 21.18% | +0.35 pp | [−0.43, +1.14] | +1.67% | 0.377 (NS) |
| **Night orders / assigned user** | **0.7467** | **0.6501** | **+0.0966** | **[+0.067, +0.126]** | **+14.85%** | **1.66e-10** |
| Night orders / night buyer | 3.4685 | 3.0703 | +0.3982 | [+0.329, +0.467] | +12.97% | 2.17e-29 |
| Night repeat rate (% of buyers) | 88.11% | 83.26% | +4.85 pp | [+3.41, +6.30] | +5.83% | 5.34e-11 |
| Night AOV (clustered SE) | ₹475.54 | ₹474.54 | +₹0.99 | [−₹4.21, +₹6.19] | +0.21% | 0.708 (NS) |
| Night refund order rate (clustered) | 4.68% | 4.56% | +0.13 pp | [−0.35, +0.61] | +2.84% | 0.596 (NS) |
| Night on-time % (clustered) | 80.36% | 80.26% | +0.10 pp | [−0.81, +1.02] | +0.13% | 0.823 (NS) |
| **Night var CM / user (₹)** | **₹27.82** | **₹40.30** | **−₹12.48** | **[−₹14.16, −₹10.80]** | **−30.96%** | **5.50e-48** |
| **Night var CM / order (clustered)** | **₹37.26** | **₹61.99** | **−₹24.73** | **[−₹25.87, −₹23.59]** | **−39.89%** | **<1e-99** |
| Total post orders / user (D+N) | 4.2006 | 4.0714 | +0.1292 | [+0.064, +0.195] | +3.17% | 0.0001 |
| **Total post var CM / user (D+N)** | **₹364.37** | **₹371.84** | **−₹7.47** | **[−₹13.77, −₹1.16]** | **−2.01%** | **0.0204** |

*CUPED check (`pre_orders` covariate): θ = 0.0042, variance reduction = 0.01% (night demand is orthogonal to day frequency), lift unchanged at +14.86% (`p = 1.64e-10`).*

### Novelty Effect Check — The Smoking Gun

| Week | Free OPU | Control OPU | Lift % | p-value | Free CM/User | Ctrl CM/User | CM Diff/User |
|---:|---:|---:|---:|---:|---:|---:|---:|
| W9 | 0.1084 | 0.0794 | **+36.57%** | <0.0001 | ₹3.97 | ₹4.74 | **−₹0.77** |
| W10 | 0.1003 | 0.0789 | **+27.19%** | <0.0001 | ₹3.84 | ₹5.01 | **−₹1.18** |
| W11 | 0.0954 | 0.0851 | +12.05% | 0.0023 | ₹3.51 | ₹5.26 | **−₹1.76** |
| W12 | 0.0904 | 0.0790 | +14.42% | 0.0004 | ₹3.37 | ₹4.87 | **−₹1.50** |
| W13 | 0.0883 | 0.0801 | +10.19% | 0.0112 | ₹3.31 | ₹4.96 | **−₹1.65** |
| W14 | 0.0917 | 0.0815 | +12.51% | 0.0017 | ₹3.47 | ₹5.10 | **−₹1.63** |
| W15 | 0.0880 | 0.0819 | +7.47% | 0.0620 (NS) | ₹3.22 | ₹5.05 | **−₹1.83** |
| **W16** | **0.0842** | **0.0843** | **−0.03%** | **0.9940 (NS)** | ₹3.14 | ₹5.31 | **−₹2.17** |

![Experiment Novelty Effect Decay](figures/fig3_novelty.png)

### Could the Experiment Result Be Wrong?
* **Interference / SUTVA:** Minor potential rider-pool congestion inside the same city/store, though on-time % was identical (`80.36% vs 80.26%`, `p = 0.823`), suggesting negligible crowding.
* **Statistical Power on Conversion:** Conversion lift was `+0.35 pp` (95% CI `[−0.43, +1.14]`). Even the upper CI bound (+1.14 pp) cannot offset −₹25/order on repeat buyers.
* **Long-Term Retention:** A 4-week post-sunset holdout is recommended to confirm zero lagged churn when removing ₹0 delivery from the treatment arm.

---

## M7. AI Judgment: Where AI Helped, Verification & Concrete Mistakes Caught

**1. Where AI helped:** Rapidly scaffolding DuckDB SQL pipelines, vectorized statistical tests (cluster-robust OLS, CUPED, bootstrap CI, Holt-Winters backtest), SVG/Plotly dashboard code, and structured report drafting.

**2. How I verified every result:**

- Cross-checked row counts at every funnel stage (`340,249 → 336,547 → 335,647 → 316,981`), orphan IDs = 0, and a **physical business invariant**: after UTC→IST conversion, closed hours `04:00–06:00` dropped from **4,290 orders → exactly 0**!
- Re-ran `night_orders_per_user` lift via DuckDB SQL, Welch t-test, OLS with covariates, CUPED, and 5,000-draw bootstrap (all converged on `+14.85%`).

**3. Concrete errors caught (including in this session):**

- **Runtime state bug caught:** In `analysis_deep.py`, `t_df`/`c_df` were sliced *before* computing `user_df['day_delta']`, raising a `KeyError` on the spillover DiD check — caught and fixed immediately by re-slicing after feature creation.
- **SQL comment parsing trap:** Semicolons inside the header comment of `02_questions_12.sql` broke naive `;`-splitting during execution — fixed and re-verified all 12 queries.
- **Critical analytical traps avoided (where naive AI queries give wrong answers):**
  - `SELECT DISTINCT *` misses **2,569** duplicate orders differing in city spelling or UTC/IST format.
  - Direct `a.order_id = b.order_id` refund join matches **0** rows (must strip `-R` suffix), and grouping refunds by refund `created_at` misclassifies **1,357** night refunds as daytime (+6h lag).
  - Stopping at the pooled 8-week A/B lift (**+14.85%, `p < 1e-10`**) without checking weekly cohorts would recommend burning **₹24 lakh/yr** on a novelty effect that completely vanished by Week 16 (**−0.03%, `p = 0.994`**)!

---

## Bonus Analyses

### Bonus 1: Do Night Users Order More During the Day? (Zero Halo)

- **Naive post-launch day orders:** Night users `3.439` vs day-only `3.437` (`+0.002`, `p = 0.960`).
- **Difference-in-Differences (POST − PRE day orders):** Night users `−0.015` vs day-only `+0.038` (**DiD = −0.053, `p = 0.089`**).
- **Stratified by pre-launch activity:** Regression to the mean appears identically across *both* groups inside every bucket (`0`, `1–2`, `3–4`, `5–6`, `7+`). **Conclusion: Night delivery does NOT build a daytime habit.**

### Bonus 2: 4-Week Night Demand Forecast (Weeks 17–20)

Holt-Winters damped additive trend + 7-day seasonality trained on Weeks 9–14 and backtested on Weeks 15–16 achieved **MAPE = 3.12% (RMSE = 20.3 orders/day)**. Full-history forecast (23 Nov – 20 Dec 2026):

- **W17:** `3,544` (95% PI `[3,427, 3,660]`) · **W18:** `3,540` · **W19:** `3,538` · **W20:** `3,536`
- **By city (W17):** Bengaluru `1,192` (42.6/sn), Mumbai `1,101` (39.3/sn), Gurugram `633` (22.6/sn), Hyderabad `600` (21.4/sn).
- **Strategic takeaway:** Flat-to-slightly-declining trend (`−7.3 orders/day-week`). Organic growth will **not** lift Gurugram or Hyderabad to breakeven.

![4-Week Night Demand Forecast](figures/fig4_forecast.png)

### Bonus 3: Interactive "Ask the Data" Chat
Implemented in **both** the live DuckDB-backed Streamlit app (`dashboard/app.py`, Tab 6) and the standalone interactive HTML dashboard (`zippto_night_owl_dashboard.html`, "Ask the Data" tab) with instant NL→SQL generation and verified answers.
