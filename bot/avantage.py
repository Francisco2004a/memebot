"""⚖️ Ce bot a-t-il un avantage ? Comparaison à trois références bêtes.

Un bot de trading n'a d'intérêt que s'il bat des stratégies qui ne demandent aucun travail.
On en mesure trois, sur la même période et avec les mêmes frais :
  1. acheter au hasard parmi les jetons qu'il a vus, avec ses propres règles de sortie
  2. garder du bitcoin et ne plus y toucher
  3. ne rien faire du tout

Si le bot n'en bat aucune, il n'a pas d'avantage, et ça doit s'afficher. Une stratégie sans
avantage se réduit ou s'arrête ; elle ne s'optimise pas.

Précaution de lecture : la moyenne est tirée par quelques très gros gains, la médiane dit ce
qui arrive au trade ordinaire. Les deux sont affichées, et c'est la médiane qui tranche.
"""
import json
import os
import statistics

from .state import iso

PATH = os.path.join("data", "avantage.json")
MIN_TRADES = 20


def _stats(valeurs):
    if not valeurs:
        return None
    return {"n": len(valeurs), "moyenne": round(statistics.mean(valeurs), 2),
            "mediane": round(statistics.median(valeurs), 2),
            "gagnants": round(sum(1 for v in valeurs if v > 0) / len(valeurs), 3)}


def mesure(st, reg=None, marche="memecoins"):
    """Le bot contre les trois références. Tout est en % de la mise, frais compris."""
    trades = [t for t in st.get("closed_trades", []) if t.get("market") == marche]
    bot = _stats([t.get("pnl_pct") or 0 for t in trades])
    hasard = None
    if reg:
        ech = []
        for f, a in (reg.get("agg") or {}).items():
            if f != "acheté":
                ech += list(a.get("ech") or [])
        hasard = _stats(ech)
    h = [p for p in st.get("equity_history", []) if p.get("btc")]
    btc = total = None
    if len(h) >= 3:
        btc = round((h[-1]["btc"] / h[0]["btc"] - 1) * 100, 2)
        total = round((h[-1]["total"] / h[0]["total"] - 1) * 100, 2)
    verdicts = []
    if bot and hasard and bot["n"] >= MIN_TRADES and hasard["n"] >= MIN_TRADES:
        verdicts.append(("le hasard parmi les jetons vus", bot["mediane"] - hasard["mediane"],
                         f"{bot['mediane']:+.1f} % contre {hasard['mediane']:+.1f} % par trade (médiane)"))
    if btc is not None:
        verdicts.append(("garder du bitcoin", total - btc, f"{total:+.2f} % contre {btc:+.2f} % sur la période"))
        verdicts.append(("ne rien faire", total - 0.0, f"{total:+.2f} % contre 0,00 %"))
    gagnees = sum(1 for _, ecart, _ in verdicts if ecart > 0)
    return {"maj": iso(), "marche": marche, "bot": bot, "hasard": hasard, "btc": btc,
            "bot_periode": total, "verdicts": [{"contre": c, "ecart": round(ec, 2), "detail": d}
                                               for c, ec, d in verdicts],
            "battues": gagnees, "total": len(verdicts),
            "conclusion": conclusion(gagnees, len(verdicts), bot)}


def conclusion(gagnees, total, bot):
    if not total or not bot or bot["n"] < MIN_TRADES:
        return "Pas encore assez de trades pour conclure quoi que ce soit."
    if gagnees == 0:
        return ("Ce bot ne bat aucune des trois références. Rien ne prouve qu'il ait un avantage : "
                "sur cette période, ne rien faire aurait rapporté davantage.")
    if gagnees < total:
        return (f"Ce bot bat {gagnees} référence sur {total}. C'est un début, pas une preuve : "
                "il faut que ça tienne sur plus de trades.")
    return ("Ce bot bat les trois références. À confirmer sur une période plus longue avant "
            "d'en tirer la moindre conclusion.")


def load(path=None):
    try:
        with open(path or PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(res, path=None):
    path = path or PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
