"""Indicateurs techniques simples, sans dépendance externe."""


def ema(values, period):
    """Moyenne mobile exponentielle. Retourne une liste de même longueur (None au début)."""
    out = [None] * len(values)
    if len(values) < period:
        return out
    k = 2 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def sma(values, period):
    out = [None] * len(values)
    for i in range(period - 1, len(values)):
        out[i] = sum(values[i - period + 1:i + 1]) / period
    return out


def rsi(closes, period=14):
    """RSI de Wilder."""
    out = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    avg_g, avg_l = gains / period, losses / period
    out[period] = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
        out[i] = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)
    return out


def atr(highs, lows, closes, period=14):
    """Average True Range de Wilder."""
    n = len(closes)
    out = [None] * n
    if n <= period:
        return out
    trs = [highs[0] - lows[0]]
    for i in range(1, n):
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    prev = sum(trs[1:period + 1]) / period
    out[period] = prev
    for i in range(period + 1, n):
        prev = (prev * (period - 1) + trs[i]) / period
        out[i] = prev
    return out


def crossed_up_recently(fast, slow, lookback):
    """Vrai si fast est passé au-dessus de slow dans les `lookback` dernières bougies
    et est toujours au-dessus maintenant."""
    n = len(fast)
    if n < 2 or fast[-1] is None or slow[-1] is None or fast[-1] <= slow[-1]:
        return False
    for i in range(max(1, n - lookback), n):
        a0, b0, a1, b1 = fast[i - 1], slow[i - 1], fast[i], slow[i]
        if None in (a0, b0, a1, b1):
            continue
        if a0 <= b0 and a1 > b1:
            return True
    return False


def adx(highs, lows, closes, period=14):
    """ADX de Wilder. Retourne (adx, di_plus, di_moins), listes de même longueur (None au début)."""
    n = len(closes)
    out_adx, out_p, out_m = [None] * n, [None] * n, [None] * n
    if n <= 2 * period:
        return out_adx, out_p, out_m
    tr, pdm, mdm = [0.0], [0.0], [0.0]
    for i in range(1, n):
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        pdm.append(up if up > down and up > 0 else 0.0)
        mdm.append(down if down > up and down > 0 else 0.0)
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    atr_s, p_s, m_s = sum(tr[1:period + 1]), sum(pdm[1:period + 1]), sum(mdm[1:period + 1])
    dxs = []
    for i in range(period, n):
        if i > period:
            atr_s = atr_s - atr_s / period + tr[i]
            p_s = p_s - p_s / period + pdm[i]
            m_s = m_s - m_s / period + mdm[i]
        di_p = 100 * p_s / atr_s if atr_s else 0.0
        di_m = 100 * m_s / atr_s if atr_s else 0.0
        out_p[i], out_m[i] = di_p, di_m
        dxs.append(100 * abs(di_p - di_m) / (di_p + di_m) if di_p + di_m else 0.0)
        if len(dxs) == period:
            out_adx[i] = sum(dxs) / period
        elif len(dxs) > period:
            out_adx[i] = (out_adx[i - 1] * (period - 1) + dxs[-1]) / period
    return out_adx, out_p, out_m


def macd_hist(closes, fast=12, slow=26, signal=9):
    """Histogramme MACD (MACD - signal). Liste de même longueur (None au début)."""
    ef, es = ema(closes, fast), ema(closes, slow)
    line = [a - b if a is not None and b is not None else None for a, b in zip(ef, es)]
    start = next((i for i, v in enumerate(line) if v is not None), None)
    out = [None] * len(closes)
    if start is None:
        return out
    sig = ema(line[start:], signal)
    for k, v in enumerate(sig):
        if v is not None:
            out[start + k] = line[start + k] - v
    return out
