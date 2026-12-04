"""Stratégie OR — même méthode que le GoldBot MT5, en argent fictif.

PRIX : PAXG/USD sur Kraken (jeton adossé à 1 once d'or, suit le cours de l'or, gratuit, sans clé).
Les frais sont simulés comme un CFD or chez un courtier type RaiseFX, pas comme l'achat de PAXG.

ANALYSE (bougies closes) :
  - tendance H4 et H1 : EMA50 vs EMA200, prix vs EMA200, pente de l'EMA50
  - force de tendance : ADX et DI+/DI- en H1
  - structure M15 : sommets et creux montants / descendants
  - momentum M15 : RSI(14) et histogramme MACD
  - position du prix par rapport au pivot du jour
  - volatilité : ATR M15 comparé à sa moyenne des 100 dernières bougies

SCORE DE CONFLUENCE sur 10 : H4 (2) + H1 (2) + ADX (1) + DI (1) + structure (1)
  + RSI (1) + MACD (1) + pivot (1).

ACHAT (acheteur uniquement : le courtier fictif ne vend pas à découvert) :
  - tendances H4 et H1 pas baissières, volatilité normale
  - session 07h-19h GMT en semaine (pas de nouveau trade le vendredi après 16h)
  - pullback : une des 8 dernières bougies M15 a touché l'EMA21, puis bougie de reprise
    (verte, corps >= 40 %, clôture au-dessus de l'EMA21, de l'EMA50 et du plus haut précédent,
    taille <= 2,5 ATR)
  - score >= score_min

STOP : sous le creux du pullback − 0,2 ATR, entre 1 et 3 ATR (plus large -> pas de trade).

SORTIES :
  - +1R : vente de la moitié, stop remonté à l'entrée +0,1R
  - ensuite trailing stop à 2 ATR, objectif final +3R
  - sortie si +1R n'est pas atteint après 48 bougies (12 h)
  - tout est fermé le vendredi à 20h GMT (pas de position le week-end)
"""
from .. import risk
from ..indicators import adx, atr, ema, macd_hist, rsi
from ..state import log, now_utc

SYM = "XAU"
NAME = "Or"


# ---------------- analyse ----------------
def trend_of(candles, fast, slow):
    closes = [x["c"] for x in candles]
    ef, es = ema(closes, fast), ema(closes, slow)
    if len(closes) < 5 or None in (ef[-1], ef[-4], es[-1]):
        return 0
    c1 = closes[-1]
    if ef[-1] > es[-1] and c1 > es[-1] and ef[-1] > ef[-4]:
        return 1
    if ef[-1] < es[-1] and c1 < es[-1] and ef[-1] < ef[-4]:
        return -1
    return 0


def structure(candles, strength=3, lookback=120):
    """+1 si les 2 derniers sommets ET creux montent, -1 s'ils baissent, 0 sinon."""
    hs = [x["h"] for x in candles[-lookback:]][::-1]  # index 0 = dernière bougie close
    ls = [x["l"] for x in candles[-lookback:]][::-1]
    sh, sl = [], []
    for i in range(strength, len(hs) - strength):
        is_h = all(hs[i] > hs[i - k] and hs[i] >= hs[i + k] for k in range(1, strength + 1))
        is_l = all(ls[i] < ls[i - k] and ls[i] <= ls[i + k] for k in range(1, strength + 1))
        if is_h and len(sh) < 2:
            sh.append(hs[i])
        if is_l and len(sl) < 2:
            sl.append(ls[i])
        if len(sh) == 2 and len(sl) == 2:
            break
    if len(sh) < 2 or len(sl) < 2:
        return 0
    if sh[0] > sh[1] and sl[0] > sl[1]:
        return 1
    if sh[0] < sh[1] and sl[0] < sl[1]:
        return -1
    return 0


def analyze(m15, h1, h4, d1, c):
    closes = [x["c"] for x in m15]
    highs = [x["h"] for x in m15]
    lows = [x["l"] for x in m15]
    a15 = atr(highs, lows, closes, 14)
    r = rsi(closes, 14)
    mh = macd_hist(closes)
    ax, dp, dm = adx([x["h"] for x in h1], [x["l"] for x in h1], [x["c"] for x in h1], 14)
    if None in (a15[-1], r[-1], r[-2], mh[-1], mh[-2], ax[-1]):
        return None
    recent = [v for v in a15[-100:] if v is not None]
    vol_ratio = a15[-1] / (sum(recent) / len(recent)) if recent else 1.0
    pivot = (d1[-1]["h"] + d1[-1]["l"] + d1[-1]["c"]) / 3 if d1 else 0.0
    a = {"trend_h4": trend_of(h4, c["ema_tendance_rapide"], c["ema_tendance_lente"]),
         "trend_h1": trend_of(h1, c["ema_tendance_rapide"], c["ema_tendance_lente"]),
         "adx": ax[-1], "di_p": dp[-1], "di_m": dm[-1], "structure": structure(m15),
         "rsi": r[-1], "rsi_prev": r[-2], "macd": mh[-1], "macd_prev": mh[-2],
         "pivot": pivot, "close": closes[-1], "atr": a15[-1], "vol_ratio": vol_ratio}
    a["score"] = score(1, a, c)
    return a


def score(d, a, c):
    s = 2 if a["trend_h4"] == d else (1 if a["trend_h4"] == 0 else 0)
    s += 2 if a["trend_h1"] == d else (1 if a["trend_h1"] == 0 else 0)
    s += a["adx"] >= c["adx_min"]
    s += (a["di_p"] > a["di_m"]) if d == 1 else (a["di_m"] > a["di_p"])
    s += a["structure"] == d
    if d == 1:
        s += 50 < a["rsi"] < 75 and a["rsi"] > a["rsi_prev"]
        s += a["macd"] > a["macd_prev"]
        s += a["pivot"] > 0 and a["close"] > a["pivot"]
    else:
        s += 25 < a["rsi"] < 50 and a["rsi"] < a["rsi_prev"]
        s += a["macd"] < a["macd_prev"]
        s += a["pivot"] > 0 and a["close"] < a["pivot"]
    return int(s)


def pullback_signal(m15, c, atr_v):
    """Retourne le niveau de stop si la dernière bougie close est une reprise après un
    retour sur l'EMA rapide, sinon None."""
    closes = [x["c"] for x in m15]
    ef, es = ema(closes, c["ema_rapide"]), ema(closes, c["ema_lente"])
    n = c["pullback_bougies"]
    if len(m15) < n + 2 or None in (ef[-n], es[-1]):
        return None
    last, prev = m15[-1], m15[-2]
    rng = last["h"] - last["l"]
    if rng <= 0 or rng > 2.5 * atr_v or abs(last["c"] - last["o"]) < 0.4 * rng:
        return None
    touched, extreme = False, last["l"]
    for i in range(1, n + 1):
        if m15[-i]["l"] <= ef[-i]:
            touched = True
        extreme = min(extreme, m15[-i]["l"])
    if not touched:
        return None
    if not (last["c"] > last["o"] and last["c"] > ef[-1] and last["c"] > es[-1] and last["c"] > prev["h"]):
        return None
    return extreme - 0.2 * atr_v


def session_ok(c, now):
    if now.weekday() >= 5 or (now.weekday() == 4 and now.hour >= 16):
        return False
    return c["session_debut_gmt"] <= now.hour < c["session_fin_gmt"]


def txt(t):
    return {1: "haussière", -1: "baissière"}.get(t, "neutre")


# ---------------- passage ----------------
def run(ctx):
    st, cfg, broker, prices, src = ctx["st"], ctx["cfg"], ctx["broker"], ctx["prices"], ctx["src"]
    c = cfg["or"]
    mk = st["markets"]["or"]
    m15, price = src.kraken_ohlc(c["paire"], 15)
    prices[f"or:{SYM}"] = price
    a15 = atr([x["h"] for x in m15], [x["l"] for x in m15], [x["c"] for x in m15], 14)
    atr_v = a15[-1]
    chart = {"candles": m15[-120:], "tf": "bougies 15 min"}

    pos = mk["positions"].get(SYM)
    if pos and atr_v:
        manage(st, c, broker, pos, price, atr_v, chart)

    # Analyse et entrées : une fois par nouvelle bougie M15 close
    bar = m15[-1]["t"]
    if st["last_eval"].get("or_bar") == bar:
        return
    st["last_eval"]["or_bar"] = bar
    now = now_utc()
    if SYM in mk["positions"] or not atr_v or not session_ok(c, now):
        return
    if not risk.can_open(st, cfg, "or", ctx["buys_allowed"]):
        return
    stop = pullback_signal(m15, c, atr_v)
    if stop is None:
        return
    h1, _ = src.kraken_ohlc(c["paire"], 60)
    h4, _ = src.kraken_ohlc(c["paire"], 240)
    d1, _ = src.kraken_ohlc(c["paire"], 1440)
    a = analyze(m15, h1, h4, d1, c)
    if not a:
        return
    if a["trend_h4"] == -1 or a["trend_h1"] == -1:
        log(st, f"[or] pullback refusé : tendance baissière (H4 {txt(a['trend_h4'])}, H1 {txt(a['trend_h1'])})")
        return
    if not c["volatilite_min"] <= a["vol_ratio"] <= c["volatilite_max"]:
        log(st, f"[or] pullback refusé : volatilité anormale ({a['vol_ratio']:.2f}x)")
        return
    if a["score"] < c["score_min"]:
        log(st, f"[or] pullback refusé : score {a['score']}/10 (minimum {c['score_min']})")
        return

    dist = max(price - stop, c["stop_min_atr"] * atr_v)
    if dist > c["stop_max_atr"] * atr_v:
        log(st, f"[or] pullback refusé : stop trop large ({dist / atr_v:.1f} ATR)")
        return
    stop = price - dist
    qty = risk.position_size(st, cfg, "or", price, stop, prices, c["frais_pct"], c["slippage_pct"])
    if qty <= 0:
        return
    reason = (f"pullback haussier sur l'EMA{c['ema_rapide']} (M15), score {a['score']}/10 : "
              f"tendance H4 {txt(a['trend_h4'])}, H1 {txt(a['trend_h1'])}, ADX {a['adx']:.0f}, RSI {a['rsi']:.0f}")
    p = broker.buy("or", SYM, price, qty, c["frais_pct"], c["slippage_pct"], stop, reason,
                   extra={"name": NAME}, chart=chart)
    if p:
        p["last_price"] = price
        p["r"] = p["entry_price"] - stop
        p["target"] = p["entry_price"] + c["objectif_r"] * p["r"]


def manage(st, c, broker, pos, price, atr_v, chart):
    """Gestion de la position : stop, objectif, gain partiel, break-even, trailing, sorties."""
    pos["last_price"] = price
    pos["highest"] = max(pos["highest"], price)
    entry = pos["entry_price"]
    r = pos.get("r") or (entry - pos["initial_stop"])
    if r <= 0:
        r = c["stop_min_atr"] * atr_v
    fee, slip = c["frais_pct"], c["slippage_pct"]
    now = now_utc()

    if price <= pos["stop"]:
        if pos["stop"] > entry:
            why = "stop suiveur touché (gain sécurisé)"
        elif pos["stop"] >= entry - 0.01 * r:
            why = "stop au point d'entrée touché"
        else:
            why = "stop-loss touché (-1R)"
        broker.sell("or", SYM, price, fee, slip, why, chart=chart)
        return
    target = pos.get("target") or (entry + c["objectif_r"] * r)
    if price >= target:
        broker.sell("or", SYM, price, fee, slip, f"objectif final atteint (+{c['objectif_r']:g}R)", chart=chart)
        return
    if now.weekday() == 4 and now.hour >= 20:
        broker.sell("or", SYM, price, fee, slip, "fermeture avant le week-end", chart=chart)
        return

    gain = price - entry
    if not pos["tp_done"] and gain >= c["tp_partiel_r"] * r:
        broker.sell("or", SYM, price, fee, slip, f"gain partiel à +{gain / r:.1f}R", fraction=c["tp_partiel_part"], chart=chart)
        pos["tp_done"] = True
        pos["stop"] = max(pos["stop"], entry + c["break_even_r"] * r)
        log(st, f"[or] stop remonté à l'entrée (+{c['break_even_r']:g}R) : trade sécurisé")
    if pos["tp_done"]:
        trail = price - c["trailing_atr"] * atr_v
        if trail > pos["stop"] and trail >= entry:
            pos["stop"] = trail
        return

    opened = pos["opened"]
    from datetime import datetime, timezone
    age_bars = (now - datetime.strptime(opened, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 900
    if age_bars >= c["sortie_temps_bougies"]:
        broker.sell("or", SYM, price, fee, slip,
                    f"sortie par le temps ({age_bars:.0f} bougies sans atteindre +{c['tp_partiel_r']:g}R)", chart=chart)
