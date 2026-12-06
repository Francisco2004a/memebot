"""Gestionnaire de risque : il a le dernier mot sur tout achat."""
from .state import MARKETS, log, now_utc


def market_equity(st, market, prices):
    mk = st["markets"][market]
    eq = mk["cash"]
    for sym, pos in mk["positions"].items():
        p = prices.get(f"{market}:{sym}", pos.get("last_price", pos["entry_price"]))
        eq += pos["qty"] * p
    return eq


def total_equity(st, prices):
    return sum(market_equity(st, m, prices) for m in MARKETS)


def update_periods(st, cfg, prices):
    """Met à jour les compteurs jour / mois et applique les coupe-circuits.
    Retourne (achats_autorisés: bool, raison)."""
    now = now_utc()
    today, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    total = total_equity(st, prices)
    if st["day"].get("date") != today:
        st["day"] = {"date": today, "start_equity": total}
    if st["month"].get("month") != month:
        st["month"] = {"month": month, "start_equity": total}
        if st["paused"] and st["pause_reason"].startswith("drawdown"):
            pass  # une pause pour drawdown reste active : relance manuelle obligatoire

    r = cfg["risque"]
    month_dd = (total / st["month"]["start_equity"] - 1) * 100
    if month_dd <= -r["drawdown_mois_max_pct"] and not st["paused"]:
        st["paused"] = True
        st["pause_reason"] = f"drawdown mensuel {month_dd:.1f} %"
        log(st, f"⛔ PAUSE TOTALE : {st['pause_reason']} — relance manuelle requise")
    if st["paused"]:
        return False, f"pause : {st['pause_reason']}"
    if st.get("manual_pause"):
        return False, "pause manuelle (commande /pause) — /reprendre pour relancer"

    day_pnl = (total / st["day"]["start_equity"] - 1) * 100
    if day_pnl <= -r["perte_jour_max_pct"]:
        return False, f"perte du jour {day_pnl:.1f} % — achats bloqués jusqu'à demain"
    return True, ""


def judge_strategies(st, cfg):
    """Coupe une stratégie dont l'espérance après frais est négative."""
    n_min = cfg["risque"]["trades_min_avant_jugement"]
    for m in MARKETS:
        mk = st["markets"][m]
        trades = [t for t in st["closed_trades"] if t["market"] == m]
        if len(trades) >= n_min and mk["enabled"]:
            recent = trades[-n_min:]
            expectancy = sum(t["pnl"] for t in recent) / len(recent)
            if expectancy < 0:
                mk["enabled"] = False
                mk["disabled_reason"] = (f"espérance négative ({expectancy:+.2f}$/trade "
                                         f"sur les {n_min} derniers trades)")
                log(st, f"🚫 Stratégie {m} coupée : {mk['disabled_reason']}")


def can_open(st, cfg, market, buys_allowed):
    mk = st["markets"][market]
    mcfg = cfg[market]
    if not buys_allowed or not mcfg.get("actif", True) or not mk["enabled"]:
        return False
    return len(mk["positions"]) < mcfg["positions_max"]


def position_size(st, cfg, market, price, stop, prices, fee_pct, slip_pct, risk_mult=1.0):
    """Taille de position = risque fixe / distance au stop, plafonnée.
    Retourne la quantité (0 si trop petit)."""
    mcfg = cfg[market]
    if stop >= price or price <= 0:
        return 0.0
    eq = market_equity(st, market, prices)
    risk_amount = eq * mcfg["risque_par_trade_pct"] / 100 * risk_mult
    fill = price * (1 + slip_pct / 100)
    per_unit_risk = fill - stop
    qty = risk_amount / per_unit_risk
    max_value = eq * mcfg["position_max_pct"] / 100
    cash = st["markets"][market]["cash"] / (1 + fee_pct / 100)
    value = min(qty * fill, max_value, cash)
    if value < cfg["risque"]["ordre_min_usd"]:
        return 0.0
    return value / fill


def rebalance(st, cfg):
    """Une fois par semaine : une part du cash des stratégies qui perdent (sur 30 jours)
    est donnée à celles qui gagnent, au prorata de leurs gains. Le total ne change pas.
    Retourne la liste des mouvements [(marché, montant)]."""
    from datetime import datetime, timedelta, timezone
    rc = cfg.get("reallocation") or {}
    if not rc.get("actif"):
        return []
    now = now_utc()
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    last = st.get("last_rebalance")
    if last and now - datetime.strptime(last, fmt).replace(tzinfo=timezone.utc) < timedelta(days=rc["jours"]):
        return []
    st["last_rebalance"] = now.strftime(fmt)
    since = now - timedelta(days=rc["fenetre_jours"])
    perf = {}
    for m in MARKETS:
        trades = [t for t in st["closed_trades"] if t["market"] == m and t.get("closed")
                  and datetime.strptime(t["closed"], fmt).replace(tzinfo=timezone.utc) >= since]
        if len(trades) >= rc["trades_min"]:
            perf[m] = sum(t["pnl"] for t in trades)
    losers = [m for m, p in perf.items() if p < 0]
    winners = {m: p for m, p in perf.items() if p > 0 and st["markets"][m]["enabled"]}
    if not losers or not winners:
        log(st, "⚖️ Réallocation : rien à déplacer cette semaine")
        return []
    moves, pool = [], 0.0
    for m in losers:
        mk = st["markets"][m]
        amt = max(0.0, min(mk["cash"] * rc["part_max_pct"] / 100, mk["cash"] - rc["plancher_usd"]))
        if amt > 0:
            mk["cash"] -= amt
            mk["start_capital"] = max(0.0, mk["start_capital"] - amt)
            pool += amt
            moves.append((m, -amt))
    total = sum(winners.values())
    for m, p in winners.items():
        amt = pool * p / total
        st["markets"][m]["cash"] += amt
        st["markets"][m]["start_capital"] += amt
        moves.append((m, amt))
    if pool > 0:
        log(st, "⚖️ Réallocation : " + ", ".join(f"{m} {a:+.2f} $" for m, a in moves))
    return moves if pool > 0 else []
