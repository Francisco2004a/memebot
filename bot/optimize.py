"""Optimiseur WALK-FORWARD : cherche de meilleurs réglages SANS se mentir.

Méthode (la seule honnête) :
  1. la période d'historique est coupée en deux : 60 % ENTRAÎNEMENT, 40 % VALIDATION ;
  2. chaque combinaison de réglages est testée sur l'entraînement uniquement ;
  3. la meilleure (rendement / pire baisse) est ensuite jugée sur la validation,
     une période qu'elle n'a jamais vue ;
  4. elle n'est appliquée dans config.yaml QUE si, sur la validation, elle bat les réglages
     actuels ET gagne de l'argent. Sinon on garde l'existant.

  python -m bot.optimize            -> backtest/OPTIMISATION.md (+ config.yaml si amélioration)
"""
import copy
import itertools
import json
import os
import re
from multiprocessing import Pool

import yaml

from . import backtest, report, state
from .telegram import Telegram

TRAIN = 0.6

CRYPTO_GRID = {  # mode « tendance_4h »
    "mode": ["tendance_4h"],
    "stop_atr": [1.5, 2.0, 3.0],
    "trailing_atr": [2.0, 3.0, 4.0],
    "rsi_max": [70, 80],
    "ema": [(20, 50), (10, 30)],
}
TSMOM_GRID = {  # mode « tsmom »
    "mode": ["tsmom"],
    "tsmom_periodes_jours": [[7, 14, 28, 56], [14, 28, 56], [28, 56, 112], [7, 28, 90]],
    "tsmom_vol_cible_pct": [40, 60, 90],
    "positions_max": [3, 5],
}
TREND_KEYS = ("stop_atr", "trailing_atr", "rsi_max")
TSMOM_KEYS = ("tsmom_periodes_jours", "tsmom_vol_cible_pct", "positions_max")
ACTIONS_GRID = {
    "top_momentum": [1, 2, 3, 4],
    "momentum_periodes_jours": [[63, 126, 252], [21, 63, 126, 252], [126, 252], [252]],
    "stop_catastrophe_pct": [10, 15, 25],
}

DATA = {}


def crypto_cfg(base, p):
    cfg = copy.deepcopy(base)
    c = cfg["crypto"]
    c["mode"] = p["mode"]
    if p["mode"] == "tsmom":
        for k in TSMOM_KEYS:
            c[k] = p[k]
    else:
        for k in TREND_KEYS:
            c[k] = p[k]
        c["ema_rapide"], c["ema_lente"] = p["ema"]
    return cfg


def actions_cfg(base, p):
    cfg = copy.deepcopy(base)
    cfg["actions"].update({k: v for k, v in p.items()})
    cfg["actions"]["positions_max"] = p["top_momentum"]
    return cfg


def score(m, n_trades, min_trades):
    """Rendement annuel / pire baisse (ratio de Calmar), pénalisé si trop peu de trades."""
    if not m or n_trades < min_trades:
        return float("-inf")
    return m["cagr"] / max(abs(m["mdd"]), 0.05)


def evaluate(job):
    market, params, part = job
    base = DATA["cfg"]
    if market == "crypto":
        cfg = crypto_cfg(base, params) if params else base
        h4, d1 = DATA["crypto"]
        steps = backtest.crypto_window(h4, d1, *part)
        st, curve, _ = backtest.run_crypto(cfg, h4, d1, steps)
    else:
        cfg = actions_cfg(base, params) if params else base
        days = backtest.stock_window(DATA["actions"], *part)
        st, curve, _ = backtest.run_stocks(cfg, DATA["actions"], days)
    m = backtest.metrics(curve, st["markets"][market]["start_capital"])
    s = report.stats([t for t in st["closed_trades"] if t["market"] == market])
    n = s["n"] if s else 0
    return params, m, n


def grid(*grids):
    out = []
    for g in grids:
        keys = list(g)
        out += [dict(zip(keys, vals)) for vals in itertools.product(*(g[k] for k in keys))]
    return out


def current_params(cfg, market):
    if market == "crypto":
        c = cfg["crypto"]
        if c.get("mode") == "tsmom":
            return {"mode": "tsmom", **{k: c[k] for k in TSMOM_KEYS}}
        return {"mode": c.get("mode", "tendance_4h"), **{k: c[k] for k in TREND_KEYS},
                "ema": (c["ema_rapide"], c["ema_lente"])}
    c = cfg["actions"]
    return {k: c[k] for k in ACTIONS_GRID}


def optimize_market(pool, market, grids, min_trades):
    train, valid = (0.0, TRAIN), (TRAIN, 1.0)
    combos = grid(*grids)
    print(f"[{market}] {len(combos)} combinaisons sur l'entraînement…")
    results = pool.map(evaluate, [(market, p, train) for p in combos])
    ranked = sorted(results, key=lambda r: score(r[1], r[2], min_trades), reverse=True)
    best_params, best_train, best_n = ranked[0]
    cur = current_params(DATA["cfg"], market)
    (_, cur_train, cur_n_train), (_, best_valid, best_n_valid), (_, cur_valid, cur_n_valid) = pool.map(
        evaluate, [(market, None, train), (market, best_params, valid), (market, None, valid)])
    per_mode = []
    modes = list(dict.fromkeys(p.get("mode") for p in combos if p.get("mode")))
    if len(modes) > 1:  # meilleur de chaque stratégie, jugé aussi sur la validation (pour info)
        bests = []
        for mode in modes:
            cand = [r for r in ranked if r[0].get("mode") == mode]
            if cand:
                bests.append(cand[0])
        valids = pool.map(evaluate, [(market, b[0], valid) for b in bests])
        per_mode = [(b[0]["mode"], b[0], b[1], v[1], b[2]) for b, v in zip(bests, valids)]
    apply = (best_params != cur and best_valid and cur_valid
             and best_valid["total"] > cur_valid["total"] and best_valid["total"] > 0)
    return {"market": market, "combos": len(combos), "ranked": ranked[:8], "best": best_params,
            "best_train": best_train, "best_valid": best_valid, "cur": cur, "cur_train": cur_train,
            "cur_valid": cur_valid, "apply": apply, "min_trades": min_trades, "per_mode": per_mode}


# ---------------- écriture dans config.yaml (en gardant les commentaires) ----------------
def set_value(text, section, key, value):
    lines = text.split("\n")
    in_sec = False
    for i, line in enumerate(lines):
        if re.match(r"^\S", line):
            in_sec = line.startswith(f"{section}:")
            continue
        m = re.match(rf"^(\s+){re.escape(key)}:\s*([^#]*?)(\s*#.*)?$", line)
        if in_sec and m:
            lines[i] = f"{m.group(1)}{key}: {value}{m.group(3) or ''}"
            return "\n".join(lines)
    raise KeyError(f"{section}.{key} introuvable")


def apply_params(market, p):
    with open("config.yaml", encoding="utf-8") as f:
        text = f.read()
    if market == "crypto":
        text = set_value(text, "crypto", "mode", p["mode"])
        if p["mode"] == "tsmom":
            text = set_value(text, "crypto", "tsmom_periodes_jours",
                             "[" + ", ".join(str(x) for x in p["tsmom_periodes_jours"]) + "]")
            text = set_value(text, "crypto", "tsmom_vol_cible_pct", p["tsmom_vol_cible_pct"])
            text = set_value(text, "crypto", "positions_max", p["positions_max"])
        else:
            for k in TREND_KEYS:
                text = set_value(text, "crypto", k, p[k])
            text = set_value(text, "crypto", "ema_rapide", p["ema"][0])
            text = set_value(text, "crypto", "ema_lente", p["ema"][1])
    else:
        text = set_value(text, "actions", "top_momentum", p["top_momentum"])
        text = set_value(text, "actions", "positions_max", p["top_momentum"])
        text = set_value(text, "actions", "momentum_periodes_jours",
                         "[" + ", ".join(str(x) for x in p["momentum_periodes_jours"]) + "]")
        text = set_value(text, "actions", "stop_catastrophe_pct", p["stop_catastrophe_pct"])
    with open("config.yaml", "w", encoding="utf-8") as f:
        f.write(text)


# ---------------- rapport ----------------
def fmt_params(p):
    return ", ".join(f"{k}={v}" for k, v in p.items())


def pct(m, key="total"):
    return "–" if not m else f"{m[key] * 100:+.1f} %"


def market_report(r):
    title = {"crypto": "₿ Cryptos", "actions": "📈 Actions/ETF"}[r["market"]]
    L = [f"## {title}\n", f"{r['combos']} combinaisons testées sur l'entraînement "
         f"(60 % de la période), minimum {r['min_trades']} trades.\n",
         "| | Réglages | Entraînement | Validation (jamais vue) | Pire baisse (valid.) |\n|---|---|---|---|---|",
         f"| Actuels | {fmt_params(r['cur'])} | {pct(r['cur_train'])} | {pct(r['cur_valid'])} | {pct(r['cur_valid'], 'mdd')} |",
         f"| Meilleurs à l'entraînement | {fmt_params(r['best'])} | {pct(r['best_train'])} | **{pct(r['best_valid'])}** | {pct(r['best_valid'], 'mdd')} |\n"]
    if r["apply"]:
        L.append("**✅ Appliqué** : les nouveaux réglages battent les actuels sur une période qu'ils n'avaient jamais vue.\n")
    elif r["best"] == r["cur"]:
        L.append("**✅ Les réglages actuels sont déjà les meilleurs.**\n")
    else:
        L.append("**⏸️ Non appliqué** : la meilleure combinaison à l'entraînement ne fait pas mieux sur la "
                 "validation (sur-optimisation probable). On garde les réglages actuels.\n")
    if r.get("per_mode"):
        L.append("**Duel des stratégies** (meilleur réglage de chacune) :\n")
        L.append("| Stratégie | Réglages | Entraînement | Validation | Trades (entr.) |\n|---|---|---|---|---|")
        for mode, p, tm, vm, n in r["per_mode"]:
            L.append(f"| {mode} | {fmt_params({k: v for k, v in p.items() if k != 'mode'})} | {pct(tm)} | {pct(vm)} | {n} |")
        L.append("")
    L.append("<details><summary>Top 8 à l'entraînement</summary>\n")
    L.append("| Réglages | Rendement | Annuel | Pire baisse | Trades |\n|---|---|---|---|---|")
    for p, m, n in r["ranked"]:
        L.append(f"| {fmt_params(p)} | {pct(m)} | {pct(m, 'cagr')} | {pct(m, 'mdd')} | {n} |")
    L.append("\n</details>\n")
    return L


def main():
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    DATA["cfg"] = cfg
    DATA["crypto"] = backtest.load_crypto(cfg)
    DATA["actions"] = backtest.load_stocks(cfg)
    results = []
    with Pool(max(1, os.cpu_count() or 1)) as pool:
        if DATA["crypto"][0] and DATA["crypto"][1].get("BTC"):
            results.append(optimize_market(pool, "crypto", [CRYPTO_GRID, TSMOM_GRID], 20))
        if DATA["actions"]:
            results.append(optimize_market(pool, "actions", [ACTIONS_GRID], 10))
    out = ["# 🔧 Optimisation walk-forward\n",
           f"_Générée le {state.iso()} (UTC). Entraînement sur 60 % de l'historique, validation sur les 40 % "
           "restants. Un réglage n'est appliqué que s'il gagne aussi sur la validation._\n"]
    tg = ["<b>🔧 Optimisation terminée</b>", "<i>entraînement 60 % · validation 40 % jamais vue</i>", ""]
    for r in results:
        out += market_report(r)
        icon = {"crypto": "₿", "actions": "📈"}[r["market"]]
        if r["apply"]:
            apply_params(r["market"], r["best"])
            tg.append(f"{icon} <b>Nouveaux réglages appliqués</b> : validation {pct(r['best_valid'])} "
                      f"(avant {pct(r['cur_valid'])})")
        else:
            tg.append(f"{icon} Réglages conservés · validation actuelle {pct(r['cur_valid'])}")
    os.makedirs("backtest", exist_ok=True)
    with open(os.path.join("backtest", "OPTIMISATION.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    tg += ["", "Détails : backtest/OPTIMISATION.md"]
    print("\n".join(tg))
    Telegram(cfg).send("\n".join(tg))
    try:
        with open(os.path.join("backtest", "optimisation.json"), encoding="utf-8") as f:
            old_meta = json.load(f).get("marches", {})
    except (OSError, ValueError):
        old_meta = {}
    meta = {"date": state.iso(), "marches": {
        r["market"]: {"applique": bool(r["apply"]),
                      "validation_nouveau": r["best_valid"]["total"] if r["best_valid"] else None,
                      "validation_ancien": r["cur_valid"]["total"] if r["cur_valid"] else None}
        for r in results}}
    for r in results:  # réglages déjà issus d'une optimisation précédente : on garde l'avertissement
        if not r["apply"] and r["best"] == r["cur"] and (old_meta.get(r["market"]) or {}).get("applique"):
            meta["marches"][r["market"]] = old_meta[r["market"]]
    with open(os.path.join("backtest", "optimisation.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    with open(os.path.join("backtest", "applied.txt"), "w", encoding="utf-8") as f:
        f.write("1" if any(r["apply"] for r in results) else "0")


if __name__ == "__main__":
    main()
