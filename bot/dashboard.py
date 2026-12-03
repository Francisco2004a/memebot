"""Tableau de bord web pour téléphone : une page HTML autonome (docs/index.html), publiée par GitHub Pages."""
from html import escape as e

from . import risk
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

    log = e("\n".join(st["log"][-12:]))
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="300"><title>MemeBot Pro</title>
<style>
body{{margin:0;background:#0b1020;color:#e5e7eb;font:15px/1.4 -apple-system,system-ui,sans-serif;padding:14px;max-width:760px;margin:auto}}
h1{{font-size:20px;margin:6px 0}} h2{{font-size:15px;margin:22px 0 8px;color:#9ca3af;text-transform:uppercase;letter-spacing:.05em}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}}
.card{{background:#141b34;border-radius:12px;padding:10px}} .k{{font-size:11px;color:#9ca3af}} .v{{font-size:18px;font-weight:700}} .s{{font-size:11px;color:#9ca3af}}
.pos{{color:#22c55e}} .neg{{color:#ef4444}} .muted{{color:#9ca3af}}
table{{width:100%;border-collapse:collapse;font-size:13px}} th,td{{text-align:left;padding:6px 4px;border-bottom:1px solid #1f2847}} th{{color:#9ca3af;font-weight:500}}
.dot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}}
.box{{background:#141b34;border-radius:12px;padding:10px}} pre{{white-space:pre-wrap;font-size:11px;color:#9ca3af;margin:0}}
</style></head><body>
<h1>🤖 MemeBot Pro</h1><div>{status}</div><div class="muted">Mis à jour {iso()} UTC · se rafraîchit seul</div>
<h2>Capital</h2><div class="cards">{cards}</div>
<div class="box" style="margin-top:8px">{chart(st["equity_history"])}</div>
<h2>Par marché</h2><table><tr><th>Marché</th><th>Capital</th><th>Résultat</th><th>Pos.</th></tr>{mk_rows}</table>
<h2>Positions ouvertes</h2>{positions}{etf}
<h2>Statistiques</h2><table><tr><th>Marché</th><th>Trades</th><th>Réussite</th><th>P&amp;L</th></tr>{st_rows}</table>
<h2>Derniers trades</h2>{trades_html}
<h2>Journal</h2><div class="box"><pre>{log}</pre></div>
<p class="muted" style="margin-top:20px">⚠️ Argent fictif uniquement. Les performances passées ne garantissent rien.</p>
</body></html>"""
