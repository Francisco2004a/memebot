"""🔬 Le laboratoire : et si le bot avait réglé ses sorties autrement ?

Chaque trade clos garde la courbe de prix qu'il a réellement vécue (bot/pricelog.py). On peut
donc rejouer TOUS les trades passés avec d'autres réglages de sortie et voir ce que ça aurait
donné — sans rien risquer, sur des données vraies et non simulées.

Ce que ça ne dit pas : la courbe n'a qu'une poignée de points, les mèches entre deux relevés
sont invisibles, et changer les sorties aurait parfois changé les achats suivants (le capital
n'aurait pas été libre au même moment). C'est un indice solide, pas une prédiction.

Fichier : data/labo.json — recalculé par le cerveau à chaque passage.
"""
import json
import os

from .state import iso

PATH = os.path.join("data", "labo.json")
MIN_TRADES = 8                       # en dessous, on n'affiche même pas la grille
MIN_POUR_AGIR = 20                   # en dessous, on regarde mais on ne change rien
STOPS = (12, 16, 20, 25, 30, 40, 55)         # en %
TPS = (25, 40, 60, 100, 180, None)           # None = on ne prend jamais de bénéfice partiel
TRAILS = (12, 18, 25, 35)                    # en %


def creux(h):
    """Jusqu'où le prix a pu descendre ENTRE deux relevés.

    La courbe n'a qu'un point par minute : une mèche peut toucher le stop sans qu'on la voie.
    Sans correction, un stop serré paraîtrait toujours meilleur qu'il ne l'est. On suppose donc
    entre deux points un creux proportionnel à l'agitation habituelle du jeton (la moitié du
    saut médian), ce qui met tous les niveaux de stop sur un pied d'égalité.
    """
    sauts = sorted(abs(h[i] / h[i - 1] - 1) for i in range(1, len(h)) if h[i - 1] > 0)
    return (sauts[len(sauts) // 2] / 2) if sauts else 0.0


def rejoue(trade, stop_pct, tp_pct, trail_pct, part=0.5):
    """Rejoue un trade sur sa vraie courbe avec d'autres sorties. Retourne le résultat en %.

    Reproduit aussi ce qui n'a rien à voir avec les réglages : si le jeton a cessé d'être
    échangé, la position part à moitié prix comme dans la vraie vie, sinon le laboratoire
    annoncerait des gains que le bot n'aurait jamais pu encaisser.
    """
    h = [p for _, p in (trade.get("hist") or []) if p and p > 0]
    entry = trade.get("entry") or 0
    if entry <= 0 or len(h) < 3:
        return None
    marge = creux(h)
    mort = "aucun échange" in str(trade.get("reason_out") or "")
    stop, qty, realise, high, moitie = entry * (1 - stop_pct / 100), 1.0, 0.0, entry, False
    for p in h[1:]:
        bas = p * (1 - marge)                    # creux supposé entre les deux relevés
        if bas <= stop:
            realise += qty * (stop / entry - 1) * 100
            qty = 0.0
            break
        if tp_pct and not moitie and p >= entry * (1 + tp_pct / 100):
            realise += part * tp_pct
            qty -= part
            moitie = True
            stop = max(stop, entry)              # stop remonté à l'entrée
        high = max(high, p)
        if moitie:
            stop = max(stop, high * (1 - trail_pct / 100))
    if qty > 0:
        fin = h[-1] * (0.5 if mort else 1.0)
        realise += qty * (fin / entry - 1) * 100
    frais = 2 * (float(trade.get("fees") or 0) / max(float(trade.get("cost") or 1), 1e-9) * 100)
    return realise - frais


def grille(trades, marche=None, cur=None):
    """Teste toutes les combinaisons de sorties sur les trades qui ont une courbe.
    Les réglages actuels sont toujours inclus, pour pouvoir comparer à l'existant."""
    ok = [t for t in trades if t.get("hist") and (marche is None or t.get("market") == marche)]
    if len(ok) < MIN_TRADES:
        return {"trades": len(ok), "combinaisons": [], "reel": None}
    cur = cur or {}
    stops = sorted({*STOPS, cur.get("stop")} - {None})
    tps = sorted({*[t for t in TPS if t], cur.get("tp")} - {None}) + [None]
    trails = sorted({*TRAILS, cur.get("trail")} - {None})
    reel = sum(t.get("pnl_pct") or 0 for t in ok) / len(ok)
    out = []
    for s in stops:
        for tp in tps:
            for tr in trails:
                if tp is None and tr != trails[0]:
                    continue                      # sans bénéfice partiel, le trailing ne sert pas
                res = [rejoue(t, s, tp, tr) for t in ok]
                res = [r for r in res if r is not None]
                if len(res) < MIN_TRADES:
                    continue
                moy = sum(res) / len(res)
                out.append({"stop": s, "tp": tp, "trail": tr, "moyenne": round(moy, 2),
                            "gagnants": round(sum(1 for r in res if r > 0) / len(res), 3),
                            "pire": round(min(res), 1), "meilleur": round(max(res), 1)})
    out.sort(key=lambda d: -d["moyenne"])
    return {"trades": len(ok), "reel": round(reel, 2), "combinaisons": out}


def actuel(cfg, marche):
    c = cfg.get(marche) or {}
    return {"stop": c.get("stop_pct"), "tp": c.get("tp_partiel_pct"), "trail": c.get("trailing_pct")}


def analyse(st, cfg, marches=("memecoins", "lancements")):
    """Le rapport complet, marché par marché."""
    res = {"maj": iso(), "marches": {}}
    for m in marches:
        cur = actuel(cfg, m)
        g = grille(st.get("closed_trades", []), m, cur)
        g["actuel"] = cur
        if g["combinaisons"]:
            g["ecart_controle"] = None
            cur = g["actuel"]
            proche = [d for d in g["combinaisons"]
                      if d["stop"] == cur["stop"] and d["tp"] == cur["tp"] and d["trail"] == cur["trail"]]
            g["actuel_mesure"] = proche[0] if proche else None
            g["meilleur"] = g["combinaisons"][0]
            if g.get("actuel_mesure") and g.get("reel") is not None:
                # écart entre ce que le laboratoire prédit avec les réglages actuels et la réalité
                g["ecart_controle"] = round(g["actuel_mesure"]["moyenne"] - g["reel"], 2)
            g["combinaisons"] = g["combinaisons"][:12]
        res["marches"][m] = g
    return res


def load(path=None):
    try:
        with open(path or PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"marches": {}}


def save(res, path=None):
    path = path or PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))


def propositions(res, cfg, busy=(), maxi=1, marge=3.0):
    """Les réglages de sortie nettement meilleurs que les actuels, au format du cerveau."""
    out = []
    for m, g in (res.get("marches") or {}).items():
        best, cur = g.get("meilleur"), g.get("actuel_mesure")
        if not best or not cur or best["moyenne"] - cur["moyenne"] < marge:
            continue
        if g.get("trades", 0) < MIN_POUR_AGIR:
            continue        # trop peu de trades rejoués : on regarde, on ne touche à rien
        for cle, param in (("stop", "stop_pct"), ("tp", "tp_partiel_pct"), ("trail", "trailing_pct")):
            if best[cle] is None or (m, param) in busy:
                continue
            avant = (cfg.get(m) or {}).get(param)
            if not isinstance(avant, (int, float)) or abs(best[cle] - avant) < max(abs(avant) * 0.08, 0.5):
                continue
            out.append({"section": m, "parametre": param, "valeur": best[cle], "avant": avant,
                        "raison": f"laboratoire : rejoué sur {g['trades']} vrais trades, "
                                  f"ce réglage fait {best['moyenne']:+.1f} % par trade contre "
                                  f"{cur['moyenne']:+.1f} % aujourd'hui",
                        "source": "laboratoire"})
    out.sort(key=lambda c: -abs(c["valeur"] - c["avant"]) / max(abs(c["avant"]), 1))
    return out[:maxi]
