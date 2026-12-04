"""Climat de marché : réduit automatiquement la mise quand les conditions sont mauvaises.

  - indice peur/avidité crypto (alternative.me) : < 20 (panique) ou > 80 (euphorie) -> mise réduite
  - tendance de SOL (cours sous sa moyenne à 20 jours) -> mise réduite sur les memecoins Solana
Le multiplicateur reste entre 0,4 et 1,0 : le bot ralentit, il ne s'arrête pas (les coupe-circuits s'en chargent).
"""
from .indicators import ema
from .state import iso, now_utc


def climate(st, src, force=False):
    c = st.get("climate")
    if c and not force:
        age = (now_utc() - __import__("datetime").datetime.strptime(c["t"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=__import__("datetime").timezone.utc)).total_seconds()
        if age < 1800:
            return c
    mult, notes = 1.0, []
    fng = None
    try:
        fng = src.fear_greed()
        if fng < 20:
            mult *= 0.6
            notes.append(f"panique ({fng})")
        elif fng > 80:
            mult *= 0.8
            notes.append(f"euphorie ({fng})")
    except Exception:  # noqa: BLE001
        pass
    sol = None
    try:
        res = src.kraken_ohlc("SOLUSD", 1440)
        closes = [k["c"] for k in (res[0] if isinstance(res, tuple) else res)]
        sol = closes[-1] / ema(closes, 20)[-1] - 1
        if sol < 0:
            mult *= 0.7
            notes.append(f"SOL sous sa moyenne ({sol * 100:+.1f} %)")
    except Exception:  # noqa: BLE001
        pass
    mult = max(0.4, min(1.0, mult))
    label = "favorable" if mult >= 0.99 else ("prudent" if mult >= 0.6 else "défensif")
    st["climate"] = {"t": iso(), "fng": fng, "sol_vs_ema20": sol, "mult": round(mult, 2), "label": label, "notes": notes}
    return st["climate"]
