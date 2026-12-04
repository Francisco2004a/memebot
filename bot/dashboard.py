"""Tableau de bord web pour téléphone : une page HTML autonome (docs/index.html), publiée par GitHub Pages."""
from html import escape as e

from . import funnel, risk
from .report import LABELS, stats
from .state import MARKETS, iso

COLORS = {"total": "#e5e7eb", "crypto": "#f59e0b", "actions": "#38bdf8", "memecoins": "#a78bfa"}


def chart(history, w=640, h=240):
    pts = history[-1500:]
    if len(pts) < 2:
        return '<p class="muted">Courbe disponible après quelques passages du bot.</p>'
    keys = ["total", "crypto", "actions", "memecoins"]
    vals = [p[k] for p in pts for k in ("total",)]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    pad = 14

    def xy(i, v):
        return f"{pad + i * (w - 2 * pad) / (len(pts) - 1):.1f},{h - pad - (v - lo) / span * (h - 2 * pad):.1f}"
    line = " ".join(xy(i, p["total"]) for i, p in enumerate(pts))
    color = "#22c55e" if pts[-1]["total"] >= pts[0]["total"] else "#ef4444"
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="Courbe du capital">'
            f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{line}"/>'
            f'<text x="{pad}" y="14" fill="#9ca3af" font-size="12">max {hi:.2f} $</text>'
            f'<text x="{pad}" y="{h - 3}" fill="#9ca3af" font-size="12">min {lo:.2f} $</text></svg>')


def pct(x):
    return f"{x:+.2f} %"


def cls(x):
    return "pos" if x > 0 else "neg" if x < 0 else ""


def build(st, cfg, prices, buys_allowed, block_reason):
    total = risk.total_equity(st, prices)
    start = float(cfg["capital_depart"])
    m0 = st["month"].get("start_equity", start)
    d0 = st["day"].get("start_equity", start)
    if st["paused"]:
        status = f"⛔ PAUSE — {e(st['pause_reason'])}"
    elif not buys_allowed:
        status = f"🟠 Achats bloqués — {e(block_reason)}"
    else:
        status = "🟢 En marche (argent fictif)"

    def card(label, val, sub=""):
        return f'<div class="card"><div class="k">{label}</div><div class="v {cls(val[1]) if isinstance(val, tuple) else ""}">{e(val[0] if isinstance(val, tuple) else val)}</div><div class="s">{sub}</div></div>'

    cards = "".join([
        card("Capital total", f"{total:.2f} $", pct((total / start - 1) * 100) + " depuis le départ"),
        card("Ce mois-ci", (pct((total / m0 - 1) * 100), total - m0), f"{total - m0:+.2f} $"),
        card("Aujourd'hui", (pct((total / d0 - 1) * 100), total - d0), ""),
    ])

    allt = st["closed_trades"]
    best = max(allt, key=lambda t: t["pnl"], default=None)
    worst = min(allt, key=lambda t: t["pnl"], default=None)
    wr = (sum(1 for t in allt if t["pnl"] > 0) / len(allt) * 100) if allt else 0
    copied = sum(1 for t in allt if t["market"] == "memecoins" and "COPIE" in t.get("reason_in", ""))
    roi = total / start
    kpi = "".join(f'<div class="card"><div class="k">{k}</div><div class="v {c}">{v}</div></div>' for k, v, c in [
        ("ROI", f"{roi:.2f}×", cls(roi - 1)),
        ("Meilleur trade", f"{best['pnl']:+.2f} $" if best else "–", cls(best["pnl"]) if best else ""),
        ("Pire trade", f"{worst['pnl']:+.2f} $" if worst else "–", cls(worst["pnl"]) if worst else ""),
        ("Réussite", f"{wr:.0f} % ({len(allt)})", ""),
        ("Copiés", str(copied), ""),
        ("Trades ouverts", str(sum(len(st['markets'][m]['positions']) for m in MARKETS)), "")])
    act = ""
    for t in allt[-8:][::-1]:
        sym = t["reason_in"].split(" :")[0] if t["market"] == "memecoins" else t["symbol"]
        act += (f'<div class="fe"><span class="muted">{t["closed"][5:16].replace("T", " ")}</span> '
                f'{"Vendu" if t["pnl"] > 0 else "Stoppé"} <b>{e(sym)}</b> '
                f'<span class="{cls(t["pnl"])}">{t["pnl"]:+.2f} $ ({t["pnl_pct"]:+.1f} %)</span> '
                f'<span class="muted">· {e(t["reason_out"])}</span></div>')
    act = act or '<p class="muted">Aucune activité encore.</p>'
    mk_rows = ""
    for m in MARKETS:
        mk = st["markets"][m]
        eq = risk.market_equity(st, m, prices)
        r = (eq / mk["start_capital"] - 1) * 100
        on = "✅" if mk["enabled"] and cfg[m].get("actif", True) else "🚫"
        mk_rows += (f'<tr><td><span class="dot" style="background:{COLORS[m]}"></span>{LABELS[m]} {on}</td>'
                    f'<td>{eq:.2f} $</td><td class="{cls(r)}">{pct(r)}</td><td>{len(mk["positions"])}/{cfg[m]["positions_max"]}</td></tr>')

    pos_rows = ""
    for m in MARKETS:
        for sym, p in st["markets"][m]["positions"].items():
            last = prices.get(f"{m}:{sym}", p.get("last_price", p["entry_price"]))
            pnl = last * p["qty"] - p["cost"]
            pos_rows += (f'<tr><td>{LABELS[m]}</td><td>{e(str(p.get("name", sym)))}</td>'
                         f'<td>{p["entry_price"]:.5g}</td><td>{last:.5g}</td><td class="{cls(pnl)}">{pnl:+.2f} $</td></tr>')
    positions = (f'<table><tr><th>Marché</th><th>Actif</th><th>Entrée</th><th>Actuel</th><th>P&amp;L</th></tr>{pos_rows}</table>'
                 if pos_rows else '<p class="muted">Aucune position. Le bot attend que tous les critères soient réunis.</p>')

    st_rows = ""
    for m in list(MARKETS) + ["total"]:
        trades = st["closed_trades"] if m == "total" else [t for t in st["closed_trades"] if t["market"] == m]
        s = stats(trades)
        label = "Total" if m == "total" else LABELS[m]
        if not s:
            st_rows += f"<tr><td>{label}</td><td>0</td><td>–</td><td>–</td></tr>"
        else:
            pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
            st_rows += (f'<tr><td>{label}</td><td>{s["n"]}</td><td>{s["win_rate"]:.0f} %</td>'
                        f'<td class="{cls(s["pnl"])}">{s["pnl"]:+.2f} $</td></tr>')

    last = st["closed_trades"][-10:][::-1]
    tr = ""
    for t in last:
        sym = t["reason_in"].split(" :")[0] if t["market"] == "memecoins" else t["symbol"]
        tr += (f'<tr><td>{t["closed"][5:16].replace("T", " ")}</td><td>{e(sym)}</td>'
               f'<td class="{cls(t["pnl"])}">{t["pnl"]:+.2f} $</td><td>{e(t["reason_out"])}</td></tr>')
    trades_html = (f'<table><tr><th>Fermé</th><th>Actif</th><th>P&amp;L</th><th>Raison de sortie</th></tr>{tr}</table>'
                   if tr else '<p class="muted">Pas encore de trade fermé.</p>')

    sel = st["last_eval"].get("actions_selection")
    etf = ""
    if sel:
        etf = f'<p class="muted">Sélection ETF {e(sel["mois"])} : <b>{e(", ".join(sel["cible"]) or "cash")}</b></p>'

    f = funnel.snapshot(st)
    AG = [("🔍", "Scout", "repère les tokens et suit les portefeuilles gagnants", f"{f['scout']} tokens · {f['copy_signals']} signaux copie", "#38bdf8"),
          ("🧹", "Filter", "règles dures de marché", f"{f['filter']} éliminés", "#f59e0b"),
          ("🛡️", "Analyst", "RugCheck + test anti-arnaque Jupiter", f"{f['analyst']} éliminés", "#a78bfa"),
          ("🎯", "Sniper", "achète (ou copie)", f"{f['sniper']} achetés", "#22c55e"),
          ("🚨", "Guard", "stops, trailing, sorties de sécurité", f"{f['guard']} sorties", "#f472b6")]
    feedl = st.get("funnel_feed") or []
    def last(agent, default):
        for x in reversed(feedl):
            if x["agent"] == agent:
                return f'{x["t"][11:16]} · {x["text"]}'
        return default
    funnel_html = "".join(
        f'<div class="ag"><span class="ic" style="background:{col}33">{ic}</span><div><b>{nm}</b> <span class="live">●</span><div class="muted">{e(last(nm.lower(), ds))}</div></div>'
        f'<span class="pill" style="background:{col}33;color:{col}">{val}</span></div>' for ic, nm, ds, val, col in AG)
    feed_html = "".join(
        f'<div class="fe"><span class="muted">{x["t"][11:16]}</span> <b>{e(x["agent"].capitalize())}</b> {e(x["text"])}</div>'
        for x in reversed((st.get("funnel_feed") or [])[-14:])) or '<p class="muted">En attente des premiers signaux.</p>'
    nw = len([1 for v in (st.get("wallets") or {}).values() if v["wins"] >= 2])
    log = e("\n".join(st["log"][-12:]))
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="300">
<link rel="manifest" href="manifest.webmanifest"><link rel="apple-touch-icon" href="icon-180.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="MemeBot">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent"><meta name="theme-color" content="#0b1020"><title>MemeBot Pro</title>
<style>
body{{margin:0;background:#0b1020;color:#e5e7eb;font:15px/1.4 -apple-system,system-ui,sans-serif;padding:14px;max-width:760px;margin:auto}}
h1{{font-size:20px;margin:6px 0}} h2{{font-size:15px;margin:22px 0 8px;color:#9ca3af;text-transform:uppercase;letter-spacing:.05em}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}}
.card{{background:#141b34;border-radius:12px;padding:10px}} .k{{font-size:11px;color:#9ca3af}} .v{{font-size:18px;font-weight:700}} .s{{font-size:11px;color:#9ca3af}}
.pos{{color:#22c55e}} .neg{{color:#ef4444}} .muted{{color:#9ca3af}}
table{{width:100%;border-collapse:collapse;font-size:13px}} th,td{{text-align:left;padding:6px 4px;border-bottom:1px solid #1f2847}} th{{color:#9ca3af;font-weight:500}}
.dot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}}
.ag{{display:flex;align-items:center;gap:10px;padding:7px 0;border-bottom:1px solid #1f2847}} .ag>div{{flex:1;font-size:13px}} .ic{{width:34px;height:34px;border-radius:9px;display:flex;align-items:center;justify-content:center}} .live{{color:#22c55e;font-size:9px}} .pill{{font-size:11px;padding:4px 9px;border-radius:99px;white-space:nowrap}} .fe{{font-size:12px;padding:3px 0}}
.box{{background:#141b34;border-radius:12px;padding:10px}} pre{{white-space:pre-wrap;font-size:11px;color:#9ca3af;margin:0}}
</style></head><body>
<h1>🤖 MemeBot Pro</h1><div>{status}</div><div class="muted">Mis à jour {iso()} UTC · se rafraîchit seul</div>
<h2>Performance</h2><div class="cards" style="grid-template-columns:repeat(3,1fr)">{kpi}</div>
<h2>Activité</h2><div class="box">{act}</div>
<h2>Copy funnel <span class="muted" style="text-transform:none">· {nw} smart wallets suivis</span></h2><div class="box">{funnel_html}</div>
<h2>Fil en direct</h2><div class="box">{feed_html}</div>
<h2>Capital</h2><div class="cards">{cards}</div>
<div class="box" style="margin-top:8px">{chart(st["equity_history"])}</div>
<h2>Par marché</h2><table><tr><th>Marché</th><th>Capital</th><th>Résultat</th><th>Pos.</th></tr>{mk_rows}</table>
<h2>Positions ouvertes</h2>{positions}{etf}
<h2>Statistiques</h2><table><tr><th>Marché</th><th>Trades</th><th>Réussite</th><th>P&amp;L</th></tr>{st_rows}</table>
<h2>Derniers trades</h2>{trades_html}
<h2>Journal</h2><div class="box"><pre>{log}</pre></div>
<p class="muted" style="margin-top:20px">⚠️ Argent fictif uniquement. Les performances passées ne garantissent rien.</p>
</body></html>"""
