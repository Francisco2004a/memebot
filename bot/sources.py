"""Sources de données gratuites, sans clé API.

- Kraken (cryptos)     : https://api.kraken.com
- Yahoo Finance (actions)
- DexScreener (memecoins Solana)
- RugCheck (sécurité des tokens)
- Jupiter (cotations achat/revente -> test anti-honeypot)
"""
from .http import SourceError, get_json

SOL_MINT = "So11111111111111111111111111111111111111112"


# ---------------- Kraken ----------------
def kraken_ohlc(pair, interval):
    """Retourne (bougies_closes, prix_actuel). Bougie = dict(t,o,h,l,c,v)."""
    data = get_json("https://api.kraken.com/0/public/OHLC",
                    {"pair": pair, "interval": interval})
    if data.get("error"):
        raise SourceError(f"Kraken {pair}: {data['error']}")
    res = data["result"]
    key = next(k for k in res if k != "last")
    rows = res[key]
    candles = [dict(t=int(r[0]), o=float(r[1]), h=float(r[2]), l=float(r[3]),
                    c=float(r[4]), v=float(r[6])) for r in rows]
    if len(candles) < 2:
        raise SourceError(f"Kraken {pair}: pas assez de bougies")
    current_price = candles[-1]["c"]
    return candles[:-1], current_price  # la dernière bougie n'est pas encore close


# ---------------- Yahoo Finance ----------------
def yahoo_daily(symbol):
    """Retourne (bougies_daily, prix_actuel, marché_ouvert)."""
    data = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                    {"range": "2y", "interval": "1d"})
    res = (data.get("chart") or {}).get("result")
    if not res:
        raise SourceError(f"Yahoo {symbol}: pas de données")
    res = res[0]
    q = res["indicators"]["quote"][0]
    candles = []
    for i, t in enumerate(res.get("timestamp", [])):
        o, h, l, c, v = q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]
        if None in (o, h, l, c):
            continue
        candles.append(dict(t=int(t), o=o, h=h, l=l, c=c, v=v or 0))
    meta = res.get("meta", {})
    price = meta.get("regularMarketPrice") or (candles[-1]["c"] if candles else None)
    if not candles or price is None:
        raise SourceError(f"Yahoo {symbol}: données vides")
    return candles, float(price)


# ---------------- DexScreener ----------------
def dex_candidates():
    """Adresses de tokens Solana récemment mis en avant (profils + boosts)."""
    mints = []
    for url in ("https://api.dexscreener.com/token-profiles/latest/v1",
                "https://api.dexscreener.com/token-boosts/latest/v1",
                "https://api.dexscreener.com/token-boosts/top/v1"):
        try:
            for item in get_json(url) or []:
                if item.get("chainId") == "solana" and item.get("tokenAddress"):
                    if item["tokenAddress"] not in mints:
                        mints.append(item["tokenAddress"])
        except SourceError:
            continue
    for m in gecko_pool_mints() + rugcheck_lists() + dex_takeovers():  # sources supplémentaires
        if m not in mints:
            mints.append(m)
    return mints


def rugcheck_lists():
    """Tokens « tendance » et « nouveaux » vus par RugCheck (gratuit, sans clé)."""
    out = []
    for path in ("stats/trending", "stats/new_tokens", "stats/recent"):
        try:
            data = get_json(f"https://api.rugcheck.xyz/v1/{path}", retries=1)
        except SourceError:
            continue
        for item in (data if isinstance(data, list) else []):
            m = item.get("mint") if isinstance(item, dict) else None
            if m and m not in out:
                out.append(m)
    return out[:60]


def dex_takeovers():
    """Tokens repris par leur communauté (DexScreener) : signal social."""
    try:
        data = get_json("https://api.dexscreener.com/community-takeovers/latest/v1", retries=1)
    except SourceError:
        return []
    return [i["tokenAddress"] for i in (data if isinstance(data, list) else [])
            if i.get("chainId") == "solana" and i.get("tokenAddress")][:30]


def fear_greed():
    """Indice peur/avidité crypto 0-100 (alternative.me, gratuit)."""
    data = get_json("https://api.alternative.me/fng/?limit=1", retries=1)
    return int(data["data"][0]["value"])


def gecko_pool_mints():
    """Tokens des pools Solana « tendance » et « nouveaux » (GeckoTerminal, gratuit, sans clé)."""
    out = []
    for kind in ("trending_pools", "new_pools"):
        try:
            data = get_json(f"https://api.geckoterminal.com/api/v2/networks/solana/{kind}", retries=1)
        except SourceError:
            continue
        for pool in (data or {}).get("data") or []:
            tid = (((pool.get("relationships") or {}).get("base_token") or {}).get("data") or {}).get("id", "")
            if tid.startswith("solana_") and tid[7:] not in out:
                out.append(tid[7:])
    return out


def pumpportal_trades(wallets, seconds=3):
    """Écoute en direct (PumpPortal, gratuit) les échanges des portefeuilles suivis sur pump.fun.
    Retourne [{wallet, mint, kind(buy/sell), sol}]. Sans résultat si le service est injoignable."""
    import json
    import time as _t
    try:
        from websockets.sync.client import connect
    except ImportError:
        return []
    out = []
    try:
        with connect("wss://pumpportal.fun/api/data", open_timeout=6, close_timeout=2) as ws:
            ws.send(json.dumps({"method": "subscribeAccountTrade", "keys": list(wallets)[:150]}))
            end = _t.time() + seconds
            while _t.time() < end:
                try:
                    msg = ws.recv(timeout=max(0.2, end - _t.time()))
                except TimeoutError:
                    break
                try:
                    d = json.loads(msg)
                except ValueError:
                    continue
                if d.get("txType") in ("buy", "sell") and d.get("mint") and d.get("traderPublicKey"):
                    out.append({"wallet": d["traderPublicKey"], "mint": d["mint"], "kind": d["txType"],
                                "sol": float(d.get("solAmount") or 0)})
    except Exception:  # noqa: BLE001 — flux optionnel : jamais bloquant
        return out
    return out


def pumpportal_launches(watch_mints, seconds=4, follow_max=20):
    """Écoute PumpPortal (gratuit) : nouveaux tokens pump.fun + échanges des tokens suivis.
    Chaque nouveau token est suivi aussitôt, pour connaître son prix quelques secondes après.
    Retourne {"new": [{mint, name, symbol, price_sol, mcap_sol, dev_sol}],
              "trades": {mint: {"price_sol", "n", "mcap_sol"}}}. Vide si le service est injoignable."""
    import json
    import time as _t
    out = {"new": [], "trades": {}}
    try:
        from websockets.sync.client import connect
    except ImportError:
        return out
    try:
        with connect("wss://pumpportal.fun/api/data", open_timeout=6, close_timeout=2) as ws:
            ws.send(json.dumps({"method": "subscribeNewToken"}))
            if watch_mints:
                ws.send(json.dumps({"method": "subscribeTokenTrade", "keys": list(watch_mints)[:50]}))
            followed = 0
            end = _t.time() + seconds
            while _t.time() < end:
                try:
                    msg = ws.recv(timeout=max(0.2, end - _t.time()))
                except TimeoutError:
                    break
                try:
                    d = json.loads(msg)
                    mint = d.get("mint")
                    price = float(d["vSolInBondingCurve"]) / float(d["vTokensInBondingCurve"])
                except (ValueError, KeyError, TypeError, ZeroDivisionError, AttributeError):
                    continue
                if not mint or price <= 0:
                    continue
                t = out["trades"].setdefault(mint, {"n": 0})
                t["price_sol"], t["mcap_sol"] = price, float(d.get("marketCapSol") or 0)
                if d.get("txType") == "create":
                    out["new"].append({"mint": mint, "name": str(d.get("name") or "")[:30],
                                       "symbol": str(d.get("symbol") or "")[:12], "price_sol": price,
                                       "mcap_sol": float(d.get("marketCapSol") or 0),
                                       "dev_sol": float(d.get("solAmount") or 0)})
                    if followed < follow_max:
                        ws.send(json.dumps({"method": "subscribeTokenTrade", "keys": [mint]}))
                        followed += 1
                elif d.get("txType") in ("buy", "sell"):
                    t["n"] += 1
    except Exception:  # noqa: BLE001 — flux optionnel : jamais bloquant
        return out
    return out


def gecko_trades(pool):
    """Derniers échanges d'un pool : [{wallet, kind(buy/sell), usd, ts}] (gratuit, ~300 échanges)."""
    data = get_json(f"https://api.geckoterminal.com/api/v2/networks/solana/pools/{pool}/trades", retries=1)
    out = []
    for t in (data or {}).get("data") or []:
        a = t.get("attributes") or {}
        try:
            ts = int(__import__("datetime").datetime.fromisoformat(
                a["block_timestamp"].replace("Z", "+00:00")).timestamp())
            out.append({"wallet": a["tx_from_address"], "kind": a["kind"],
                        "usd": float(a.get("volume_in_usd") or 0), "ts": ts})
        except (KeyError, ValueError, TypeError):
            continue
    return out


def dex_best_pairs(mints, prefer=None):
    """Pour chaque token, sa paire — celle qu'on suit déjà si on en suit une, sinon la plus liquide.

    Un même jeton existe souvent sur plusieurs pools, à des prix différents. Prendre « la plus
    liquide » à chaque passage faisait changer de pool en cours de position : le bot voyait
    alors un saut de prix qui n'existait pas et vendait dessus. On garde donc le pool d'achat
    (`prefer`) tant qu'il est là.
    """
    prefer = prefer or {}
    best, epingle = {}, {}
    for i in range(0, len(mints), 30):
        chunk = mints[i:i + 30]
        pairs = get_json("https://api.dexscreener.com/tokens/v1/solana/" + ",".join(chunk)) or []
        for p in pairs:
            mint = (p.get("baseToken") or {}).get("address")
            if not mint:
                continue
            if prefer.get(mint) and p.get("pairAddress") == prefer[mint]:
                epingle[mint] = p
                continue
            liq = (p.get("liquidity") or {}).get("usd") or 0
            if mint not in best or liq > ((best[mint].get("liquidity") or {}).get("usd") or 0):
                best[mint] = p
    best.update(epingle)          # le pool d'origine gagne toujours
    return best


# ---------------- RugCheck ----------------
def rugcheck_summary(mint):
    return get_json(f"https://api.rugcheck.xyz/v1/tokens/{mint}/report/summary")


# ---------------- Jupiter ----------------
def jupiter_quote(input_mint, output_mint, amount):
    return get_json("https://lite-api.jup.ag/swap/v1/quote",
                    {"inputMint": input_mint, "outputMint": output_mint,
                     "amount": int(amount), "slippageBps": 300})


def roundtrip_loss_pct(mint, sol_lamports=500_000_000):
    """Simule achat 0,5 SOL -> token puis revente token -> SOL.
    Retourne la perte en % (taxes cachées / honeypot si énorme)."""
    buy = jupiter_quote(SOL_MINT, mint, sol_lamports)
    out_tokens = int(buy["outAmount"])
    if out_tokens <= 0:
        raise SourceError("Jupiter: achat impossible")
    sell = jupiter_quote(mint, SOL_MINT, out_tokens)
    back = int(sell["outAmount"])
    return (1 - back / sol_lamports) * 100


# ---------------- GeckoTerminal (graphiques des memecoins) ----------------
def gecko_ohlcv(pool, aggregate=15, limit=96):
    """Bougies 15 min d'un pool Solana (gratuit, sans clé). Retourne une liste triée."""
    data = get_json(f"https://api.geckoterminal.com/api/v2/networks/solana/pools/{pool}/ohlcv/minute",
                    {"aggregate": aggregate, "limit": limit}, retries=1)
    rows = (((data or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
    return sorted((dict(t=int(r[0]), o=float(r[1]), h=float(r[2]), l=float(r[3]), c=float(r[4]),
                        v=float(r[5])) for r in rows), key=lambda x: x["t"])
