"""Téléchargement d'historique long pour le backtest (sources gratuites, sans clé).

- Cryptos : Coinbase Exchange (bougies 1h sur 2 ans, regroupées en 4h et en daily)
- Actions : Yahoo Finance (daily sur 5 ans)
"""
import time
from datetime import datetime, timezone

from .http import SourceError, get_json


def coinbase_hourly(product, days):
    """Bougies 1h de Coinbase, triées par date. product = 'BTC-USD'."""
    end = int(time.time()) // 3600 * 3600
    start = end - days * 86400
    out = {}
    t = start
    step = 300 * 3600  # 300 bougies max par requête
    while t < end:
        t2 = min(t + step, end)
        rows = get_json(f"https://api.exchange.coinbase.com/products/{product}/candles",
                        {"granularity": 3600,
                         "start": datetime.fromtimestamp(t, timezone.utc).isoformat(),
                         "end": datetime.fromtimestamp(t2, timezone.utc).isoformat()})
        if isinstance(rows, dict):
            raise SourceError(f"Coinbase {product}: {rows.get('message')}")
        for r in rows:  # [time, low, high, open, close, volume]
            out[int(r[0])] = dict(t=int(r[0]), o=float(r[3]), h=float(r[2]), l=float(r[1]),
                                  c=float(r[4]), v=float(r[5]))
        t = t2
        time.sleep(0.15)  # rester sous la limite de requêtes
    return [out[k] for k in sorted(out)]


def aggregate(candles, seconds):
    """Regroupe des bougies (1h) en bougies plus longues (4h = 14400, 1j = 86400)."""
    groups = {}
    for c in candles:
        k = c["t"] // seconds * seconds
        g = groups.get(k)
        if g is None:
            groups[k] = dict(t=k, o=c["o"], h=c["h"], l=c["l"], c=c["c"], v=c["v"])
        else:
            g["h"] = max(g["h"], c["h"])
            g["l"] = min(g["l"], c["l"])
            g["c"] = c["c"]
            g["v"] += c["v"]
    return [groups[k] for k in sorted(groups)]


def yahoo_history(symbol, rng="5y"):
    data = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                    {"range": rng, "interval": "1d"})
    res = (data.get("chart") or {}).get("result")
    if not res:
        raise SourceError(f"Yahoo {symbol}: pas de données")
    res = res[0]
    q = res["indicators"]["quote"][0]
    out = []
    for i, t in enumerate(res.get("timestamp", [])):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        out.append(dict(t=int(t), o=o, h=h, l=l, c=c, v=q["volume"][i] or 0))
    return out
