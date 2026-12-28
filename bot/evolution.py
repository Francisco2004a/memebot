"""🧬 L'évolution : sélection naturelle des stratégies memecoins.

Une population de génomes (des jeux de réglages) est notée sur le jeu de données que la
mémoire des regrets a construit à partir du vrai live (bot/regrets.py) : pour chaque token
observé, un génome décide s'il l'aurait acheté avec SES seuils, puis on simule la sortie
avec SES règles. Son score est le gain moyen par trade.

Chaque génération : les 3 meilleurs survivent, se croisent et mutent pour en refaire 8, les
autres meurent. Le champion est ensuite proposé au cerveau comme expérience — et le cerveau
sait déjà la tester en vrai puis l'annuler si ça ne marche pas. La boucle est fermée :
observer -> rejouer -> évoluer -> tester en vrai -> verdict.

Garde-fous : les gènes restent dans les bornes de brain.TUNABLE, un génome doit avoir pris au
moins TRADES_MIN trades sur le jeu de données pour être noté (sinon « ne rien acheter » gagnerait),
et rien n'est appliqué sans passer par le cerveau (qui annule ce qui ne marche pas).

Honnêteté : le jeu de données ne contient que les tokens que le bot a VUS, et seulement 3 prix
par token. L'évolution optimise donc sur une image approximative du passé. C'est un générateur
d'idées, pas une machine à vérités.

Fichier : data/evolution.json
Lancement : inclus dans bot/brain.py (nouvelle génération au plus toutes les 6 h)
"""
import json
import os
import random

from . import regrets
from .state import iso

PATH = os.path.join("data", "evolution.json")
TAILLE = 8                 # taille de la population
SURVIVANTS = 3
TRADES_MIN = 5             # minimum de trades sur le jeu de données pour être noté
OBS_MIN = 40               # on n'évolue pas avant d'avoir assez d'observations
INTERVALLE_H = 6

# gène -> (min, max, entier ?) — toujours un sous-ensemble de brain.TUNABLE
GENES = {
    "liquidite_min_usd": (15000, 150000, True),
    "age_max_heures": (6, 168, True),
    "age_min_heures": (0.05, 6, False),
    "hausse_h1_max_pct": (20, 150, True),
    "ratio_achats_ventes_min": (1.0, 2.5, False),
    "acceleration_volume_min": (1.0, 3.0, False),
    "stop_pct": (10, 35, True),
    "tp_partiel_pct": (20, 100, True),
    "trailing_pct": (10, 35, True),
}
ENTREE = ("liquidite_min_usd", "age_max_heures", "age_min_heures", "hausse_h1_max_pct",
          "ratio_achats_ventes_min", "acceleration_volume_min")


def clamp(gene, v):
    lo, hi, ent = GENES[gene]
    v = max(lo, min(hi, v))
    return int(round(v)) if ent else round(v, 2)


def empty():
    return {"generation": 0, "pop": [], "histoire": [], "champion": None, "maj": iso(), "dernier_ms": 0}


def load(path=None):
    path = path or PATH
    try:
        with open(path, encoding="utf-8") as f:
            evo = json.load(f)
    except (OSError, ValueError):
        return empty()
    if not isinstance(evo, dict):
        return empty()
    for k, v in empty().items():
        evo.setdefault(k, v)
    return evo


def save(evo, path=None):
    path = path or PATH
    evo["maj"] = iso()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(evo, f, ensure_ascii=False, separators=(",", ":"))


def genome_depart(cfg_mc):
    """Le génome n°1 : les réglages actuels du bot (l'ancêtre commun)."""
    return {g: clamp(g, float(cfg_mc.get(g, GENES[g][0]))) for g in GENES}


def mutate(genes, rng, force=1):
    out = dict(genes)
    for g in rng.sample(list(GENES), k=max(1, min(2, force))):
        lo, hi, _ = GENES[g]
        amp = (hi - lo) * 0.15
        out[g] = clamp(g, out[g] + rng.uniform(-amp, amp))
    return out


def croiser(a, b, rng):
    return {g: (a if rng.random() < 0.5 else b)[g] for g in GENES}


def achete(genes, met):
    """Ce génome aurait-il acheté ce token ? (mêmes filtres que la stratégie, avec SES seuils)"""
    try:
        return (met.get("liq", 0) >= genes["liquidite_min_usd"]
                and genes["age_min_heures"] <= met.get("age_h", -1) <= genes["age_max_heures"]
                and met.get("accel", 0) >= genes["acceleration_volume_min"]
                and met.get("ratio", 0) >= genes["ratio_achats_ventes_min"]
                and 0 <= met.get("ch1", -999) <= genes["hausse_h1_max_pct"])
    except (TypeError, KeyError):
        return False


def noter(genes, replay, cfg_mc):
    """Rejoue le jeu de données : retourne (score = gain moyen % par trade, nb de trades)."""
    res = []
    rules = dict(cfg_mc, stop_pct=genes["stop_pct"], tp_partiel_pct=genes["tp_partiel_pct"],
                 trailing_pct=genes["trailing_pct"])
    for x in replay:
        if not achete(genes, x.get("met") or {}):
            continue
        r = regrets.simulate(x.get("px", 0), x.get("path") or [], rules)
        if r is not None:
            res.append(r)
    if len(res) < TRADES_MIN:
        return None, len(res)
    return round(sum(res) / len(res), 2), len(res)


def generation(evo, replay, cfg_mc, seed=None):
    """Une génération : noter, garder les meilleurs, croiser, muter. Modifie evo sur place."""
    rng = random.Random(seed)
    pop = list(evo.get("pop") or [])
    if not pop:
        base = genome_depart(cfg_mc)
        pop = [{"id": "A0", "genes": base, "ne": 0, "parents": []}]
        for i in range(1, TAILLE):
            pop.append({"id": f"A{i}", "genes": mutate(base, rng, 2), "ne": 0, "parents": ["A0"]})
    for ind in pop:
        ind["score"], ind["trades"] = noter(ind["genes"], replay, cfg_mc)
    classe = sorted(pop, key=lambda i: (i["score"] is not None, i["score"] or -1e9, i["trades"]), reverse=True)
    parents = [i for i in classe if i["score"] is not None][:SURVIVANTS] or classe[:1]
    gen = evo["generation"] + 1
    enfants = []
    for k in range(TAILLE - len(parents)):
        a, b = rng.choice(parents), rng.choice(parents)
        enfants.append({"id": f"G{gen}-{k + 1}", "ne": gen,
                        "parents": sorted({a["id"], b["id"]}),
                        "genes": mutate(croiser(a["genes"], b["genes"], rng), rng, 1 + k % 2),
                        "score": None, "trades": 0})
    evo["pop"] = parents + enfants
    evo["generation"] = gen
    best = parents[0]
    evo["champion"] = {"id": best["id"], "genes": best["genes"], "score": best["score"],
                       "trades": best["trades"], "generation": gen}
    evo["histoire"].append({"gen": gen, "score": best["score"], "trades": best["trades"],
                            "id": best["id"], "obs": len(replay), "t": iso()})
    evo["histoire"] = evo["histoire"][-60:]
    return evo


def maybe_run(reg, cfg, now_ms, path=None, seed=None):
    """Nouvelle génération si assez d'observations et au plus toutes les INTERVALLE_H heures."""
    evo = load(path)
    replay = [x for x in (reg.get("replay") or []) if x.get("path") and x.get("px")]
    if len(replay) < OBS_MIN or now_ms - evo.get("dernier_ms", 0) < INTERVALLE_H * 3_600_000:
        return evo, False
    generation(evo, replay, cfg["memecoins"], seed)
    evo["dernier_ms"] = int(now_ms)
    save(evo, path)
    return evo, True


def proposals(evo, cfg, busy=(), maxi=1):
    """Les gènes du champion qui diffèrent nettement des réglages actuels, au format du cerveau."""
    champion = evo.get("champion") or {}
    if champion.get("score") is None:
        return []        # aucun génome n'a assez de trades rejoués : rien à proposer
    champ = champion.get("genes") or {}
    busy = {p for s, p in busy if s == "memecoins"}
    out = []
    for g, v in champ.items():
        if g in busy:
            continue
        cur = cfg.get("memecoins", {}).get(g)
        if cur is None or not isinstance(cur, (int, float)):
            continue
        if abs(v - cur) < max(abs(cur) * 0.08, 0.01):      # trop proche : rien à apprendre
            continue
        out.append({"section": "memecoins", "parametre": g, "valeur": v, "avant": cur,
                    "raison": f"évolution génération {evo.get('generation', 0)} : le génome "
                              f"{champion.get('id', '?')} fait {champion.get('score', 0):+.1f} % par trade "
                              f"sur {champion.get('trades', 0)} trades rejoués",
                    "source": "évolution"})
    out.sort(key=lambda c: -abs(c["valeur"] - c["avant"]) / max(abs(c["avant"]), 1))
    return out[:maxi]
