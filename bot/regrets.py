"""🧪 La mémoire des regrets : apprendre des tokens que le bot n'a PAS achetés.

Le bot ne prend que quelques dizaines de positions, mais il voit passer des milliers de
tokens. Chaque refus est une décision, et une décision peut être une erreur. Ici on garde
la trace de chaque token examiné (acheté ou refusé, avec le filtre EXACT qui a dit non),
puis on revient voir son prix à +1 h, +6 h et +24 h, et on calcule ce que le trade AURAIT
rendu avec nos vraies règles de sortie.

Résultat : pour chaque filtre, un REGRET en dollars (manque à gagner) ou une PERTE ÉVITÉE.
Un bon filtre a un regret négatif : il nous fait gagner de l'argent en disant non.

Honnêteté sur la méthode : on n'observe que 3 prix, donc les mèches entre deux points sont
invisibles. Les résultats simulés sont des estimations prudentes, pas des certitudes. Et le
total en dollars suppose qu'on aurait pu prendre TOUS ces tokens, ce qui est faux (le capital
est limité) : c'est un ordre de grandeur, utile pour comparer les filtres entre eux.

Fichier : data/regrets.json
  pending : {mint: observation} en attente de ses relevés de prix (≤ MAX_PENDING)
  agg     : {filtre: {n, somme %, gains, pertes, échantillon}} — résumé permanent
  replay  : les dernières observations résolues (métriques + chemin de prix).
            C'est un jeu de données de backtest construit sur du vrai live : bot/evolution.py
            s'en sert pour faire évoluer les stratégies.
"""
import json
import os

from .state import iso

PATH = os.path.join("data", "regrets.json")
STEPS = (1, 6, 24)            # heures après la décision
MAX_PENDING = 1200
MAX_REPLAY = 500
MAX_SAMPLE = 60               # résultats gardés par filtre (pour la médiane)
MAX_NEW_PER_PASS = 40

FILTERS = ("liquidité", "âge", "volume 1h", "accélération volume", "achats/ventes",
           "hausse 1h", "5 min", "FDV/liquidité")


def filter_key(label):
    """« liquidité 12000$ » -> « liquidité » (nom de filtre stable pour les statistiques)."""
    s = str(label or "").strip()
    for f in FILTERS:
        if s.lower().startswith(f.lower()):
            return f
    low = s.lower()
    if "rugcheck" in low or "lp verrouillée" in low:
        return "sécurité RugCheck"
    if "aller-retour" in low:
        return "taxe / honeypot"
    if "impossible" in low or "absent" in low:
        return "vérification impossible"
    return s[:28] or "inconnu"


VERSION = 2       # 2 = agrégats recalculés après le correctif des prix aberrants


def empty():
    return {"pending": {}, "agg": {}, "replay": [], "maj": iso(), "v": VERSION}


def load(path=None):
    path = path or PATH
    try:
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError):
        return empty()
    if not isinstance(r, dict):
        return empty()
    ancienne = r.get("v", 1)      # à lire AVANT les valeurs par défaut, qui posent déjà v
    for k, v in empty().items():
        r.setdefault(k, v)
    if ancienne < VERSION:
        # une fois pour toutes : les anciens agrégats contenaient des prix aberrants
        import yaml
        try:
            with open("config.yaml", encoding="utf-8") as f:
                mc = yaml.safe_load(f)["memecoins"]
            rebuild(r, mc)
        except Exception:  # noqa: BLE001
            r["agg"] = {}
        r["v"] = VERSION
        save(r, path)
    return r


def save(reg, path=None):
    path = path or PATH
    reg["maj"] = iso()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def observe(reg, mint, name, price, now_ms, label, metrics, achete=False):
    """Note une décision. Le premier passage gagne : un token n'est observé qu'une fois."""
    if not mint or price <= 0:
        return False
    p = reg["pending"]
    if mint in p or any(x.get("m") == mint for x in reg["replay"][-250:]):
        return False
    if len(p) >= MAX_PENDING:
        return False
    p[mint] = {"m": mint, "n": str(name)[:16], "t": int(now_ms), "px": float(f"{price:.10g}"),
               "f": "acheté" if achete else filter_key(label),
               "d": str(label)[:40], "met": {k: round(float(v), 4) for k, v in (metrics or {}).items()},
               "path": [None] * len(STEPS)}
    return True


def due(reg, now_ms):
    """Tokens dont le prochain relevé de prix est arrivé à échéance."""
    out = []
    for mint, x in reg["pending"].items():
        for i, h in enumerate(STEPS):
            if x["path"][i] is None:
                if now_ms - x["t"] >= h * 3_600_000:
                    out.append(mint)
                break
    return out


def resolve(reg, src, now_ms, cfg_mc, max_per_run=60, log=None):
    """Relève les prix dus, puis clôture les observations complètes (simulation + agrégat)."""
    mints = due(reg, now_ms)[:max_per_run]
    if not mints:
        return 0
    try:
        pairs = src.dex_best_pairs(mints)
    except Exception as exc:  # noqa: BLE001
        if log:
            log(f"[regrets] relevé de prix indisponible ({exc})")
        return 0
    done = 0
    for mint in mints:
        x = reg["pending"].get(mint)
        if not x:
            continue
        p = pairs.get(mint)
        try:
            price = float((p or {}).get("priceUsd") or 0)
        except (TypeError, ValueError):
            price = 0.0
        for i, h in enumerate(STEPS):
            if x["path"][i] is None:
                if now_ms - x["t"] >= h * 3_600_000:
                    x["path"][i] = float(f"{price:.10g}")   # 0 = token disparu (perte totale)
                break
        if all(v is not None for v in x["path"]) or (x["path"][0] == 0):
            close(reg, x, cfg_mc)
            done += 1
    return done


def close(reg, x, cfg_mc):
    """Sort une observation de l'attente : simulation, agrégat par filtre, jeu de données."""
    res = simulate(x["px"], x["path"], cfg_mc)
    x["res"] = None if res is None else round(res, 2)
    a = reg["agg"].setdefault(x["f"], {"n": 0, "somme": 0.0, "gains": 0.0, "pertes": 0.0, "ech": []})
    if res is not None:
        a["n"] += 1
        a["somme"] = round(a["somme"] + res, 2)
        if res > 0:
            a["gains"] = round(a["gains"] + res, 2)
        else:
            a["pertes"] = round(a["pertes"] + res, 2)
        a["ech"] = (a["ech"] + [round(res, 1)])[-MAX_SAMPLE:]
    reg["replay"].append(x)
    del reg["replay"][:-MAX_REPLAY]
    reg["pending"].pop(x["m"], None)


MAX_RATIO = 200      # au-delà, c'est un prix erroné de l'API, pas un vrai mouvement
MAX_GAIN = 1000.0    # plafond du résultat simulé, en % : un seul point faux ne doit pas tout fausser


def clean_path(price, path):
    """Écarte les prix manifestement faux.

    DexScreener renvoie parfois le prix d'une autre paire pour le même jeton : on a vu
    0.0000431 -> 0.565 -> 0.0000606, soit un x13000 puis un retour. Pris au sérieux, un
    seul de ces points donnait +2 200 000 % et noyait toutes les statistiques.
    Un point hors de [entrée/200, entrée x200] est donc ignoré (0 reste « disparu »).
    """
    out = []
    for p in (path or []):
        if p is None or p == 0:
            out.append(p)
            continue
        try:
            p = float(p)
        except (TypeError, ValueError):
            out.append(None)
            continue
        out.append(None if (p > price * MAX_RATIO or p < price / MAX_RATIO) else p)
    return out


def simulate(price, path, c):
    """Rejoue les règles de sortie memecoins sur les prix observés. Retourne le résultat en %
    de la mise (None si rien d'observable). Prudent : les mèches entre deux relevés sont invisibles."""
    if price <= 0:
        return None
    pts = [p for p in clean_path(price, path) if p is not None]
    if not pts:
        return None
    stop_pct = float(c.get("stop_pct", 20))
    tp_pct = float(c.get("tp_partiel_pct", 40))
    part = float(c.get("tp_partiel_part", 0.5))
    trail = float(c.get("trailing_pct", 20))
    frais = float(c.get("frais_pct", 0.9)) + float(c.get("slippage_base_pct", 0.3))
    stop, qty, realise, high, half = price * (1 - stop_pct / 100), 1.0, 0.0, price, False
    for p in pts:
        if p <= 0:                                   # token disparu
            realise += qty * -100.0
            qty = 0.0
            break
        if p <= stop:
            realise += qty * (stop / price - 1) * 100
            qty = 0.0
            break
        if not half and p >= price * (1 + tp_pct / 100):
            realise += part * tp_pct                 # moitié vendue au seuil, pas au plus haut
            qty -= part
            half = True
            stop = max(stop, price)                  # stop remonté au prix d'entrée
        high = max(high, p)
        if half:
            stop = max(stop, high * (1 - trail / 100))
    if qty > 0:
        realise += qty * (pts[-1] / price - 1) * 100
    return max(-100.0, min(MAX_GAIN, realise - 2 * frais))   # aller-retour, résultat plafonné


def stats(reg, mise_usd=50.0):
    """Par filtre : combien de tokens, résultat médian, et le regret en dollars.
    regret > 0 = ces refus nous ont coûté de l'argent. regret < 0 = ils nous en ont économisé."""
    out = []
    for f, a in reg.get("agg", {}).items():
        if not a.get("n"):
            continue
        ech = sorted(a.get("ech") or [])
        med = ech[len(ech) // 2] if ech else a["somme"] / a["n"]
        moy = a["somme"] / a["n"]
        # le regret se calcule sur le token MÉDIAN, pas sur la somme : un seul token qui fait
        # x50 ne doit pas faire croire qu'un filtre nous coûte une fortune.
        out.append({"filtre": f, "n": a["n"], "mediane_pct": round(med, 1), "moyenne_pct": round(moy, 1),
                    "regret_usd": round(med / 100 * mise_usd * a["n"], 2),
                    "part_gagnants": round(len([x for x in ech if x > 0]) / len(ech), 2) if ech else 0.0})
    out.sort(key=lambda d: -abs(d["regret_usd"]))
    return out


def mise_moyenne(st, defaut=50.0):
    """Mise typique d'un trade memecoins réellement pris (pour chiffrer les regrets en $)."""
    costs = [abs(t.get("cost") or 0) for t in st.get("closed_trades", []) if t.get("market") == "memecoins"]
    costs = [c for c in costs if c > 0]
    return round(sum(costs) / len(costs), 2) if costs else defaut


def resume(reg, st, top=5):
    """Résumé compact pour le cerveau."""
    s = stats(reg, mise_moyenne(st))
    achat = next((d for d in s if d["filtre"] == "acheté"), None)
    return {"observations": sum(a.get("n", 0) for a in reg.get("agg", {}).values()),
            "en_attente": len(reg.get("pending", {})),
            "reference_tokens_achetes": achat,
            "filtres": [d for d in s if d["filtre"] != "acheté"][:top]}


def rebuild(reg, cfg_mc):
    """Recalcule les agrégats à partir du jeu de données, en appliquant le nettoyage des prix.
    Sert une fois, pour effacer les statistiques faussées par les prix aberrants."""
    reg["agg"] = {}
    for x in reg.get("replay", []):
        res = simulate(x.get("px", 0), x.get("path") or [], cfg_mc)
        x["res"] = None if res is None else round(res, 2)
        a = reg["agg"].setdefault(x["f"], {"n": 0, "somme": 0.0, "gains": 0.0, "pertes": 0.0, "ech": []})
        if res is None:
            continue
        a["n"] += 1
        a["somme"] = round(a["somme"] + res, 2)
        a["gains" if res > 0 else "pertes"] = round(a["gains" if res > 0 else "pertes"] + res, 2)
        a["ech"] = (a["ech"] + [round(res, 1)])[-MAX_SAMPLE:]
    return reg
