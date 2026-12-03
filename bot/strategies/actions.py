"""Stratégie actions/ETF : Dual Momentum (Gary Antonacci), rebalancing MENSUEL.

Univers par défaut : ETF (indices, secteurs, international, or, obligations) -> pas de biais
du survivant et pas de risque d'une seule entreprise.

Le premier jour de bourse de chaque mois (après 10h heure de New York) :
  1. MOMENTUM de chaque ETF = moyenne des rendements sur 3, 6 et 12 mois
  2. MOMENTUM ABSOLU : on ne garde que ceux dont le rendement 12 mois bat les T-bills (SHY)
  3. MOMENTUM RELATIF : on achète les N meilleurs, à poids égaux
  4. on vend ceux qui ne sont plus dans la sélection
  S'il y a moins de N ETF éligibles, la part restante reste en cash (protection en marché baissier).
Entre deux rebalancings : seul un stop « catastrophe » (−15 % depuis l'entrée) peut faire sortir.
Hors des heures de marché, le bot ne fait rien sur ce marché.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from .. import risk
from ..state import log

NY = ZoneInfo("America/New_York")


def market_open(now_ny):
    if now_ny.weekday() >= 5:
        return False
    minutes = now_ny.hour * 60 + now_ny.minute
    return 9 * 60 + 30 <= minutes < 16 * 60


def _ret(closes, n):
    return closes[-1] / closes[-1 - n] - 1 if len(closes) > n and closes[-1 - n] > 0 else None


def _done(candles, today):
    """Bougies terminées (la bougie du jour est en cours pendant la séance)."""
    last_day = datetime.fromtimestamp(candles[-1]["t"], NY).strftime("%Y-%m-%d")
    return candles[:-1] if last_day == today else candles


def scores(src, c, today, st):
    """Calcule le momentum de tout l'univers. Retourne (classement, données, rendement 12m du cash)."""
    periods = c["momentum_periodes_jours"]
    longest = max(periods)
    cash_r12 = 0.0
    if c.get("reference_cash"):
        try:
            cc, _ = src.yahoo_daily(c["reference_cash"])
            cash_r12 = _ret([x["c"] for x in _done(cc, today)], longest) or 0.0
        except Exception as e:  # noqa: BLE001
            log(st, f"[actions] {c['reference_cash']} indisponible ({e}), référence cash = 0 %")
    data = {}
    for sym in c["univers"]:
        try:
            candles, price = src.yahoo_daily(sym)
        except Exception as e:  # noqa: BLE001
            log(st, f"[actions] {sym}: données indisponibles ({e})")
            continue
        closes = [x["c"] for x in _done(candles, today)]
        rs = [_ret(closes, n) for n in periods]
        if None in rs:
            continue
        data[sym] = {"price": price, "mom": sum(rs) / len(rs), "r12": _ret(closes, longest),
                     "candles": candles[-130:]}
    ranked = sorted(data, key=lambda s: data[s]["mom"], reverse=True)
    return ranked, data, cash_r12


def run(ctx):
    st, cfg, broker, prices, src = ctx["st"], ctx["cfg"], ctx["broker"], ctx["prices"], ctx["src"]
    c = cfg["actions"]
    mk = st["markets"]["actions"]
    now_ny = ctx.get("now_ny") or datetime.now(NY)
    if not market_open(now_ny):
        return
    today = now_ny.strftime("%Y-%m-%d")
    month = now_ny.strftime("%Y-%m")
    rebalance = st["last_eval"].get("actions_rebal_month") != month and now_ny.hour >= 10

    if rebalance:
        ranked, data, cash_r12 = scores(src, c, today, st)
        if not data:
            return
        st["last_eval"]["actions_rebal_month"] = month
        rank = {s: i + 1 for i, s in enumerate(ranked)}
        eligible = [s for s in ranked if data[s]["r12"] > cash_r12 and data[s]["mom"] > 0]
        targets = eligible[:c["top_momentum"]]
        st["last_eval"]["actions_selection"] = {
            "mois": month, "cible": targets, "cash_r12": round(cash_r12, 4),
            "top": [(s, round(data[s]["mom"] * 100, 1)) for s in ranked[:8]]}
        for sym, d in data.items():
            prices[f"actions:{sym}"] = d["price"]
        for sym in list(mk["positions"]):  # ventes : ce qui sort de la sélection
            if sym in targets or sym not in data:
                continue
            d = data[sym]
            why = ("momentum absolu négatif (12 mois < T-bills)" if d["r12"] <= cash_r12
                   else f"rebalancing mensuel : rang {rank.get(sym, '?')}, hors du top {c['top_momentum']}")
            broker.sell("actions", sym, d["price"], c["frais_pct"], c["slippage_pct"], why,
                        chart={"candles": d["candles"], "tf": "daily"})
        if not ctx["buys_allowed"]:
            return
        eq = risk.market_equity(st, "actions", prices)
        slot = eq / c["top_momentum"]
        for sym in targets:  # achats : poids égaux
            if sym in mk["positions"]:
                continue
            d = data[sym]
            fill = d["price"] * (1 + c["slippage_pct"] / 100)
            value = min(slot, mk["cash"] / (1 + c["frais_pct"] / 100))
            if value < cfg["risque"]["ordre_min_usd"]:
                continue
            stop = d["price"] * (1 - c["stop_catastrophe_pct"] / 100)
            reason = (f"dual momentum : rang {rank[sym]}, moyenne 3/6/12 mois {d['mom'] * 100:+.1f} %, "
                      f"12 mois {d['r12'] * 100:+.0f} % > T-bills {cash_r12 * 100:+.1f} %")
            p = broker.buy("actions", sym, d["price"], value / fill, c["frais_pct"], c["slippage_pct"], stop,
                           reason, chart={"candles": d["candles"], "tf": "daily"})
            if p:
                p["last_price"] = d["price"]
        return

    for sym, pos in list(mk["positions"].items()):  # entre deux rebalancings : stop catastrophe
        try:
            candles, price = src.yahoo_daily(sym)
        except Exception as e:  # noqa: BLE001
            log(st, f"[actions] {sym}: prix indisponible ({e})")
            continue
        prices[f"actions:{sym}"] = price
        pos["last_price"] = price
        pos["highest"] = max(pos["highest"], price)
        if price <= pos["stop"]:
            broker.sell("actions", sym, price, c["frais_pct"], c["slippage_pct"],
                        f"stop catastrophe (−{c['stop_catastrophe_pct']} % depuis l'entrée)",
                        chart={"candles": candles[-130:], "tf": "daily"})
