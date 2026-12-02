"""Stratégie actions/ETF US : momentum + tendance, en daily (Yahoo Finance).

ACHAT (une fois par jour, après 10h heure de New York) :
  - prix > EMA200 (tendance de fond haussière)
  - momentum 3 mois positif ET dans le top 5 de l'univers
VENTE :
  - stop à 2×ATR, remonté en trailing à 3×ATR sous le plus haut
  - clôture daily sous l'EMA50
  - rebalancing du lundi : sortie si l'action tombe hors du top 10 momentum
Hors des heures de marché, le bot ne fait rien sur les actions.
Limite connue : les dates de résultats trimestriels ne sont pas filtrées (pas de source gratuite fiable).
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from .. import risk
from ..indicators import atr, ema
from ..state import log

NY = ZoneInfo("America/New_York")


def market_open(now_ny):
    if now_ny.weekday() >= 5:
        return False
    minutes = now_ny.hour * 60 + now_ny.minute
    return 9 * 60 + 30 <= minutes < 16 * 60


def run(ctx):
    st, cfg, broker, prices, src = ctx["st"], ctx["cfg"], ctx["broker"], ctx["prices"], ctx["src"]
    c = cfg["actions"]
    mk = st["markets"]["actions"]
    now_ny = ctx.get("now_ny") or datetime.now(NY)
    if not market_open(now_ny):
        return
    today = now_ny.strftime("%Y-%m-%d")
    week = now_ny.strftime("%G-W%V")

    data = {}
    for sym in c["univers"]:
        try:
            candles, price = src.yahoo_daily(sym)
        except Exception as e:  # noqa: BLE001
            log(st, f"[actions] {sym}: données indisponibles ({e})")
            continue
        # bougies terminées seulement (la bougie du jour est en cours)
        last_day = datetime.fromtimestamp(candles[-1]["t"], NY).strftime("%Y-%m-%d")
        done = candles[:-1] if last_day == today else candles
        if len(done) < c["ema_tendance"] + 5:
            continue
        closes = [x["c"] for x in done]
        e_trend, e_exit = ema(closes, c["ema_tendance"]), ema(closes, c["ema_sortie"])
        a = atr([x["h"] for x in done], [x["l"] for x in done], closes, 14)
        mom = closes[-1] / closes[-64] - 1 if len(closes) > 64 else None
        prices[f"actions:{sym}"] = price
        data[sym] = dict(price=price, close=closes[-1], ema_trend=e_trend[-1],
                         ema_exit=e_exit[-1], atr=a[-1], mom=mom)

    ranked = sorted((s for s in data if data[s]["mom"] is not None),
                    key=lambda s: data[s]["mom"], reverse=True)
    rank = {s: i + 1 for i, s in enumerate(ranked)}

    # ---- gestion des positions (à chaque passage) ----
    is_rebalance = now_ny.weekday() == 0 and st["last_eval"].get("actions_rebal_week") != week
    for sym, pos in list(mk["positions"].items()):
        d = data.get(sym)
        if not d:
            continue
        price = d["price"]
        pos["last_price"] = price
        pos["highest"] = max(pos["highest"], price)
        trail = pos["highest"] - c["trailing_atr"] * d["atr"]
        if trail > pos["stop"]:
            pos["stop"] = trail
        reason = None
        if price <= pos["stop"]:
            reason = "trailing stop touché" if pos["stop"] > pos["initial_stop"] else "stop-loss touché"
        elif d["close"] < d["ema_exit"]:
            reason = "clôture daily sous l'EMA50"
        elif is_rebalance and rank.get(sym, 999) > c["sortie_si_hors_top"]:
            reason = f"rebalancing : sorti du top {c['sortie_si_hors_top']} momentum"
        if reason:
            broker.sell("actions", sym, price, c["frais_pct"], c["slippage_pct"], reason)
    if is_rebalance:
        st["last_eval"]["actions_rebal_week"] = week

    # ---- entrées : une fois par jour, après 10h NY ----
    if st["last_eval"].get("actions_entry_date") == today or now_ny.hour < 10:
        return
    st["last_eval"]["actions_entry_date"] = today
    for sym in ranked[:c["top_momentum"]]:
        d = data[sym]
        if sym in mk["positions"] or d["mom"] <= 0 or d["close"] <= d["ema_trend"]:
            continue
        if not risk.can_open(st, cfg, "actions", ctx["buys_allowed"]):
            break
        stop = d["price"] - c["stop_atr"] * d["atr"]
        qty = risk.position_size(st, cfg, "actions", d["price"], stop, prices, c["frais_pct"], c["slippage_pct"])
        if qty > 0:
            reason = (f"momentum 3 mois {d['mom'] * 100:+.1f} % (rang {rank[sym]}), "
                      f"au-dessus de l'EMA200")
            p = broker.buy("actions", sym, d["price"], qty, c["frais_pct"], c["slippage_pct"], stop, reason)
            if p:
                p["last_price"] = d["price"]
