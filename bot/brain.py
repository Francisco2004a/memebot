"""🧠 Le cerveau : une IA qui analyse les résultats du bot chaque semaine et PROPOSE des réglages.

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
    ("memecoins", "time_stop_heures"): (4, 48),
    ("lancements", "stop_pct"): (15, 50),
    ("lancements", "tp_partiel_pct"): (20, 150),
    ("lancements", "trailing_pct"): (10, 40),
    ("lancements", "duree_max_minutes"): (5, 60),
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
    return out


def ask_model(summary, journal, token):
    bounds = {f"{s}.{p}": list(b) for (s, p), b in TUNABLE.items()}
    system = (
        "Tu es le cerveau d'un bot de trading EN ARGENT FICTIF (memecoins Solana, lancements pump.fun, or, cryptos). "
        "Tu analyses ses vrais résultats et tu proposes de petits ajustements de réglages pour améliorer l'espérance "
        "de gain après frais, sans augmenter le risque. Sois honnête : avec peu de trades (< 15), propose peu ou rien. "
        "Ne change jamais un réglage modifié la semaine dernière sans avoir mesuré son effet. "
        f"Tu ne peux modifier QUE ces réglages, dans ces bornes : {json.dumps(bounds)}. "
        f"Au plus {MAX_CHANGES} changements. Réponds UNIQUEMENT en JSON : "
        '{"analyse": "texte en français simple, 6 phrases max", '
        '"changements": [{"section": "...", "parametre": "...", "valeur": nombre, "raison": "courte, en français"}]}'
    )
    user = json.dumps({"resultats": summary, "journal_des_semaines_precedentes": journal[-6:]}, ensure_ascii=False)
    r = requests.post(API, timeout=120, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                      json={"model": MODEL, "temperature": 0.2, "response_format": {"type": "json_object"},
                            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    r.raise_for_status()
    return json.loads(r.json()["choices"][0]["message"]["content"])


def validate(changes, cfg):
    """Ne garde que les changements autorisés, bornés, et qui changent vraiment quelque chose."""
    ok = []
    for ch in changes or []:
        try:
            key = (str(ch["section"]), str(ch["parametre"]))
            val = float(ch["valeur"])
        except (KeyError, TypeError, ValueError):
            continue
        if key not in TUNABLE or any(c["section"] == key[0] and c["parametre"] == key[1] for c in ok):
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
                   "raison": str(ch.get("raison", ""))[:200]})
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


def load_journal():
    try:
        with open(JOURNAL, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def main():
    with open("config.yaml", encoding="utf-8") as f:
        raw = f.read()
    cfg = yaml.safe_load(raw)
    with open("data/state.json", encoding="utf-8") as f:
        st = json.load(f)
    journal = load_journal()
    summary = summarize(st, cfg)
    token = os.environ.get("GITHUB_TOKEN", "")
    try:
        answer = ask_model(summary, journal, token)
    except Exception as e:  # noqa: BLE001
        print(f"Cerveau indisponible : {e}")
        return 0
    changes = validate(answer.get("changements"), cfg)
    entry = {"date": iso(), "analyse": str(answer.get("analyse", ""))[:1500], "changements": changes,
             "resultats": {m: {k: v for k, v in d.items() if k in ("trades", "gagnants", "pnl_total")}
                           for m, d in summary["marches"].items()}}
    journal.append(entry)
    os.makedirs("data", exist_ok=True)
    with open(JOURNAL, "w", encoding="utf-8") as f:
        json.dump(journal[-52:], f, ensure_ascii=False, indent=1)
    with open("brain_changes.json", "w", encoding="utf-8") as f:
        json.dump(entry, f, ensure_ascii=False)
    if changes:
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
    text = "🧠 <b>Le cerveau a analysé la semaine</b>\n" + escape(entry["analyse"])
    if lines:
        text += "\n\n<b>Réglages proposés</b>\n" + "\n".join(lines) + f"\n\n👉 Pour les appliquer : {url}"
    else:
        text += "\n\nAucun changement proposé cette semaine."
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
