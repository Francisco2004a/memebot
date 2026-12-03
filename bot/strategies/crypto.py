"""Stratégie cryptos : suivi de tendance sur bougies 4h (Kraken).

ACHAT (tout doit être vrai) :
  - BTC au-dessus de son EMA200 daily (filtre de régime : marché haussier)
  - prix > EMA200 et > EMA50 (4h)
  - EMA20 vient de croiser au-dessus de l'EMA50 (3 bougies max)
  - RSI(14) entre 45 et 70
  - volume de la dernière bougie > moyenne 20 bougies
VENTE (une seule suffit) :
  - stop initial à 2×ATR sous l'entrée, remonté en trailing à 3×ATR sous le plus haut
  - clôture 4h sous l'EMA50

TAILLE SELON LA VOLATILITÉ :
  la mise est réduite quand la volatilité réalisée (30 jours) dépasse la cible
  (ex. cible 60 %/an, volatilité 120 %/an -> mise divisée par 2, plancher 25 %).
"""
import math

from .. import risk
from ..indicators import atr, crossed_up_recently, ema, rsi, sma
from ..state import log


def run(ctx):
    st, cfg, broker, prices, src = ctx["st"], ctx["cfg"], ctx["broker"], ctx["prices"], ctx["src"]
    c = cfg["crypto"]
    mk = st["markets"]["crypto"]
    last_exit = st["last_eval"].setdefault("crypto_exit", {})

    # Filtre de régime
    regime_ok = False
    try:
        daily, _ = src.kraken_ohlc("XBTUSD", 1440)
        dcl = [x["c"] for x in daily]
        e200 = ema(dcl, 200)
        regime_ok = e200[-1] is not None and dcl[-1] > e200[-1]
    except Exception as e:  # noqa: BLE001
        log(st, f"[crypto] régime BTC indisponible ({e}) — pas de nouvel achat")

    candidates = []
    for name, pair in c["paires"].items():
        try:
            candles, price = src.kraken_ohlc(pair, 240)
        except Exception as e:  # noqa: BLE001
            log(st, f"[crypto] {name}: données indisponibles ({e})")
            continue
        key = f"crypto:{name}"
        prices[key] = price
        closes = [x["c"] for x in candles]
        highs = [x["h"] for x in candles]
        lows = [x["l"] for x in candles]
        vols = [x["v"] for x in candles]
        e_fast, e_slow, e_trend = ema(closes, c["ema_rapide"]), ema(closes, c["ema_lente"]), ema(closes, c["ema_tendance"])
        r = rsi(closes, 14)
        a = atr(highs, lows, closes, 14)
        vavg = sma(vols, 20)
        if None in (e_slow[-1], e_trend[-1], r[-1], a[-1], vavg[-1]):
            continue

        pos = mk["positions"].get(name)
        if pos:  # ---- gestion de la position ----
            pos["last_price"] = price
            pos["highest"] = max(pos["highest"], price)
            trail = pos["highest"] - c["trailing_atr"] * a[-1]
            if trail > pos["stop"]:
                pos["stop"] = trail
            reason = None
            if price <= pos["stop"]:
                reason = "trailing stop touché" if pos["stop"] > pos["initial_stop"] else "stop-loss touché"
            elif closes[-1] < e_slow[-1]:
                reason = "clôture 4h sous l'EMA50"
            if reason:
                broker.sell("crypto", name, price, c["frais_pct"], c["slippage_pct"], reason,
                            chart={"candles": candles[-120:], "tf": "bougies 4h"})
                last_exit[name] = candles[-1]["t"]
            continue

        # ---- recherche d'entrée ----
        if last_exit.get(name) == candles[-1]["t"]:
            continue  # pas de rachat sur la bougie de sortie
        ok = (regime_ok and closes[-1] > e_trend[-1] and closes[-1] > e_slow[-1]
              and crossed_up_recently(e_fast, e_slow, c["croisement_recent_bougies"])
              and c["rsi_min"] <= r[-1] <= c["rsi_max"]
              and vols[-1] > vavg[-1])
        if ok:
            stop = price - c["stop_atr"] * a[-1]
            reason = (f"tendance haussière : croisement EMA{c['ema_rapide']}/{c['ema_lente']}, "
                      f"RSI {r[-1]:.0f}, volume {vols[-1] / vavg[-1]:.1f}x la moyenne")
            mult = vol_multiplier(closes, c)
            if mult < 0.999:
                reason += f", mise réduite à {mult * 100:.0f} % (forte volatilité)"
            candidates.append((r[-1], name, price, stop, reason, mult, candles[-120:]))

    # Les signaux les plus « frais » (RSI le plus bas dans la zone) d'abord
    for _, name, price, stop, reason, mult, hist in sorted(candidates, key=lambda x: x[0]):
        if not risk.can_open(st, cfg, "crypto", ctx["buys_allowed"]):
            break
        qty = risk.position_size(st, cfg, "crypto", price, stop, prices, c["frais_pct"], c["slippage_pct"], mult)
        if qty > 0:
            p = broker.buy("crypto", name, price, qty, c["frais_pct"], c["slippage_pct"], stop, reason,
                           chart={"candles": hist, "tf": "bougies 4h"})
            if p:
                p["last_price"] = price


def realized_vol(closes, n=180, periods_per_year=6 * 365):
    """Volatilité annualisée des rendements 4h sur ~30 jours."""
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(max(1, len(closes) - n), len(closes))
            if closes[i - 1] > 0 and closes[i] > 0]
    if len(rets) < 20:
        return None
    m = sum(rets) / len(rets)
    var = sum((x - m) ** 2 for x in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(periods_per_year)


def vol_multiplier(closes, c):
    target = c.get("volatilite_cible_pct")
    if not target:
        return 1.0
    vol = realized_vol(closes)
    if not vol:
        return 1.0
    return max(c.get("mise_min_facteur", 0.25), min(1.0, target / 100 / vol))
