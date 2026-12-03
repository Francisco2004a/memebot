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
