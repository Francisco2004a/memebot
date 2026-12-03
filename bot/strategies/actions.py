"""Stratégie actions/ETF US : Dual Momentum (Antonacci) + tendance, en daily (Yahoo Finance).

MOMENTUM = moyenne des rendements sur 3, 6 et 12 mois.
ACHAT (une fois par jour, après 10h heure de New York) :
  - prix > EMA200 (tendance de fond haussière)
  - momentum relatif : dans le top 5 de l'univers
  - momentum absolu : rendement 12 mois > celui des T-bills (ETF SHY)
VENTE :
  - stop à 2×ATR, remonté en trailing à 3×ATR sous le plus haut
  - clôture daily sous l'EMA50
  - rebalancing du lundi : sortie si l'action tombe hors du top 10,
    ou si son rendement 12 mois passe sous celui des T-bills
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

    periods = c.get("momentum_periodes_jours", [63, 126, 252])
    longest = max(periods)

    def returns(closes, n):
        return closes[-1] / closes[-1 - n] - 1 if len(closes) > n else None

    cash_ref = c.get("reference_cash")
    cash_r12 = 0.0
    if cash_ref:
        try:
            cc, _ = src.yahoo_daily(cash_ref)
            cash_r12 = returns([x["c"] for x in cc], longest) or 0.0
        except Exception as e:  # noqa: BLE001
            log(st, f"[actions] {cash_ref} indisponible ({e}), référence cash = 0 %")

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
        if len(done) < max(c["ema_tendance"], 252) + 5:
            continue
        closes = [x["c"] for x in done]
        e_trend, e_exit = ema(closes, c["ema_tendance"]), ema(closes, c["ema_sortie"])
        a = atr([x["h"] for x in done], [x["l"] for x in done], closes, 14)
        rs = [returns(closes, n) for n in periods]
        mom = sum(rs) / len(rs) if None not in rs else None
        r12 = returns(closes, longest)
        prices[f"actions:{sym}"] = price
        data[sym] = dict(price=price, close=closes[-1], ema_trend=e_trend[-1],
                         ema_exit=e_exit[-1], atr=a[-1], mom=mom, r12=r12)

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
        elif is_rebalance and d["r12"] is not None and d["r12"] < cash_r12:
            reason = "rebalancing : momentum absolu négatif (12 mois < T-bills)"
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
        if (sym in mk["positions"] or d["mom"] <= 0 or d["close"] <= d["ema_trend"]
                or d["r12"] is None or d["r12"] <= cash_r12):
            continue
        if not risk.can_open(st, cfg, "actions", ctx["buys_allowed"]):
            break
        stop = d["price"] - c["stop_atr"] * d["atr"]
        qty = risk.position_size(st, cfg, "actions", d["price"], stop, prices, c["frais_pct"], c["slippage_pct"])
        if qty > 0:
            reason = (f"dual momentum : moyenne 3/6/12 mois {d['mom'] * 100:+.1f} % (rang {rank[sym]}), "
                      f"12 mois {d['r12'] * 100:+.0f} % > T-bills {cash_r12 * 100:+.1f} %, au-dessus de l'EMA200")
            p = broker.buy("actions", sym, d["price"], qty, c["frais_pct"], c["slippage_pct"], stop, reason)
            if p:
                p["last_price"] = d["price"]
