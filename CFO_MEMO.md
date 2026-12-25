# MEMO — Zippto Night Owl: Decision & Capital Allocation

**To:** Chief Financial Officer  
**From:** Data Analytics  
**Date:** 25 December 2026  
**Subject:** End Free Night Delivery Immediately; Keep Bengaluru & Mumbai, Restructure Gurugram & Hyderabad (**+₹50.9 lakh/yr P&L swing**)

---

## Decision

**Do NOT shut down Night Owl — and do NOT expand or subsidize it.** Execute a **two-part reset** starting Week 17:

1. **End the free-delivery subsidy immediately** across all 4 cities and revert 100% of users to the **₹25 night delivery fee** (saves **₹23.8 lakh/yr** at Week 16 run rate).
2. **Keep night operations live in Bengaluru and Mumbai** (8 stores, both profitable at ₹25 fee) and **pause or consolidate Gurugram and Hyderabad from 4 night stores to 2 hubs each** (incremental swing to **+₹9.0L–₹9.5L/yr**, up from **−₹41.8L/yr** today).

---

## Three Pieces of Evidence

### 1. Both the CFO and Growth are partially wrong — the problem is fixed store density, not variable economics
* Overall, Night Owl lost **₹6.32 lakh** over 8 weeks (**−₹21.52/order** across 29,343 delivered orders), vs **+₹97.17/order** during the day.
* **However, every single night order generates +₹48.71 in variable contribution margin** (₹113.71 net revenue − ₹58.00 rider − ₹7.00 packaging) — and **+₹61.99/order under ₹25 control pricing**!
* Losses come purely from spreading **₹2,300/store-night** in fixed store costs across too few orders in smaller cities. At ₹25 fee, breakeven is **37.1 orders/store-night**:
  * **Bengaluru (W16: 43.7/sn)** and **Mumbai (W16: 39.7/sn)** are **margin-positive** at ₹25 fee (**+₹9.20/order** and **+₹3.97/order**).
  * **Gurugram (W16: 22.1/sn)** and **Hyderabad (W16: 20.9/sn)** fall **40%+ below breakeven**, generating **84% of all night losses** (−₹5.29L of −₹6.32L).

### 2. Free night delivery's "+14.85% lift" is 100% a decaying novelty effect — and destroyed ₹2.63L of margin
* The experiment was cleanly randomized (SRM `p = 0.339`, city balance `p = 0.493`, 100% compliance).
* Headline 8-week lift (`0.7467 vs 0.6501` night orders/user, **+14.85%**, 95% CI `[+10.1%, +19.8%]`) masks total decay: **W9: +36.6%** → **W10: +27.2%** → **W11–14: +10–14%** → **W15: +7.5% (`p = 0.062`)** → **W16: −0.03% (`p = 0.994`)**.
* Free delivery waived **₹393,850** in delivery fees and reduced variable CM by **−₹263,248** vs scaled control (**−₹12.48/user**, `p < 1e-47`). Even in Week 9 at peak lift, it lost **−₹0.77/user/week**; by Week 16 it lost **−₹2.17/user/week (−40.9%)**.

### 3. There is zero daytime "habit building" halo
* Night buyers (`n = 8,968`) placed **3.439 day orders** post-launch vs **3.437** for day-only users (`p = 0.960`).
* Difference-in-Differences (post minus pre-launch day orders) is **−0.053 orders (`p = 0.089`)**, and free delivery caused zero significant daytime spillover (`p = 0.275`). Growth's habit thesis is **not supported by data** — and our 4-week Holt-Winters forecast (`MAPE 3.12%`) projects **flat-to-slightly-declining volume (~3,540 orders/week)**, meaning waiting for organic scale will not rescue Gurugram or Hyderabad.

---

## Steady-State Scenario P&L (Week 16 Run Rate)

| Scenario | Weekly CM (₹) | Annualized CM | Swing vs Status Quo |
|---|---:|---:|---:|
| Status Quo (50% free delivery, 16 stores) | −₹80,420 | **−₹41.8L/yr** | — |
| End Free Delivery only (₹25 fee, 16 stores) | −₹34,676 | **−₹18.0L/yr** | +₹23.8L/yr |
| **₹25 Fee + Keep BLR & MUM only (8 stores)** | **+₹17,386** | **+₹9.0L/yr** | **+₹50.9L/yr** |
| **₹25 Fee + BLR/MUM (8) + GUR/HYD 2 hubs each (85% ret.)** | **+₹18,213** | **+₹9.5L/yr** | **+₹51.3L/yr** |
| ₹25 Fee + BLR/MUM (8) + GUR/HYD 2 hubs each (70% ret.) | +₹6,703 | +₹3.5L/yr | +₹45.3L/yr |
| Full Shutdown (0 night stores) | ₹0 | ₹0.0L/yr | +₹41.8L/yr |

---

## Key Risks & Guardrails

1. **Demand retention risk in 2-hub consolidation (GUR/HYD):** Longer delivery radii could push retention below **73%** and turn consolidated hubs unprofitable. **Mitigation:** Pilot 4→2 hub consolidation in Gurugram & Hyderabad for 4 weeks with a hard stop-loss: **pause any hub <37 orders/store-night or on-time <75%**.
2. **Quality & refund leakage at night:** Night refund rate is **1.5× day** (`2.72% vs 1.81%` of GMV) and cancellation rate is **1.6× day** (`4.10% vs 2.49%`). At 22% refund cost adjustment, CM drops another ~₹2.84/order — fixing night picking/availability adds upside to BLR/MUM margins.
3. **Fee removal churn:** Removing ₹0 delivery for the treatment arm could cause a brief dip below W16 parity if users habituated to free delivery churn. **Mitigation:** Monitor BLR/MUM weekly orders/store-night for 4 weeks post-sunset against the **37.1 breakeven floor**; do **not** re-introduce blanket free delivery (targeted minimum-basket waivers ≥₹650 can be tested later only if margin-accretive).
