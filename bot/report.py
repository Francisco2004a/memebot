"""Génère le tableau de bord (README.md + graphique equity.svg), lisible dans l'appli GitHub."""
from . import risk
from .state import MARKETS, iso

LABELS = {"crypto": "Cryptos", "actions": "Actions", "memecoins": "Memecoins", "or": "Or", "lancements": "Lancements pump.fun"}


def stats(trades):
    if not trades:
        return None
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = -sum(t["pnl"] for t in losses)
    return {
        "n": len(trades),
        "win_rate": len(wins) / len(trades) * 100,
        "avg_win": gross_win / len(wins) if wins else 0,
        "avg_loss": -gross_loss / len(losses) if losses else 0,
        "pf": gross_win / gross_loss if gross_loss > 0 else float("inf") if gross_win else 0,
        "expectancy": sum(t["pnl"] for t in trades) / len(trades),
        "pnl": sum(t["pnl"] for t in trades),
        "fees": sum(t["fees"] for t in trades),
    }


def equity_svg(history, w=600, h=180):
    pts = [e["total"] for e in history][-1500:]
    if len(pts) < 2:
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}"><text x="10" y="90" font-family="sans-serif" font-size="14" fill="#888">Graphique disponible après quelques passages du bot</text></svg>'
    lo, hi = min(pts), max(pts)
    span = (hi - lo) or 1
    pad = 10
    coords = " ".join(f"{pad + i * (w - 2 * pad) / (len(pts) - 1):.1f},{h - pad - (v - lo) / span * (h - 2 * pad):.1f}"
                      for i, v in enumerate(pts))
    color = "#16a34a" if pts[-1] >= pts[0] else "#dc2626"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<rect width="{w}" height="{h}" fill="#ffffff"/>'
            f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{coords}"/>'
            f'<text x="{pad}" y="16" font-family="sans-serif" font-size="12" fill="#555">max {hi:.2f}$</text>'
            f'<text x="{pad}" y="{h - 2}" font-family="sans-serif" font-size="12" fill="#555">min {lo:.2f}$</text>'
            f'</svg>')


def fmt_pct(x):
    return f"{x:+.2f} %"


def build(st, cfg, prices, buys_allowed, block_reason):
    total = risk.total_equity(st, prices)
    start = float(cfg["capital_depart"])
    month_start = st["month"].get("start_equity", start)
    day_start = st["day"].get("start_equity", start)
    month = st["month"].get("month", "")

    if st["paused"]:
        status = f"⛔ **PAUSE** — {st['pause_reason']}. Relance : onglet Actions → « Bot » → Run workflow → action `resume`."
    elif not buys_allowed:
        status = f"🟠 Achats bloqués — {block_reason}"
    else:
        status = "🟢 En marche (mode fictif)"

    L = []
    L.append("# 🤖 MemeBot Pro — Multi-Marchés (mode fictif)\n")
    L.append(f"_Mis à jour automatiquement : {iso()} (UTC)_\n")
    L.append(f"**Statut :** {status}\n")
    L.append("| | Valeur |\n|---|---|")
    L.append(f"| 💰 Total | **{total:.2f} $** |")
    L.append(f"| Depuis le départ ({start:.0f} $) | {fmt_pct((total / start - 1) * 100)} |")
    L.append(f"| Ce mois-ci ({month}) | **{fmt_pct((total / month_start - 1) * 100)}** ({total - month_start:+.2f} $) |")
    L.append(f"| Aujourd'hui | {fmt_pct((total / day_start - 1) * 100)} |\n")
    L.append("![Courbe du capital](equity.svg)\n")

    L.append("## Par marché\n")
    L.append("| Marché | Capital | Résultat | Cash | Positions | Stratégie |\n|---|---|---|---|---|---|")
    for m in MARKETS:
        mk = st["markets"][m]
        eq = risk.market_equity(st, m, prices)
        strat = "✅ active" if mk["enabled"] and cfg[m].get("actif", True) else f"🚫 coupée : {mk['disabled_reason'] or 'désactivée dans config'}"
        L.append(f"| {LABELS[m]} | {eq:.2f} $ | {fmt_pct((eq / mk['start_capital'] - 1) * 100)} | "
                 f"{mk['cash']:.2f} $ | {len(mk['positions'])}/{cfg[m]['positions_max']} | {strat} |")

    L.append("\n## Positions ouvertes\n")
    rows = []
    for m in MARKETS:
        for sym, p in st["markets"][m]["positions"].items():
            last = prices.get(f"{m}:{sym}", p.get("last_price", p["entry_price"]))
            pnl = (last * p["qty"] - p["cost"])
            name = p.get("name", sym)
            rows.append(f"| {LABELS[m]} | {name} | {p['entry_price']:.6g} | {last:.6g} | {p['stop']:.6g} | "
                        f"{pnl:+.2f} $ | {p['opened'][:16].replace('T', ' ')} |")
    if rows:
        L.append("| Marché | Actif | Entrée | Actuel | Stop | P&L | Ouvert |\n|---|---|---|---|---|---|---|")
        L += rows
    else:
        L.append("_Aucune position. Le bot attend que tous les critères soient réunis._")

    sel = st["last_eval"].get("actions_selection")
    if sel:
        top = ", ".join(f"{s_} {m_:+.1f} %" for s_, m_ in sel["top"])
        L.append(f"\n**Sélection ETF de {sel['mois']}** : {', '.join(sel['cible']) or 'aucun ETF éligible → cash'} "
                 f"(T-bills 12 mois {sel['cash_r12'] * 100:+.1f} %)  \n_Classement momentum : {top}_")

    L.append("\n## Statistiques (frais inclus)\n")
    L.append("| Marché | Trades | Réussite | Gain moy. | Perte moy. | Profit factor | Espérance/trade | P&L | Frais payés |\n|---|---|---|---|---|---|---|---|---|")
    for m in list(MARKETS) + ["total"]:
        trades = st["closed_trades"] if m == "total" else [t for t in st["closed_trades"] if t["market"] == m]
        s = stats(trades)
        label = "**Total**" if m == "total" else LABELS[m]
        if not s:
            L.append(f"| {label} | 0 | – | – | – | – | – | – | – |")
            continue
        pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
        L.append(f"| {label} | {s['n']} | {s['win_rate']:.0f} % | {s['avg_win']:+.2f} $ | {s['avg_loss']:+.2f} $ | "
                 f"{pf} | {s['expectancy']:+.2f} $ | {s['pnl']:+.2f} $ | {s['fees']:.2f} $ |")
    L.append(f"\n_Une stratégie est coupée automatiquement si son espérance est négative sur "
             f"{cfg['risque']['trades_min_avant_jugement']} trades._")

    L.append("\n## Derniers trades\n")
    last = st["closed_trades"][-15:][::-1]
    if last:
        L.append("| Fermé | Marché | Actif | P&L | Pourquoi l'achat | Pourquoi la vente |\n|---|---|---|---|---|---|")
        for t in last:
            sym = t["symbol"]
            if t["market"] in ("memecoins", "lancements"):
                sym = t["reason_in"].split(" :")[0]
            L.append(f"| {t['closed'][5:16].replace('T', ' ')} | {LABELS[t['market']]} | {sym} | "
                     f"{t['pnl']:+.2f} $ ({t['pnl_pct']:+.1f} %) | {t['reason_in']} | {t['reason_out']} |")
    else:
        L.append("_Pas encore de trade fermé._")

    from .strategies.memecoins import shadow_stats
    groups, pending = shadow_stats(st)
    L.append("\n## 🐸 Les filtres memecoins marchent-ils ? (suivi 24 h)\n")
    if groups:
        L.append("| Décision du bot | Tokens | Variation médiane à 24 h | Effondrés (−50 % ou disparus) |\n|---|---|---|---|")
        for g in groups:
            L.append(f"| {g['decision']} | {g['n']} | {g['mediane'] * 100:+.0f} % | {g['effondres'] * 100:.0f} % |")
        L.append(f"\n_Les filtres sont utiles si les tokens refusés s'effondrent plus souvent que les tokens achetés. "
                 f"{pending} token(s) en attente de leur mesure à 24 h._")
    else:
        L.append(f"_Premières mesures 24 h après les premiers tokens vérifiés ({pending} en attente)._")

    scan = st["last_eval"].get("memecoins_scan")
    if scan:
        L.append(f"\n_Dernier scan memecoins : {scan['scannés']} tokens analysés → {scan['filtrés']} passent les filtres de marché._")

    L.append("\n## Journal (20 dernières lignes)\n```")
    L += st["log"][-20:]
    L.append("```\n")
    L.append("---\n⚠️ Argent fictif uniquement. Les performances passées ne garantissent rien. "
             "Réglages : `config.yaml`. Mode d'emploi : `GUIDE.md`. "
             "Backtest des règles : [backtest/RESULTATS.md](backtest/RESULTATS.md).")
    return "\n".join(L) + "\n", equity_svg(st["equity_history"])


def readiness(st, cfg):
    """Critères pour envisager le mode réel (le bot ne l'active JAMAIS tout seul : il prévient seulement)."""
    from datetime import datetime, timezone
    trades = [t for t in st["closed_trades"] if t["market"] == "memecoins"]
    pnl = sum(t["pnl"] for t in trades)
    hist = st["equity_history"]
    total = hist[-1]["total"] if hist else float(cfg["capital_depart"])
    days = 0
    if hist:
        t0 = datetime.strptime(hist[0]["t"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        days = (datetime.now(timezone.utc) - t0).days
    peak, dd = 0.0, 0.0
    for p in hist:
        peak = max(peak, p["total"])
        dd = max(dd, 1 - p["total"] / peak) if peak else dd
    items = [
        ("≥ 40 trades memecoins fermés", len(trades) >= 40, f"{len(trades)}/40"),
        ("Memecoins gagnants net de frais", pnl > 0, f"{pnl:+.2f} $"),
        ("Portefeuille ≥ capital de départ", total >= float(cfg["capital_depart"]), f"{total:.2f} $"),
        ("≥ 14 jours de suivi", days >= 14, f"{days} j"),
        ("Baisse maximale < 10 %", dd < 0.10, f"{dd * 100:.1f} %"),
    ]
    return items, all(ok for _, ok, _ in items)
