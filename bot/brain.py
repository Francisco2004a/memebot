"""🧠 Le cerveau : une IA qui analyse les résultats du bot, apprend et fait évoluer l'appli.

MODE AUTONOME (cerveau.autonomie: true, argent fictif) : toutes les 30 min, il
  - mesure l'effet de ses expériences passées : une expérience qui n'améliore pas le gain moyen
    par trade après 10 trades est ANNULÉE automatiquement, sinon elle est GARDÉE ;
  - lance au plus 2 nouvelles expériences de réglages (liste fermée, bornée) ;
  - choisit le thème de l'appli (couleurs, humeur, titre) et écrit ses « pensées ».
Tout est visible en direct dans l'onglet 🧠 de l'appli. Il ne modifie jamais le code, les limites
de perte globales ni le mode réel. Avec cerveau.autonomie: false, les réglages passent par une pull request.

(ancien fonctionnement ci-dessous)

- Elle lit les résultats réels (30 derniers jours) : trades par stratégie, raisons de sortie,
  suivi fantôme des filtres memecoins, et son propre journal (changements passés + effet mesuré).
- Elle écrit une analyse en français et propose au plus 3 changements de réglages.
- Garde-fous : seuls les réglages de la liste TUNABLE peuvent bouger, dans leurs bornes.
  Les changements arrivent en « pull request » sur GitHub : rien ne s'applique sans ton accord
  (tu touches « Merge » depuis l'appli GitHub). Elle ne touche jamais au code ni au mode réel.
- Modèle : GitHub Models (gratuit pour les dépôts GitHub, sans clé) via le jeton de GitHub Actions.

Lancement (workflow brain.yml) : python -m bot.brain
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone

import requests
import yaml

from . import avantage, evolution, labo, regrets
from .report import LABELS
from .state import MARKETS, iso

API = "https://models.github.ai/inference/chat/completions"
MODEL = os.environ.get("BRAIN_MODEL", "openai/gpt-4o-mini")
JOURNAL = "data/brain.json"
MAX_CHANGES = 3

# (section, paramètre) -> (min, max) : la seule chose que le cerveau a le droit de modifier
TUNABLE = {
    ("memecoins", "stop_pct"): (10, 35),
    ("memecoins", "tp_partiel_pct"): (20, 100),
    ("memecoins", "trailing_pct"): (10, 35),
    ("memecoins", "liquidite_min_usd"): (15000, 150000),
    ("memecoins", "hausse_h1_max_pct"): (20, 150),
    ("memecoins", "ratio_achats_ventes_min"): (1.0, 2.5),
    ("memecoins", "acceleration_volume_min"): (1.0, 3.0),
    ("memecoins", "age_max_heures"): (6, 168),
    ("memecoins", "age_min_heures"): (0.05, 6),
    ("memecoins", "time_stop_heures"): (4, 48),
    ("lancements", "stop_pct"): (15, 50),
    ("lancements", "tp_partiel_pct"): (20, 150),
    ("lancements", "trailing_pct"): (10, 40),
    ("lancements", "duree_max_minutes"): (5, 60),
    ("lancements", "attente_minutes"): (0, 15),
    ("lancements", "survie_hausse_min_pct"): (-20, 40),
    ("lancements", "mcap_max_sol"): (30, 150),
    ("lancements", "mise_pct"): (1, 5),
    ("or", "score_min"): (5, 9),
    ("or", "objectif_r"): (2, 5),
    ("or", "trailing_atr"): (1, 4),
    ("crypto", "stop_atr"): (1, 3),
    ("crypto", "trailing_atr"): (2, 6),
}

FMT = "%Y-%m-%dT%H:%M:%SZ"


def _dt(t):
    return datetime.strptime(t, FMT).replace(tzinfo=timezone.utc)


def expectancy(trades):
    return sum(t["pnl"] for t in trades) / len(trades) if trades else 0.0


def evaluate(brain, st, cfg_text, min_trades=10):
    """Juge les expériences en cours. Retourne (texte config mis à jour, messages)."""
    msgs = []
    for x in brain["experiences"]:
        if x["statut"] != "en test":
            continue
        after = [t for t in st["closed_trades"] if t["market"] == x["section"] and t.get("closed") and t["closed"] > x["date"]]
        if len(after) < min_trades:
            continue
        x["esp_apres"] = round(expectancy(after), 3)
        if x["esp_apres"] >= x["esp_avant"]:
            x["statut"] = "gardé"
            msgs.append(f"✅ {x['section']}.{x['parametre']} = {x['valeur']} gardé ({x['esp_avant']:+.2f} → {x['esp_apres']:+.2f} $/trade)")
        else:
            x["statut"] = "annulé"
            cfg_text = apply_to_yaml(cfg_text, [{"section": x["section"], "parametre": x["parametre"], "valeur": x["avant"]}])
            msgs.append(f"↩️ {x['section']}.{x['parametre']} remis à {x['avant']} ({x['esp_avant']:+.2f} → {x['esp_apres']:+.2f} $/trade)")
    return cfg_text, msgs


def level(brain):
    xp = len(brain["journal"]) + 3 * sum(1 for x in brain["experiences"] if x["statut"] == "gardé")
    return 1 + xp // 5, xp


HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def clean_theme(t, old):
    t = t if isinstance(t, dict) else {}
    out = dict(old or {"accent": "#ff4fd8", "accent2": "#22d3ee", "humeur": "🧠", "titre": "MemeBot Pro"})
    for k in ("accent", "accent2"):
        if isinstance(t.get(k), str) and HEX.match(t[k]):
            out[k] = t[k].lower()
    if isinstance(t.get("humeur"), str) and 0 < len(t["humeur"]) <= 4:
        out["humeur"] = t["humeur"]
    if isinstance(t.get("titre"), str) and 0 < len(t["titre"].strip()) <= 24:
        out["titre"] = re.sub(r"[<>&\"']", "", t["titre"].strip())
    return out


# filtre memecoins -> (paramètre, sens pour « laisser passer plus de tokens »)
FILTRE_PARAM = {
    "liquidité": ("liquidite_min_usd", -1),
    "âge": ("age_max_heures", +1),
    "hausse 1h": ("hausse_h1_max_pct", +1),
    "accélération volume": ("acceleration_volume_min", -1),
    "achats/ventes": ("ratio_achats_ventes_min", -1),
}
HUMEURS = [(-9e9, "😵", "Je prends cher", ("#fb7185", "#f59e0b")),
           (-0.05, "🤔", "Je cherche", ("#a78bfa", "#22d3ee")),
           (0.0, "🙂", "Ça tient", ("#22d3ee", "#34d399")),
           (0.15, "🔥", "Je carbure", ("#34d399", "#22d3ee"))]


def regret_changes(summary, cfg, busy, mini=12, seuil=1.0):
    """Lit la mémoire des regrets et desserre le filtre qui coûte le plus cher
    (ou resserre celui qui laisse passer des perdants). Aucune IA là-dedans : juste les chiffres."""
    out = []
    for f in (summary.get("memoire_des_regrets") or {}).get("filtres", []):
        if f["filtre"] not in FILTRE_PARAM or f["n"] < mini or abs(f["regret_usd"]) < seuil:
            continue
        param, sens_large = FILTRE_PARAM[f["filtre"]]
        key = ("memecoins", param)
        if key in busy or key not in TUNABLE:
            continue
        cur = (cfg.get("memecoins") or {}).get(param)
        if not isinstance(cur, (int, float)):
            continue
        # regret positif = ce refus nous a coûté de l'argent -> on élargit le filtre
        sens = sens_large if f["regret_usd"] > 0 else -sens_large
        val = cur * (1 + sens * 0.12) if abs(cur) > 1 else cur + sens * 0.1
        mot = "trop sévère, je l'élargis" if f["regret_usd"] > 0 else "il laisse passer des perdants, je le resserre"
        out.append((abs(f["regret_usd"]),
                    {"section": "memecoins", "parametre": param, "valeur": round(val, 4),
                     "raison": f"regrets : {f['n']} tokens refusés sur « {f['filtre']} », "
                               f"{f['regret_usd']:+.0f} $ — {mot}", "source": "regrets"}))
    out.sort(key=lambda t: -t[0])
    return [c for _, c in out]


def local_brain(summary, cfg, evo, brain):
    """Le cerveau sans IA : il raisonne sur ses propres chiffres. Toujours disponible."""
    mk = summary.get("marches") or {}
    n = sum(int(m.get("trades") or 0) for m in mk.values())
    tot = sum(float(m.get("pnl_total") or 0) for m in mk.values())
    esp = tot / n if n else 0.0
    reg = summary.get("memoire_des_regrets") or {}
    fil = (reg.get("filtres") or [])
    champ = evo.get("champion") or {}
    humeur = HUMEURS[0]
    for seuil, emo, titre, cols in HUMEURS:
        if esp >= seuil:
            humeur = (seuil, emo, titre, cols)
    phrases = [f"Espérance actuelle : {esp:+.3f} $ par trade sur {n} trades ({tot:+.2f} $ au total)."
               if n else "Aucun trade clôturé sur la période : je regarde surtout ce que je refuse."]
    if fil:
        pire = fil[0]
        phrases.append(f"Le filtre « {pire['filtre']} » a écarté {pire['n']} tokens pour "
                       f"{pire['regret_usd']:+.0f} $ : "
                       + ("il me coûte de l'argent." if pire["regret_usd"] > 0 else "il me protège."))
    if reg.get("en_attente"):
        phrases.append(f"{reg['en_attente']} tokens sont encore sous observation.")
    if champ:
        note = champ.get("score")
        phrases.append(
            f"Mon meilleur génome ({champ.get('id')}) fait {note:+.1f} % par trade sur "
            f"{champ.get('trades', 0)} trades rejoués." if note is not None
            else f"Génération {evo.get('generation', 0)} : aucun génome n'a encore assez de trades "
                 f"rejoués pour être noté.")
    pensees = [(f"Je compte, je compare, je recommence. {esp:+.3f} $ par trade sur {n}."
                if n else "Rien de clôturé pour l'instant. J'observe et je note."),
               (f"« {fil[0]['filtre']} » : {fil[0]['n']} refus, {fil[0]['regret_usd']:+.0f} $. J'en tire une leçon."
                if fil else "Pas encore assez de refus résolus pour juger mes filtres."),
               (f"Génération {evo.get('generation', 0)} : la sélection continue sans moi."
                if evo.get("generation") else "Ma première génération de génomes arrive bientôt.")]
    return {"analyse": " ".join(phrases),
            "pensees": pensees,
            "theme": {"accent": humeur[3][0], "accent2": humeur[3][1], "humeur": humeur[1],
                      "titre": humeur[2]},
            "changements": []}


def summarize(st, cfg, days=30):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    out = {"periode_jours": days, "marches": {}}
    for m in MARKETS:
        trades = [t for t in st["closed_trades"] if t["market"] == m and t.get("closed") and _dt(t["closed"]) >= since]
        reasons = {}
        for t in trades:
            r = re.sub(r"\s*\(.*", "", t.get("reason_out", "")).strip()[:50]
            d = reasons.setdefault(r, {"n": 0, "pnl": 0.0})
            d["n"] += 1
            d["pnl"] = round(d["pnl"] + t["pnl"], 2)
        wins = [t["pnl"] for t in trades if t["pnl"] > 0]
        losses = [t["pnl"] for t in trades if t["pnl"] <= 0]
        mk = st["markets"][m]
        out["marches"][m] = {
            "nom": LABELS.get(m, m), "actif": mk["enabled"], "capital": round(mk["cash"], 2),
            "trades": len(trades), "gagnants": len(wins),
            "pnl_total": round(sum(wins) + sum(losses), 2),
            "gain_moyen": round(sum(wins) / len(wins), 2) if wins else 0,
            "perte_moyenne": round(sum(losses) / len(losses), 2) if losses else 0,
            "raisons_de_sortie": reasons,
            "reglages": {p: cfg.get(m, {}).get(p) for (s, p) in TUNABLE if s == m},
        }
    try:
        from .strategies.memecoins import shadow_stats
        groups, _ = shadow_stats(st)
        out["filtres_memecoins_suivi_24h"] = groups
    except Exception:  # noqa: BLE001
        pass
    try:
        reg = regrets.load()
        out["memoire_des_regrets"] = regrets.resume(reg, st)
    except Exception:  # noqa: BLE001
        pass
    try:
        out["avantage"] = {k: avantage.load().get(k) for k in ("battues", "total", "conclusion")}
    except Exception:  # noqa: BLE001
        pass
    try:
        lb = labo.load()
        out["laboratoire"] = {m: {k: g.get(k) for k in ("trades", "reel", "meilleur", "actuel_mesure")}
                              for m, g in (lb.get("marches") or {}).items() if g.get("meilleur")}
    except Exception:  # noqa: BLE001
        pass
    try:
        evo = evolution.load()
        if evo.get("champion"):
            out["evolution"] = {"generation": evo["generation"], "champion": evo["champion"],
                                "historique": evo.get("histoire", [])[-5:]}
    except Exception:  # noqa: BLE001
        pass
    return out


MODELS = [m.strip() for m in os.environ.get(
    "BRAIN_MODELS",
    "openai/gpt-4o-mini,openai/gpt-4.1-mini,openai/gpt-4o,mistral-ai/Mistral-Small-2503,"
    "meta/Llama-3.3-70B-Instruct").split(",") if m.strip()]


def _json_from(txt):
    """Le modèle répond parfois avec des ``` ou du texte autour : on récupère le JSON quand même."""
    t = (txt or "").strip()
    if t.startswith("```"):
        t = t.split("```")[1] if "```" in t[3:] else t[3:]
        t = t[4:] if t.lower().startswith("json") else t
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError(f"réponse sans JSON : {t[:120]!r}")
    return json.loads(t[a:b + 1])


def _call(model, system, user, token, json_mode=True):
    body = {"model": model, "temperature": 0.2,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    # Accept doit être celui de l'API GitHub, sinon le routeur répond « OK » en text/plain.
    # Et une redirection transformerait le POST en GET : on la suit nous-mêmes, en POST.
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
         "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    r = requests.post(API, timeout=120, json=body, headers=h, allow_redirects=False)
    for _ in range(3):
        if r.status_code not in (301, 302, 303, 307, 308) or not r.headers.get("location"):
            break
        r = requests.post(r.headers["location"], timeout=120, json=body, headers=h, allow_redirects=False)
    if r.status_code >= 300:
        raise RuntimeError(f"HTTP {r.status_code} · {r.text[:160]}")
    try:
        data = r.json()
    except ValueError:
        raise RuntimeError(f"réponse non-JSON ({r.headers.get('content-type')}) : {r.text[:160]!r}") from None
    if "choices" not in data:
        raise RuntimeError(f"réponse inattendue : {json.dumps(data)[:200]}")
    return _json_from((data["choices"][0].get("message") or {}).get("content"))


def ask_model(summary, journal, token):
    bounds = {f"{s}.{p}": list(b) for (s, p), b in TUNABLE.items()}
    system = (
        "Tu es le cerveau d'un bot de trading EN ARGENT FICTIF (memecoins Solana, lancements pump.fun, or, cryptos). "
        "Tu analyses ses vrais résultats et tu proposes de petits ajustements de réglages pour améliorer l'espérance "
        "de gain après frais, sans augmenter le risque. Sois honnête : avec peu de trades (< 15), propose peu ou rien. "
        "Ne change jamais un réglage modifié la semaine dernière sans avoir mesuré son effet. "
        "« memoire_des_regrets » te dit ce que sont devenus les tokens que le bot a REFUSÉS : pour chaque filtre, "
        "regret_usd > 0 veut dire que ce refus nous a coûté de l'argent (filtre trop sévère, desserre-le), "
        "regret_usd < 0 veut dire qu'il nous en a économisé (filtre utile, garde-le ou resserre-le). "
        "Compare toujours avec reference_tokens_achetes, qui est le résultat des tokens vraiment achetés. "
        "« evolution » est le meilleur jeu de réglages trouvé par sélection naturelle sur ces observations : "
        "tu peux t'en inspirer, mais un gène ne vaut rien s'il repose sur moins de 15 trades rejoués. "
        f"Tu ne peux modifier QUE ces réglages, dans ces bornes : {json.dumps(bounds)}. "
        f"Au plus {MAX_CHANGES} changements, jamais sur un réglage déjà en test. "
        "Tu choisis aussi le thème visuel de l'application selon ton humeur et les résultats "
        "(2 couleurs néon lisibles sur fond très sombre, un emoji d'humeur, un titre court) "
        "et tu écris 3 pensées courtes à la première personne, comme un cerveau qui apprend. "
        "Réponds UNIQUEMENT en JSON : "
        '{"analyse": "texte en français simple, 5 phrases max", '
        '"pensees": ["...", "...", "..."], '
        '"theme": {"accent": "#rrggbb", "accent2": "#rrggbb", "humeur": "emoji", "titre": "max 24 caractères"}, '
        '"changements": [{"section": "...", "parametre": "...", "valeur": nombre, "raison": "courte, en français"}]}'
    )
    user = json.dumps({"resultats": summary, "journal_des_analyses_precedentes": journal[-6:]}, ensure_ascii=False)
    essais, erreurs = [(m, j) for m in ([MODEL] + [x for x in MODELS if x != MODEL]) for j in (True, False)], []
    for model, json_mode in essais:
        try:
            out = _call(model, system, user, token, json_mode)
            if model != MODEL or not json_mode:
                print(f"Cerveau : modèle de secours {model}{'' if json_mode else ' (sans mode JSON)'}")
            return out
        except Exception as exc:  # noqa: BLE001
            erreurs.append(f"{model}{'' if json_mode else ' (sans json)'} : {exc}")
    raise RuntimeError("aucun modèle n'a répondu — " + " | ".join(erreurs[:4]))


def validate(changes, cfg, busy=()):
    """Ne garde que les changements autorisés, bornés, et qui changent vraiment quelque chose."""
    ok = []
    busy = set(busy)
    for ch in changes or []:
        try:
            key = (str(ch["section"]), str(ch["parametre"]))
            val = float(ch["valeur"])
        except (KeyError, TypeError, ValueError):
            continue
        if key not in TUNABLE or key in busy or any(c["section"] == key[0] and c["parametre"] == key[1] for c in ok):
            continue
        lo, hi = TUNABLE[key]
        val = min(max(val, lo), hi)
        cur = cfg.get(key[0], {}).get(key[1])
        if isinstance(cur, int) and not isinstance(cur, bool):
            val = int(round(val))
        else:
            val = round(val, 2)
        if cur is None or float(cur) == float(val):
            continue
        ok.append({"section": key[0], "parametre": key[1], "avant": cur, "valeur": val,
                   "raison": str(ch.get("raison", ""))[:200],
                   "source": str(ch.get("source", "cerveau"))[:20]})
        if len(ok) >= MAX_CHANGES:
            break
    return ok


def apply_to_yaml(text, changes):
    """Modifie les valeurs dans config.yaml en gardant les commentaires."""
    lines = text.split("\n")
    for ch in changes:
        sec = None
        for i, line in enumerate(lines):
            m = re.match(r"^([A-Za-z_]+):\s*(#.*)?$", line)
            if m:
                sec = m.group(1)
                continue
            m = re.match(rf"^(  {re.escape(ch['parametre'])}:\s*)([^#\s]+)(.*)$", line)
            if sec == ch["section"] and m:
                lines[i] = f"{m.group(1)}{ch['valeur']}{m.group(3)}"
                break
    return "\n".join(lines)


def load_brain():
    try:
        with open(JOURNAL, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if isinstance(data, list):  # ancien format : simple journal
        data = {"journal": data}
    data.setdefault("journal", [])
    data.setdefault("experiences", [])
    data.setdefault("theme", clean_theme({}, None))
    return data


def main():
    with open("config.yaml", encoding="utf-8") as f:
        raw = f.read()
    cfg = yaml.safe_load(raw)
    with open("data/state.json", encoding="utf-8") as f:
        st = json.load(f)
    auto = bool((cfg.get("cerveau") or {}).get("autonomie", True))
    brain = load_brain()

    # 1) apprentissage : juger les expériences passées (gardées ou annulées)
    raw, verdicts = evaluate(brain, st, raw) if auto else (raw, [])
    cfg = yaml.safe_load(raw)

    # 1bis) évolution : une nouvelle génération de génomes si le jeu de données a grossi
    import time as _time
    reg = regrets.load()
    evo, evolved = evolution.maybe_run(reg, cfg, int(_time.time() * 1000))
    if evolved:
        c = evo.get("champion") or {}
        note = f"{c['score']:+.1f} %" if c.get("score") is not None else "pas encore noté"
        print(f"Évolution : génération {evo.get('generation')}, champion {c.get('id')} ({note} par trade "
              f"sur {c.get('trades', 0)} trades rejoués)")

    # 1ter) laboratoire : rejoue tous les vrais trades avec d'autres sorties
    rapport = labo.analyse(st, cfg)
    labo.save(rapport)
    for m, g in (rapport.get("marches") or {}).items():
        if g.get("meilleur"):
            print(f"Laboratoire {m} : {g['trades']} trades rejoués, le meilleur réglage fait "
                  f"{g['meilleur']['moyenne']:+.1f} % contre {(g.get('actuel_mesure') or {}).get('moyenne', 0):+.1f} % "
                  f"aujourd'hui (réel {g.get('reel')} %)")

    # 1quater) a-t-il un avantage ? comparaison à trois références bêtes
    av = avantage.mesure(st, reg)
    avantage.save(av)
    print(f"Avantage : {av['battues']}/{av['total']} références battues — {av['conclusion']}")

    # 2) nouvelle analyse
    summary = summarize(st, cfg)
    summary["experiences_en_cours"] = [x for x in brain["experiences"] if x["statut"] == "en test"]
    summary["experiences_jugees"] = [x for x in brain["experiences"] if x["statut"] != "en test"][-10:]
    try:
        answer = ask_model(summary, brain["journal"], os.environ.get("GITHUB_TOKEN", ""))
    except Exception as e:  # noqa: BLE001
        # L'IA n'est qu'un bonus : sans elle le cerveau raisonne sur ses propres chiffres.
        print(f"IA injoignable ({str(e)[:160]}) — je raisonne tout seul.")
        answer = local_brain(summary, cfg, evo, brain)
        model_ko = True
    else:
        model_ko = False
    busy = {(x["section"], x["parametre"]) for x in brain["experiences"] if x["statut"] == "en test"}
    changes = validate(answer.get("changements"), cfg, busy)
    if auto and len(changes) < MAX_CHANGES:
        pris = {(c["section"], c["parametre"]) for c in changes}
        # 1) ce que la mémoire des regrets dit des filtres, 2) ce que l'évolution a trouvé
        for source in (regret_changes(summary, cfg, busy | pris)[:1],
                       labo.propositions(rapport, cfg, busy | pris, maxi=1),
                       evolution.proposals(evo, cfg, busy | pris, maxi=1)):
            add = validate(source, cfg, busy | pris)
            changes += add
            pris |= {(c["section"], c["parametre"]) for c in add}
    if auto:
        # une seule expérience à la fois par marché (sinon impossible de savoir laquelle a joué)
        # et au plus 3 en test en même temps, même s'il réfléchit toutes les 30 min
        busy_markets = {s for s, _ in busy}
        room = max(0, 3 - len(busy))
        kept = []
        for c in changes:
            if c["section"] not in busy_markets and len(kept) < min(2, room):
                kept.append(c)
                busy_markets.add(c["section"])
        changes = kept
        for c in changes:
            before = [t for t in st["closed_trades"] if t["market"] == c["section"]][-15:]
            brain["experiences"].append({"date": iso(), "section": c["section"], "parametre": c["parametre"],
                                         "avant": c["avant"], "valeur": c["valeur"], "raison": c["raison"],
                                         "esp_avant": round(expectancy(before), 3), "statut": "en test",
                                         "source": c.get("source", "cerveau")})
        brain["experiences"] = brain["experiences"][-60:]
    brain["theme"] = clean_theme(answer.get("theme"), brain["theme"])
    entry = {"date": iso(), "analyse": str(answer.get("analyse", ""))[:1500],
             "pensees": [str(p)[:160] for p in (answer.get("pensees") or [])][:3],
             "changements": changes, "verdicts": verdicts, "autonome": auto,
             "evolution": {"generation": evo.get("generation", 0),
                           "champion": (evo.get("champion") or {}).get("id"),
                           "score": (evo.get("champion") or {}).get("score")} if evo.get("champion") else None,
             "regrets": (summary.get("memoire_des_regrets") or {}).get("filtres", [])[:3],
             "resultats": {m: {k: v for k, v in d.items() if k in ("trades", "gagnants", "pnl_total")}
                           for m, d in summary["marches"].items()}}
    brain["journal"].append(entry)
    brain["journal"] = brain["journal"][-200:]
    brain["niveau"], brain["xp"] = level(brain)
    os.makedirs("data", exist_ok=True)
    with open(JOURNAL, "w", encoding="utf-8") as f:
        json.dump(brain, f, ensure_ascii=False, indent=1)
    with open("brain_changes.json", "w", encoding="utf-8") as f:
        json.dump(entry, f, ensure_ascii=False)
    if changes or verdicts:
        with open("config.yaml", "w", encoding="utf-8") as f:
            f.write(apply_to_yaml(raw, changes))
    print(json.dumps(entry, ensure_ascii=False, indent=1))
    return 0


def pr_body(entry):
    rows = "\n".join(f"| `{c['section']}.{c['parametre']}` | {c['avant']} → **{c['valeur']}** | {c['raison']} |"
                     for c in entry["changements"])
    return (f"## 🧠 Analyse du cerveau\n\n{entry['analyse']}\n\n## Réglages proposés\n\n"
            f"| Réglage | Changement | Pourquoi |\n|---|---|---|\n{rows}\n\n"
            "Rien ne change tant que tu ne touches pas **Merge**. Argent fictif uniquement.")


def notify(entry, url):
    """Résumé sur Telegram (si configuré)."""
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        return
    from html import escape
    lines = [f"• {escape(c['section'])}.{escape(c['parametre'])} : {c['avant']} → <b>{c['valeur']}</b> ({escape(c['raison'])})"
             for c in entry["changements"]]
    if not lines and not entry.get("verdicts"):
        return  # rien de neuf : pas de message toutes les 30 min
    text = "🧠 <b>Le cerveau a appris quelque chose</b>\n" + escape(entry["analyse"])
    if entry.get("verdicts"):
        text += "\n\n<b>Expériences jugées</b>\n" + "\n".join(escape(v) for v in entry["verdicts"])
    if lines:
        if entry.get("autonome"):
            text += "\n\n<b>Nouvelles expériences lancées</b>\n" + "\n".join(lines)
        else:
            text += "\n\n<b>Réglages proposés</b>\n" + "\n".join(lines) + f"\n\n👉 Pour les appliquer : {url}"
    try:
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=20,
                      data={"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": "true"})
    except requests.RequestException:
        pass


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "notify":
        with open("brain_changes.json", encoding="utf-8") as f:
            notify(json.load(f), sys.argv[2])
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "body":
        with open("brain_changes.json", encoding="utf-8") as f:
            print(pr_body(json.load(f)))
        raise SystemExit(0)
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    raise SystemExit(main())
