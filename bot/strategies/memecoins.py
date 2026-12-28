"""Stratégie memecoins Solana (DexScreener + RugCheck + Jupiter).

Le bot passe toutes les ~15 min : pas de snipe au lancement. On cherche des tokens
de 1 h à 72 h qui ont survécu, sont sûrs et montrent un vrai flux acheteur.

ACHAT (tout doit être vrai) :
  - liquidité ≥ 30 000 $, âge entre 1 h et 72 h
  - volume 1 h ≥ 20 000 $ et en accélération (> 1,2x la moyenne horaire sur 6 h)
  - ratio achats/ventes 1 h ≥ 1,2 avec au moins 50 achats
  - hausse 1 h entre 0 et +60 % (on ne court pas après un pump)
  - FDV / liquidité ≤ 25
  - RugCheck : aucun risque « danger », mint et freeze authority révoquées,
    pas de concentration des holders, LP verrouillée ≥ 80 %
  - Jupiter : achat + revente simulés avec moins de 10 % de perte (anti-honeypot / taxes)
VENTE :
  - stop-loss à −20 %
  - à +40 % : vente de la moitié, stop remonté au prix d'entrée, puis trailing stop 20 %
  - time stop : après 24 h, sortie si la position fait moins de +10 %
  - sortie immédiate si la liquidité chute de 30 %
  - token introuvable pendant 1 h -> considéré comme perdu (on compte 0, honnêtement)
"""
import time

from .. import regrets, risk
from ..funnel import count, feed
from ..state import fmt_px, iso, log, now_utc
from . import wallets
from .. import regime

SAUT_MAX = 5.0          # au-delà, le prix a changé de source ou de pool, pas de marché

BAD_RISK_WORDS = ("mint authority", "freeze authority", "top 10 holders", "single holder",
                  "high holder", "lp unlocked", "large amount of lp", "low liquidity",
                  "copycat", "honeypot", "transfer fee",
                  "rugged", "insider", "bundle")   # créateur déjà « rug », initiés, achats groupés


def _num(d, *keys, default=0.0):
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
    try:
        return float(d)
    except (TypeError, ValueError):
        return default


def _slip(c, value, liquidity):
    impact = (value / liquidity * 100) if liquidity > 0 else 50
    return c["slippage_base_pct"] + impact


def filter_key_court(c, met):
    """Le premier critère qui bloque, en deux mots, pour le screener."""
    for ok, mot in ((met.get("liq", 0) >= c["liquidite_min_usd"], "liquidité"),
                    (c["age_min_heures"] <= met.get("age_h", -1) <= c["age_max_heures"], "âge"),
                    (met.get("v1", 0) >= c["volume_h1_min_usd"], "volume"),
                    (met.get("accel", 0) >= c["acceleration_volume_min"], "accélération"),
                    (met.get("ratio", 0) >= c["ratio_achats_ventes_min"], "achats/ventes"),
                    (met.get("ch1", 0) <= c["hausse_h1_max_pct"], "monté")):
        if not ok:
            return mot
    return "sécurité"


def token_score(c, met):
    """Note de 0 à 100 : à quel point ce token remplit TOUS les critères d'achat.

    Chaque critère vaut autant. 100 = il les remplit tous largement, 0 = il n'en remplit aucun.
    C'est la note affichée dans le screener du tableau de bord ; elle ne décide rien toute
    seule, l'achat exige toujours que chaque critère soit réellement franchi.
    """
    def part(valeur, seuil, sens=">"):
        try:
            if seuil in (None, 0):
                return 1.0
            r = valeur / seuil if sens == ">" else seuil / max(valeur, 1e-9)
            return max(0.0, min(1.0, r))
        except (TypeError, ZeroDivisionError):
            return 0.0
    age = met.get("age_h", -1)
    if age < 0:
        p_age = 0.0
    elif age < c["age_min_heures"]:
        p_age = max(0.0, age / c["age_min_heures"])
    else:
        p_age = max(0.0, min(1.0, c["age_max_heures"] / max(age, 1e-9)))
    parts = [part(met.get("liq", 0), c["liquidite_min_usd"]),
             part(met.get("v1", 0), c["volume_h1_min_usd"]),
             part(met.get("accel", 0), c["acceleration_volume_min"]),
             part(met.get("ratio", 0), c["ratio_achats_ventes_min"]),
             p_age,
             part(met.get("ch1", 0), c["hausse_h1_max_pct"], "<") if met.get("ch1", 0) > 0 else 0.6]
    # la note est tirée vers le bas par le critère le plus faible : un jeton sans aucune
    # liquidité ne doit pas afficher 83 sous prétexte qu'il coche les cinq autres cases.
    moyenne, pire = sum(parts) / len(parts), min(parts)
    return int(round(moyenne * (0.35 + 0.65 * pire) * 100))


def rejection_gap(c, met, label):
    """À quelle distance ce token était-il de passer le filtre ? 0 = pile au seuil, 1 = très loin.

    Sert à ne garder dans la mémoire des regrets que les tokens qui ont FAILLI passer. Garder
    les autres ne nous apprend rien : un jeton à zéro liquidité n'aurait jamais été acheté, quels
    que soient les réglages, et il noyait le jeu de données de l'évolution.
    """
    f = str(label or "").split()[0] if label else ""
    try:
        if f.startswith("liquidité"):
            return 1 - met["liq"] / c["liquidite_min_usd"]
        if f.startswith("âge"):
            a = met["age_h"]
            if a < 0:
                return 1.0
            return (1 - a / c["age_min_heures"]) if a < c["age_min_heures"] else (a / c["age_max_heures"] - 1)
        if f.startswith("volume"):
            return 1 - met["v1"] / c["volume_h1_min_usd"]
        if f.startswith("accélération"):
            return 1 - met["accel"] / c["acceleration_volume_min"]
        if f.startswith("achats/ventes"):
            return 1 - met["ratio"] / c["ratio_achats_ventes_min"]
        if f.startswith("hausse"):
            return met["ch1"] / c["hausse_h1_max_pct"] - 1
        if f.startswith("5"):
            return 1.0
        if f.startswith("FDV"):
            return 0.5
    except (KeyError, TypeError, ZeroDivisionError):
        return 1.0
    return 0.9


def pair_metrics(p, now_ms):
    """Les mesures d'un token au moment de la décision (servent aux filtres ET à la mémoire des regrets)."""
    liq = _num(p, "liquidity", "usd")
    created = p.get("pairCreatedAt") or 0
    v1, v6 = _num(p, "volume", "h1"), _num(p, "volume", "h6")
    buys, sells = _num(p, "txns", "h1", "buys"), _num(p, "txns", "h1", "sells")
    fdv = _num(p, "fdv") or _num(p, "marketCap")
    return {"liq": liq, "age_h": (now_ms - created) / 3_600_000 if created else -1,
            "v1": v1, "v6": v6, "buys": buys, "sells": sells,
            "ch1": _num(p, "priceChange", "h1"), "ch5": _num(p, "priceChange", "m5"),
            "accel": v1 / (v6 / 6) if v6 > 0 else 0,
            "ratio": buys / sells if sells > 0 else (buys if buys > 0 else 0),
            "fdv_liq": fdv / liq if liq > 0 and fdv > 0 else 0}


def check_pair(c, p, now_ms, met=None):
    """Filtres de marché. Retourne (ok, raison_ou_resume)."""
    m = met or pair_metrics(p, now_ms)
    liq, age_h, v1 = m["liq"], m["age_h"], m["v1"]
    accel, ratio, ch1, ch5, buys = m["accel"], m["ratio"], m["ch1"], m["ch5"], m["buys"]
    checks = [
        (liq >= c["liquidite_min_usd"], f"liquidité {liq:.0f}$"),
        (c["age_min_heures"] <= age_h <= c["age_max_heures"], f"âge {age_h:.1f} h"),
        (v1 >= c["volume_h1_min_usd"], f"volume 1h {v1:.0f}$"),
        (accel >= c["acceleration_volume_min"], f"accélération volume {accel:.2f}x"),
        (ratio >= c["ratio_achats_ventes_min"] and buys >= c["achats_h1_min"], f"achats/ventes {ratio:.2f}"),
        (c["hausse_h1_min_pct"] <= ch1 <= c["hausse_h1_max_pct"], f"hausse 1h {ch1:+.0f} %"),
        (ch5 > -5, f"5 min {ch5:+.1f} %"),
        (0 < m["fdv_liq"] <= c["fdv_sur_liquidite_max"], "FDV/liquidité"),
    ]
    for ok, label in checks:
        if not ok:
            return False, label
    return True, (f"liq {liq / 1000:.0f}k$, âge {age_h:.0f} h, volume 1h {v1 / 1000:.0f}k$ "
                  f"({accel:.1f}x), achats/ventes {ratio:.1f}, 1h {ch1:+.0f} %")


def dumping(c, p):
    """Vague de ventes sur 5 min (créateur ou gros portefeuilles qui sortent)."""
    m5 = (p.get("txns") or {}).get("m5") or {}
    sells, buys = m5.get("sells") or 0, m5.get("buys") or 0
    return sells >= c.get("ventes_massives_min", 15) and sells >= c.get("ventes_massives_ratio", 3) * max(buys, 1)


def check_rug(c, report):
    """Filtres de sécurité RugCheck. Échoue fermé : dans le doute, on refuse."""
    if not isinstance(report, dict):
        return False, "rapport RugCheck absent"
    for r in report.get("risks") or []:
        name = str(r.get("name", "")).lower()
        if str(r.get("level", "")).lower() == "danger":
            return False, f"RugCheck danger : {r.get('name')}"
        if any(w in name for w in BAD_RISK_WORDS):
            return False, f"RugCheck : {r.get('name')}"
    lp = report.get("lpLockedPct")
    if lp is not None and float(lp) < c["lp_verrouillee_min_pct"]:
        return False, f"LP verrouillée {float(lp):.0f} %"
    return True, "RugCheck OK"


def run(ctx):
    st, cfg, broker, prices, src = ctx["st"], ctx["cfg"], ctx["broker"], ctx["prices"], ctx["src"]
    c = cfg["memecoins"]
    mk = st["markets"]["memecoins"]
    now = now_utc()
    now_ms = ctx.get("now_ms") or int(time.time() * 1000)

    # ---- gestion des positions ----
    held = list(mk["positions"].keys())
    pairs = {}
    if held:
        try:
            # on reste sur le pool où la position a été ouverte
            pairs = src.dex_best_pairs(held, {m: mk["positions"][m].get("pool") for m in held})
        except Exception as e:  # noqa: BLE001
            log(st, f"[memecoins] prix indisponibles ({e})")
            pairs = None
    for mint in held:
        pos = mk["positions"][mint]
        if pairs is None:
            break
        p = pairs.get(mint)
        if not p or _num(p, "priceUsd") <= 0:
            pos["missing"] = pos.get("missing", 0) + 1
            if pos["missing"] >= 4:
                log(st, f"[memecoins] {pos['name']} introuvable depuis 1 h -> compté comme perdu")
                broker.sell("memecoins", mint, 1e-12, 0, 0, "token introuvable (rug probable) — perte totale")
            continue
        pos["missing"] = 0
        price, liq = _num(p, "priceUsd"), _num(p, "liquidity", "usd")
        # Garde-fou : un prix qui fait un bond de plus de SAUT_MAX en un passage n'est pas un
        # mouvement de marché, c'est une donnée fausse ou un changement de pool. On ne vend pas
        # dessus, on attend la confirmation du passage suivant.
        ancien = pos.get("last_price") or 0
        if ancien > 0 and (price > ancien * SAUT_MAX or price < ancien / SAUT_MAX):
            pos["suspect"] = pos.get("suspect", 0) + 1
            if pos["suspect"] < 2:
                log(st, f"[memecoins] {pos['name']} : prix suspect {fmt_px(ancien)} -> {fmt_px(price)}, "
                        f"je ne décide rien ce passage")
                continue
        pos["suspect"] = 0
        prices[f"memecoins:{mint}"] = price
        pos["last_price"] = price
        pos["highest"] = max(pos["highest"], price)
        gain = (price / pos["entry_price"] - 1) * 100
        slip = _slip(c, pos["qty"] * price, liq)
        # take profit partiel
        if not pos["tp_done"] and gain >= c["tp_partiel_pct"]:
            broker.sell("memecoins", mint, price, c["frais_pct"], slip,
                        f"take profit partiel à {gain:+.0f} %", fraction=c["tp_partiel_part"])
            pos = mk["positions"].get(mint)
            if not pos:
                continue
            pos["tp_done"] = True
            pos["stop"] = max(pos["stop"], pos["entry_price"])
        if pos["tp_done"]:
            pos["stop"] = max(pos["stop"], pos["highest"] * (1 - c["trailing_pct"] / 100))
        age_h = (now_ms - pos["opened_ms"]) / 3_600_000
        reason = None
        if price <= pos["stop"]:
            reason = "trailing stop touché" if pos["tp_done"] else f"stop-loss touché ({gain:+.0f} %)"
        elif liq < pos["entry_liquidity"] * (1 - c["sortie_chute_liquidite_pct"] / 100):
            reason = f"liquidité en chute ({liq / 1000:.0f}k$)"
        elif dumping(c, p) and gain < 0:
            m5 = (p.get("txns") or {}).get("m5") or {}
            reason = f"ventes massives ({m5.get('sells', 0)} ventes / {m5.get('buys', 0)} achats en 5 min)"
        elif age_h >= c["time_stop_heures"] and gain < c["time_stop_gain_min_pct"]:
            reason = f"time stop {c['time_stop_heures']} h ({gain:+.0f} %)"
        if reason:
            broker.sell("memecoins", mint, price, c["frais_pct"], slip, reason,
                        chart={"pool": pos.get("pool")})
            count(st, "guard")
            feed(st, "guard", f"{pos['name']} sorti : {reason}")

    regime.climate(st, src)  # climat de marché (mis en cache 30 min)
    wallets.listen(st, cfg, src, now_ms)  # flux direct pump.fun des portefeuilles gagnants (3 s)
    wmin = wallets._cfg(cfg)["wallets_min"]
    hot = [m for m, w in (st.get("wallet_buys") or {}).items()
           if len(w) >= wmin and m not in mk["positions"] and m not in (st.get("memes_seen") or {})]
    if ctx.get("scan", True) is False and not hot:  # passage rapide : on surveille seulement les positions
        return
    shadow_resolve(st, src, now_ms)
    if ctx.get("reg") is not None:
        regrets.resolve(ctx["reg"], src, now_ms, c, log=lambda m: log(st, m))

    # ---- recherche d'entrées ----
    if not risk.can_open(st, cfg, "memecoins", ctx["buys_allowed"]):
        return
    seen = st["memes_seen"]
    cutoff = now_ms - c["pause_rachat_jours"] * 86_400_000
    for k in [k for k, t in seen.items() if t < cutoff]:
        del seen[k]
    try:
        mints = [m for m in dict.fromkeys(wallets.stream_mints(st) + list(src.dex_candidates()))
                 if m not in mk["positions"] and m not in seen]
        cand_pairs = src.dex_best_pairs(mints[:120]) if mints else {}
    except Exception as e:  # noqa: BLE001
        log(st, f"[memecoins] scan impossible ({e})")
        return

    # Scout : apprentissage des portefeuilles gagnants + signaux de copie
    wallets.learn(st, cfg, src, cand_pairs, now_ms)
    copy = wallets.signals(st, cfg, src, cand_pairs, set(mk["positions"]), now_ms)
    c_copy = dict(c, acceleration_volume_min=0, hausse_h1_max_pct=150, achats_h1_min=20,
                  ratio_achats_ventes_min=1.0, volume_h1_min_usd=10000)

    passed = []
    reg, rejets, mesures = ctx.get("reg"), [], {}
    for mint, p in cand_pairs.items():
        met = pair_metrics(p, now_ms)
        mesures[mint] = (p, met)
        ok, info = check_pair(c, p, now_ms, met)
        via_copy = False
        if not ok and mint in copy:
            ok2, info2 = check_pair(c_copy, p, now_ms, met)
            via_copy = ok2
            if ok2:
                ok, info = True, f"COPIE {copy[mint]} smart wallets — {info2}"
        if not ok and reg is not None:
            # mémoire des regrets : on ne retient que les tokens qui ont FAILLI passer
            ecart = rejection_gap(c, met, info)
            if ecart <= 0.6:
                rejets.append((ecart, mint, (p.get("baseToken") or {}).get("symbol", mint[:6]),
                               _num(p, "priceUsd"), info, met))
        if ok:
            accel = _num(p, "volume", "h1") / max(_num(p, "volume", "h6") / 6, 1)
            passed.append((accel + (1000 if mint in copy else 0), mint, p, info))
    if reg is not None and rejets:
        rejets.sort(key=lambda r: r[0])          # les plus proches du seuil d'abord
        for _, mint, nom, prix, info, met in rejets[:regrets.MAX_NEW_PER_PASS]:
            regrets.observe(reg, mint, nom, prix, now_ms, info, met)
    retenus = {m for _, m, _, _ in passed}
    tableau = sorted(((token_score(c, m_), mint, p_, m_) for mint, (p_, m_) in mesures.items()),
                     key=lambda t: -t[0])[:8]
    st["screener"] = [{"mint": mint, "nom": (p_.get("baseToken") or {}).get("symbol", mint[:6])[:14],
                       "score": sc, "prix": _num(p_, "priceUsd"),
                       "liq": round(m_.get("liq", 0)), "ch1": round(m_.get("ch1", 0), 1),
                       "accel": round(m_.get("accel", 0), 2), "ratio": round(m_.get("ratio", 0), 2),
                       "age_h": round(m_.get("age_h", 0), 2),
                       "verdict": "ACHAT" if mint in retenus else filter_key_court(c, m_)}
                      for sc, mint, p_, m_ in tableau]
    st["last_eval"]["memecoins_scan"] = {"t": iso(now), "scannés": len(cand_pairs), "filtrés": len(passed)}
    count(st, "scout", len(cand_pairs))
    count(st, "filter", len(cand_pairs) - len(passed))
    if cand_pairs:
        feed(st, "scout", f"{len(cand_pairs)} tokens scannés, {len(passed)} passent le Filter")

    checks_done = 0
    for _, mint, p, info in sorted(passed, reverse=True, key=lambda x: x[0]):
        if checks_done >= 8 or not risk.can_open(st, cfg, "memecoins", ctx["buys_allowed"]):
            break
        checks_done += 1
        name = (p.get("baseToken") or {}).get("symbol", mint[:6])
        try:
            ok, why = check_rug(c, src.rugcheck_summary(mint))
            if ok:
                loss = src.roundtrip_loss_pct(mint)
                ok = loss <= c["aller_retour_max_perte_pct"]
                why = f"aller-retour Jupiter −{loss:.1f} %"
        except Exception as e:  # noqa: BLE001
            ok, why = False, f"vérification impossible ({e})"
        seen[mint] = now_ms
        if not ok:
            count(st, "analyst")
            feed(st, "analyst", f"{name} refusé : {why}")
            log(st, f"[memecoins] {name} refusé : {why}")
            shadow_add(st, mint, name, _num(p, "priceUsd"), now_ms, refusal_group(why))
            if ctx.get("reg") is not None:
                regrets.observe(ctx["reg"], mint, name, _num(p, "priceUsd"), now_ms, why,
                                pair_metrics(p, now_ms))
            continue
        price, liq = _num(p, "priceUsd"), _num(p, "liquidity", "usd")
        stop = price * (1 - c["stop_pct"] / 100)
        qty = risk.position_size(st, cfg, "memecoins", price, stop, prices, c["frais_pct"], c["slippage_base_pct"],
                                 regime.climate(st, src)["mult"])
        if qty <= 0:
            log(st, f"[memecoins] {name} validé mais position trop petite (capital insuffisant)")
            continue
        slip = _slip(c, qty * price, liq)
        pos = broker.buy("memecoins", mint, price, qty, c["frais_pct"], slip, stop,
                         f"${name} : {info}, {why}",
                         extra={"name": f"${name}", "entry_liquidity": liq, "opened_ms": now_ms,
                                "met": {k: round(float(v), 4) for k, v in (mesures.get(mint, (None, {}))[1] or {}).items()},
                                "pair_url": p.get("url", ""), "pool": p.get("pairAddress")},
                         chart={"pool": p.get("pairAddress")})
        if pos:
            pos["last_price"] = price
            prices[f"memecoins:{mint}"] = price
            copied = info.startswith("COPIE")
            shadow_add(st, mint, name, price, now_ms, "acheté (copie)" if copied else "acheté")
            if ctx.get("reg") is not None:  # référence : ce que rendent les tokens qu'on prend vraiment
                regrets.observe(ctx["reg"], mint, name, price, now_ms, "acheté",
                                pair_metrics(p, now_ms), achete=True)
            count(st, "sniper")
            feed(st, "sniper", f"{'copie' if copied else 'achat'} ${name} ≈{qty * price:.2f}$")


# ---------------- suivi fantôme : les filtres évitent-ils vraiment les rugs ? ----------------
# Chaque token vérifié (acheté ou refusé) est noté avec son prix, puis on regarde son prix
# 24 h plus tard, quelle que soit notre décision. Si les tokens refusés s'effondrent plus
# souvent que les tokens achetés, les filtres font leur travail.
SHADOW_DELAY_MS = 24 * 3_600_000


def refusal_group(why):
    w = why.lower()
    if "rugcheck" in w or "lp verrouillée" in w:
        return "refusé (sécurité RugCheck)"
    if "aller-retour" in w:
        return "refusé (taxe / honeypot Jupiter)"
    return "refusé (vérification impossible)"


def shadow_add(st, mint, name, price, now_ms, decision):
    if price <= 0:
        return
    sh = st.setdefault("meme_shadow", [])
    if any(x["mint"] == mint and x["decision"] == decision for x in sh[-50:]):
        return
    sh.append({"mint": mint, "name": f"${name}" if not str(name).startswith("$") else name,
               "t": now_ms, "price": price, "decision": decision})
    del sh[:-600]


def shadow_resolve(st, src, now_ms, max_per_run=60):
    sh = st.get("meme_shadow") or []
    due = [x for x in sh if "change_24h" not in x and now_ms - x["t"] >= SHADOW_DELAY_MS][:max_per_run]
    if not due:
        return
    try:
        pairs = src.dex_best_pairs(list(dict.fromkeys(x["mint"] for x in due)))
    except Exception as e:  # noqa: BLE001
        log(st, f"[memecoins] suivi 24 h indisponible ({e})")
        return
    for x in due:
        p = pairs.get(x["mint"])
        price = _num(p, "priceUsd") if p else 0.0
        x["change_24h"] = price / x["price"] - 1 if price > 0 else -1.0  # disparu = perte totale


def shadow_stats(st):
    """Par décision : nombre, variation médiane à 24 h, part des tokens effondrés (> −50 % ou disparus)."""
    groups = {}
    for x in st.get("meme_shadow") or []:
        if "change_24h" in x:
            groups.setdefault(x["decision"], []).append(x["change_24h"])
    out = []
    for decision, ch in sorted(groups.items()):
        ch.sort()
        out.append({"decision": decision, "n": len(ch), "mediane": ch[len(ch) // 2],
                    "effondres": sum(1 for c in ch if c <= -0.5) / len(ch)})
    pending = sum(1 for x in st.get("meme_shadow") or [] if "change_24h" not in x)
    return out, pending
