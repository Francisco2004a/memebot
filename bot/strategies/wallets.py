"""Copie de portefeuilles rentables (« smart wallets ») sur Solana — en argent fictif.

Apprentissage (sans clé API, via les échanges publics de GeckoTerminal) :
  - sur les tokens qui montent et ont de la liquidité, on regarde qui a gagné de l'argent
    (plus vendu qu'acheté, bénéfice mesuré sur la fenêtre des ~300 derniers échanges) ;
  - un portefeuille devient « smart » après `victoires_min` tokens gagnants différents ;
  - les portefeuilles hyperactifs (bots, market makers) sont écartés.
Signal : au moins `wallets_min` smart wallets distincts ont acheté le même token dans les
`fenetre_min` dernières minutes. Le signal ne remplace jamais les vérifications de sécurité.
"""
from ..funnel import count, feed


def _cfg(cfg):
    return {"actif": True, "wallets_min": 2, "fenetre_min": 45, "apprentissage_pools": 5,
            "profit_min_usd": 200, "victoires_min": 2, "max_wallets": 300,
            **(cfg["memecoins"].get("copie") or {})}


def _pool(p):
    return p.get("pairAddress") if isinstance(p, dict) else None


def smart_set(st, k):
    w = st.get("wallets") or {}
    good = [(a, v) for a, v in w.items() if v["wins"] >= k["victoires_min"]]
    good.sort(key=lambda x: -x[1]["profit"])
    return {a for a, _ in good[:k["max_wallets"]]}


def learn(st, cfg, src, cand_pairs, now_ms):
    """Repère les portefeuilles gagnants sur des tokens qui montent."""
    k = _cfg(cfg)
    fetch = getattr(src, "gecko_trades", None)
    if not k["actif"] or not fetch:
        return
    c = cfg["memecoins"]
    rising = [p for p in cand_pairs.values()
              if _pool(p) and float((p.get("priceChange") or {}).get("h24") or 0) > 20
              and float((p.get("liquidity") or {}).get("usd") or 0) >= c["liquidite_min_usd"]]
    rising.sort(key=lambda p: -float((p.get("volume") or {}).get("h24") or 0))
    wallets = st.setdefault("wallets", {})
    done = st.setdefault("wallets_done", {})
    for p in rising[:k["apprentissage_pools"]]:
        pool = _pool(p)
        if now_ms - done.get(pool, 0) < 6 * 3_600_000:  # un pool n'est réétudié que toutes les 6 h
            continue
        try:
            trades = fetch(pool)
        except Exception:  # noqa: BLE001
            continue
        done[pool] = now_ms
        agg = {}
        for t in trades:
            a = agg.setdefault(t["wallet"], {"buy": 0.0, "sell": 0.0, "n": 0})
            a[t["kind"]] += t["usd"]
            a["n"] += 1
        for addr, a in agg.items():
            profit = a["sell"] - a["buy"]
            if a["n"] > 40 or a["buy"] < 100 or profit < k["profit_min_usd"]:
                continue  # hyperactif (bot) ou pas assez gagnant
            w = wallets.setdefault(addr, {"wins": 0, "profit": 0.0, "tokens": []})
            token = (p.get("baseToken") or {}).get("address", pool)
            if token in w["tokens"]:
                continue
            w["wins"] += 1
            w["profit"] += profit
            w["tokens"] = (w["tokens"] + [token])[-10:]
            count(st, "wallets")
    for addr in sorted(wallets, key=lambda a: wallets[a]["profit"])[:max(0, len(wallets) - 2000)]:
        del wallets[addr]
    for pool in [p for p, t in done.items() if now_ms - t > 48 * 3_600_000]:
        del done[pool]


def listen(st, cfg, src, now_ms, seconds=3):
    """Flux direct pump.fun (PumpPortal) : mémorise les achats des smart wallets (fenêtre glissante)."""
    k = _cfg(cfg)
    fetch = getattr(src, "pumpportal_trades", None)
    smart = smart_set(st, {**k, "victoires_min": k["victoires_min"]})
    buys = st.setdefault("wallet_buys", {})
    now_s = now_ms / 1000
    for mint in list(buys):  # nettoyage de la fenêtre
        buys[mint] = {w: t for w, t in buys[mint].items() if now_s - t <= k["fenetre_min"] * 60}
        if not buys[mint]:
            del buys[mint]
    if not k["actif"] or not fetch or not smart:
        return
    try:
        trades = fetch(sorted(smart), seconds)
    except Exception:  # noqa: BLE001
        return
    for t in trades:
        if t["kind"] == "buy" and t["wallet"] in smart:
            if t["wallet"] not in buys.get(t["mint"], {}):
                feed(st, "scout", f"smart wallet {t['wallet'][:4]}… achète {t['mint'][:5]}… ({t['sol']:.2f} SOL)")
            buys.setdefault(t["mint"], {})[t["wallet"]] = now_s


def stream_mints(st):
    return list((st.get("wallet_buys") or {}).keys())


def signals(st, cfg, src, cand_pairs, held, now_ms):
    """Tokens que plusieurs smart wallets viennent d'acheter. Retourne {mint: nb_wallets}."""
    k = _cfg(cfg)
    fetch = getattr(src, "gecko_trades", None)
    smart = smart_set(st, k)
    if not k["actif"] or len(smart) < k["wallets_min"]:
        return {}
    c = cfg["memecoins"]
    out = {}
    for mint, ws in (st.get("wallet_buys") or {}).items():  # signaux du flux direct
        if len(ws) >= k["wallets_min"] and mint in cand_pairs and mint not in held:
            out[mint] = len(ws)
            count(st, "copy_signals")
            feed(st, "scout", f"{len(ws)} smart wallets (direct) achètent {(cand_pairs[mint].get('baseToken') or {}).get('symbol', mint[:6])}")
    if not fetch:
        return out
    cands = [(m, p) for m, p in cand_pairs.items()
             if m not in held and _pool(p)
             and float((p.get("liquidity") or {}).get("usd") or 0) >= c["liquidite_min_usd"]]
    cands.sort(key=lambda mp: -float((mp[1].get("volume") or {}).get("h1") or 0))
    since = now_ms / 1000 - k["fenetre_min"] * 60
    for mint, p in cands[:8]:
        try:
            trades = fetch(_pool(p))
        except Exception:  # noqa: BLE001
            continue
        buyers = {t["wallet"] for t in trades if t["kind"] == "buy" and t["ts"] >= since and t["wallet"] in smart}
        buyers |= set((st.get("wallet_buys") or {}).get(mint, {}))
        if mint in out:
            continue
        if len(buyers) >= k["wallets_min"]:
            out[mint] = len(buyers)
            count(st, "copy_signals")
            feed(st, "scout", f"{len(buyers)} smart wallets achètent {(p.get('baseToken') or {}).get('symbol', mint[:6])}")
    return out
