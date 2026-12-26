import json
import streamlit as st
import streamlit.components.v1 as components


SCOOTER_SVG_INNER = """
  <circle cx="8" cy="20" r="3.6" fill="none" stroke="CURRENT" stroke-width="2"/>
  <circle cx="24" cy="20" r="3.6" fill="none" stroke="CURRENT" stroke-width="2"/>
  <path d="M8 20 L14 20 L17 13 L23 13 L24 20" fill="none" stroke="CURRENT" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M17 13 L15 9 L19 9" fill="none" stroke="CURRENT" stroke-width="1.8" stroke-linecap="round"/>
  <rect x="4" y="9" width="7.5" height="6.5" rx="1.4" fill="CURRENT" opacity="0.95"/>
  <circle cx="15.5" cy="5.5" r="2.6" fill="CURRENT"/>
  <path d="M13 13 L15.5 8.5 L19.5 11.5" fill="none" stroke="CURRENT" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M22.5 13 L21.5 9.5 L24 9.5" fill="none" stroke="CURRENT" stroke-width="1.7" stroke-linecap="round"/>
"""


def inject_background_rider():
    """Inject a subtle continuous animated delivery rider cruising across the background."""
    rider_svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 26" width="58" height="47">{SCOOTER_SVG_INNER.replace('CURRENT', '#2563eb')}</svg>"""
    rider_svg_2 = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 26" width="44" height="36">{SCOOTER_SVG_INNER.replace('CURRENT', '#f59e0b')}</svg>"""

    st.markdown(
        f"""
        <style>
        .stApp {{
            background: linear-gradient(180deg, rgba(248,250,252,1) 0%, rgba(241,245,249,0.96) 100%);
        }}
        .block-container {{
            position: relative;
            z-index: 2;
        }}
        .zippto-bg-lane {{
            position: fixed;
            left: 0;
            right: 0;
            bottom: 0;
            height: 76px;
            pointer-events: none;
            z-index: 1;
            overflow: hidden;
            background: linear-gradient(180deg, rgba(255,255,255,0) 0%, rgba(226,232,240,0.28) 55%, rgba(203,213,225,0.42) 100%);
        }}
        .zippto-bg-road-line {{
            position: absolute;
            left: 0;
            right: 0;
            bottom: 14px;
            height: 2px;
            background: repeating-linear-gradient(
                90deg,
                rgba(100,116,139,0.28) 0px,
                rgba(100,116,139,0.28) 28px,
                transparent 28px,
                transparent 56px
            );
            animation: zipptoRoadScroll 2.2s linear infinite;
        }}
        .zippto-bg-rider-1 {{
            position: absolute;
            bottom: 14px;
            opacity: 0.24;
            animation: zipptoRideAcross 13s linear infinite, zipptoBounce 0.45s ease-in-out infinite alternate;
            filter: drop-shadow(0 2px 4px rgba(37,99,235,0.2));
        }}
        .zippto-bg-rider-2 {{
            position: absolute;
            bottom: 20px;
            opacity: 0.16;
            animation: zipptoRideAcross 19s linear -8s infinite, zipptoBounce 0.55s ease-in-out infinite alternate;
        }}
        .zippto-bg-speedlines {{
            position: absolute;
            top: 14px;
            left: -18px;
            width: 16px;
            height: 2px;
            background: rgba(37,99,235,0.55);
            border-radius: 2px;
            box-shadow: 0 6px 0 rgba(37,99,235,0.35), -4px 12px 0 rgba(37,99,235,0.25);
        }}
        @keyframes zipptoRideAcross {{
            0% {{ transform: translateX(-90px); }}
            100% {{ transform: translateX(calc(100vw + 90px)); }}
        }}
        @keyframes zipptoRoadScroll {{
            0% {{ transform: translateX(0px); }}
            100% {{ transform: translateX(-56px); }}
        }}
        @keyframes zipptoBounce {{
            0% {{ margin-bottom: 0px; }}
            100% {{ margin-bottom: 2px; }}
        }}
        </style>
        <div class="zippto-bg-lane" aria-hidden="true">
            <div class="zippto-bg-road-line"></div>
            <div class="zippto-bg-rider-1">
                <div class="zippto-bg-speedlines"></div>
                {rider_svg}
            </div>
            <div class="zippto-bg-rider-2">
                {rider_svg_2}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_delivery_trend_chart(df, x_col: str, y_col: str, gmv_col: str, title: str, height: int = 330):
    """
    Render an interactive animated SVG graph where delivery riders cruise directly along the
    data curve:
      - Increasing segments -> green trend + 2-3 riders riding uphill (more riders as growth climbs)
      - Decreasing segments -> red trend + 1 rider riding downhill
      - Flat segments       -> 1 steady rider cruising straight
    """
    if df is None or len(df) < 2:
        return

    points = []
    for _, row in df.iterrows():
        points.append({
            "label": str(row[x_col]),
            "orders": float(row[y_col]),
            "gmv_l": float(row[gmv_col]) / 1e5,
        })

    data_json = json.dumps(points)
    html_code = f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <style>
        * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
        body {{ margin: 0; padding: 0; background: transparent; color: #0f172a; }}
        .card {{
          background: rgba(255, 255, 255, 0.94);
          border: 1px solid #e2e8f0;
          border-radius: 12px;
          padding: 12px 14px 10px 14px;
          box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
        }}
        .hdr {{
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          margin-bottom: 6px;
        }}
        .title {{ font-size: 14px; font-weight: 700; color: #0f172a; }}
        .status {{
          display: inline-flex;
          align-items: center;
          gap: 6px;
          font-size: 12px;
          font-weight: 600;
          padding: 3px 10px;
          border-radius: 999px;
          background: #eff6ff;
          color: #1d4ed8;
          border: 1px solid #bfdbfe;
          font-variant-numeric: tabular-nums;
        }}
        .status.up {{ background: #dcfce7; color: #15803d; border-color: #86efac; }}
        .status.down {{ background: #fee2e2; color: #b91c1c; border-color: #fca5a5; }}
        .legend {{
          display: flex;
          flex-wrap: wrap;
          gap: 14px;
          font-size: 11px;
          color: #475569;
          margin-top: 4px;
          justify-content: center;
        }}
        .dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }}
        svg {{ width: 100%; height: auto; display: block; overflow: visible; }}
      </style>
    </head>
    <body>
      <div class="card">
        <div class="hdr">
          <div class="title">{title}</div>
          <div id="liveBadge" class="status">🛵 Riding along trend…</div>
        </div>
        <svg id="chartSvg" viewBox="0 0 820 228"></svg>
        <div class="legend">
          <span><span class="dot" style="background:#16a34a"></span>Increasing segment: <strong>2–3 riders climbing uphill ↗</strong></span>
          <span><span class="dot" style="background:#dc2626"></span>Decreasing segment: <strong>1 rider descending downhill ↘</strong></span>
          <span><span class="dot" style="background:#2563eb;opacity:0.25"></span>Overall Orders (bars)</span>
          <span><span class="dot" style="background:#f59e0b"></span>Net GMV (₹ Lakhs)</span>
        </div>
      </div>

      <script>
        const PTS = {data_json};
        const svg = document.getElementById('chartSvg');
        const badge = document.getElementById('liveBadge');
        const NS = 'http://www.w3.org/2000/svg';

        function el(tag, attrs = {{}}, parent = svg) {{
          const node = document.createElementNS(NS, tag);
          for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
          parent.appendChild(node);
          return node;
        }}

        function riderIcon(parent, color, scale = 1.0) {{
          const g = el('g', {{ transform: `scale(${{scale}})` }}, parent);
          el('circle', {{ cx: -10, cy: -3, r: 3.4, fill: 'none', stroke: color, 'stroke-width': 2 }}, g);
          el('circle', {{ cx: 7, cy: -3, r: 3.4, fill: 'none', stroke: color, 'stroke-width': 2 }}, g);
          el('path', {{ d: 'M-10 -3 L-4 -3 L-1 -10 L6 -10 L7 -3', fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }}, g);
          el('rect', {{ x: -14, y: -15, width: 7.5, height: 6.5, rx: 1.5, fill: color }}, g);
          el('circle', {{ cx: -2, cy: -18, r: 2.5, fill: color }}, g);
          el('path', {{ d: 'M-5 -10 L-2 -15 L2 -12', fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linecap': 'round' }}, g);
          el('path', {{ d: 'M5.5 -10 L4.5 -14 L7.5 -14', fill: 'none', stroke: color, 'stroke-width': 1.7, 'stroke-linecap': 'round' }}, g);
          return g;
        }}

        const W = 820, H = 228, padL = 56, padR = 54, padT = 32, padB = 42;
        const iw = W - padL - padR, ih = H - padT - padB;
        const n = PTS.length;
        const orders = PTS.map(p => p.orders);
        const minO = Math.min(...orders), maxO = Math.max(...orders);
        const spanO = (maxO - minO) || 1;
        // Add generous vertical headroom so riders clearly climb uphill & ride downhill
        const yMin = Math.max(0, minO - spanO * 0.45);
        const yMax = maxO + spanO * 0.42;

        const xAt = (i) => padL + (n === 1 ? iw / 2 : (i / (n - 1)) * iw);
        const yAt = (v) => padT + ih - ((v - yMin) / (yMax - yMin || 1)) * ih;

        // Horizontal gridlines
        for (let k = 0; k <= 3; k++) {{
          const val = yMin + (k / 3) * (yMax - yMin);
          const yy = yAt(val);
          el('line', {{ x1: padL - 12, x2: W - padR + 12, y1: yy, y2: yy, stroke: '#e2e8f0', 'stroke-dasharray': '3,3' }});
          const t = el('text', {{ x: padL - 18, y: yy + 4, 'text-anchor': 'end', 'font-size': 10.5, fill: '#64748b' }});
          t.textContent = Math.round(val).toLocaleString('en-IN');
        }}

        // Faint bars for Overall Orders
        const bw = Math.min(48, Math.max(18, iw / n * 0.56));
        PTS.forEach((p, i) => {{
          const cx = xAt(i), yy = yAt(p.orders);
          const bh = Math.max(4, padT + ih - yy);
          el('rect', {{
            x: cx - bw / 2, y: yy, width: bw, height: bh, rx: 4,
            fill: '#2563eb', opacity: 0.16
          }});
          const lbl = el('text', {{ x: cx, y: H - 18, 'text-anchor': 'middle', 'font-size': 11, fill: '#475569', 'font-weight': 500 }});
          lbl.textContent = p.label.length > 14 ? p.label.slice(0, 13) + '…' : p.label;
          const glbl = el('text', {{ x: cx, y: H - 4, 'text-anchor': 'middle', 'font-size': 9.8, fill: '#b45309' }});
          glbl.textContent = `₹${{p.gmv_l.toFixed(1)}}L`;
        }});

        // Colored segments + static mini riders on each segment (more riders when increasing!)
        const coords = PTS.map((p, i) => ({{ x: xAt(i), y: yAt(p.orders), ...p }}));
        const segMeta = [];

        for (let i = 0; i < coords.length - 1; i++) {{
          const a = coords[i], b = coords[i + 1];
          const pct = a.orders > 0 ? ((b.orders - a.orders) / a.orders) * 100 : 0;
          const isUp = b.orders > a.orders * 1.002;
          const isDown = b.orders < a.orders * 0.998;
          const color = isUp ? '#16a34a' : (isDown ? '#dc2626' : '#64748b');
          const ridersCount = isUp ? (pct >= 15 ? 3 : 2) : 1;
          const angle = Math.atan2(b.y - a.y, b.x - a.x) * (180 / Math.PI);

          el('line', {{
            x1: a.x, y1: a.y, x2: b.x, y2: b.y,
            stroke: color, 'stroke-width': 3.5, 'stroke-linecap': 'round'
          }});

          // Place subtle mini delivery riders along the slope (count reflects trend!)
          for (let r = 0; r < ridersCount; r++) {{
            const frac = (r + 1) / (ridersCount + 1);
            const mx = a.x + (b.x - a.x) * frac;
            const my = a.y + (b.y - a.y) * frac;
            const mg = el('g', {{ transform: `translate(${{mx}},${{my - 4}}) rotate(${{Math.max(-24, Math.min(24, angle))}})`, opacity: 0.52 }});
            riderIcon(mg, color, isUp ? 0.62 : 0.58);
          }}

          segMeta.push({{ a, b, pct, isUp, isDown, color, ridersCount, angle }});
        }}

        // Data nodes & order counts
        coords.forEach((c) => {{
          el('circle', {{ cx: c.x, cy: c.y, r: 4.5, fill: '#f59e0b', stroke: '#ffffff', 'stroke-width': 1.8 }});
          const ot = el('text', {{ x: c.x, y: c.y - 10, 'text-anchor': 'middle', 'font-size': 10.2, 'font-weight': 700, fill: '#0f172a' }});
          ot.textContent = Math.round(c.orders).toLocaleString('en-IN');
        }});

        // Live animated hero fleet (up to 3 riders! Extra riders appear when graph increases!)
        const heroLayer = el('g', {{}});
        const heroRiders = [0, 1, 2].map(() => {{
          const wrap = el('g', {{ opacity: 0 }});
          wrap._icon = null;
          heroLayer.appendChild(wrap);
          return wrap;
        }});

        function drawHeroRider(wrap, color, scale) {{
          while (wrap.firstChild) wrap.removeChild(wrap.firstChild);
          riderIcon(wrap, color, scale);
        }}

        const totalSegs = segMeta.length;
        let t = 0;
        let lastTs = null;
        let lastSegIdx = -1;

        function animate(ts) {{
          if (lastTs === null) lastTs = ts;
          const dt = Math.min(0.05, (ts - lastTs) / 1000);
          lastTs = ts;

          const curSegGuess = Math.min(totalSegs - 1, Math.floor(t));
          const sm = segMeta[curSegGuess];
          // Ride faster when orders increase, slower when decreasing!
          const speed = sm.isUp ? 0.62 : (sm.isDown ? 0.36 : 0.46);
          t += dt * speed;
          if (t >= totalSegs) t = 0;

          const idx = Math.min(totalSegs - 1, Math.floor(t));
          const localU = t - idx;
          const seg = segMeta[idx];

          if (idx !== lastSegIdx) {{
            lastSegIdx = idx;
            const arrow = seg.isUp ? '↗' : (seg.isDown ? '↘' : '→');
            const desc = seg.isUp ? `${{seg.ridersCount}} riders climbing` : (seg.isDown ? '1 rider descending' : '1 rider steady');
            badge.textContent = `🛵 ${{seg.a.label}} → ${{seg.b.label}}  ${{arrow}} ${{seg.pct >= 0 ? '+' : ''}}${{seg.pct.toFixed(1)}}%  (${{desc}})`;
            badge.className = 'status ' + (seg.isUp ? 'up' : (seg.isDown ? 'down' : ''));
            heroRiders.forEach((hr, ri) => drawHeroRider(hr, seg.color, ri === 0 ? 1.0 : 0.78));
          }}

          const trailSpacing = 0.22;
          heroRiders.forEach((hr, ri) => {{
            if (ri >= seg.ridersCount) {{
              hr.setAttribute('opacity', '0');
              return;
            }}
            const u = localU - ri * trailSpacing;
            if (u < 0 || u > 1) {{
              hr.setAttribute('opacity', '0');
              return;
            }}
            const px = seg.a.x + (seg.b.x - seg.a.x) * u;
            const py = seg.a.y + (seg.b.y - seg.a.y) * u - Math.abs(Math.sin(ts / 95 + ri)) * 2.2;
            const rot = Math.max(-28, Math.min(28, seg.angle));
            hr.setAttribute('transform', `translate(${{px}}, ${{py - 6}}) rotate(${{rot}})`);
            hr.setAttribute('opacity', ri === 0 ? '1' : '0.82');
          }});

          requestAnimationFrame(animate);
        }}
        requestAnimationFrame(animate);
      </script>
    </body>
    </html>
    """
    components.html(html_code, height=height, scrolling=False)
