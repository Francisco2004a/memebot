"""Stratégie LANCEMENTS PUMP.FUN — test en argent fictif.

Idée : acheter un token pump.fun quelques secondes après sa création, et revendre vite,
avant la chute. Les robots « snipers » achètent dans la même seconde que le lancement :
le bot arrive après eux. On le simule honnêtement :
  - prix d'entrée = dernier prix vu quelques secondes après la création, + 5 % de retard
  - frais pump.fun 1 % + priority fee
  - un token qui n'échange plus est vendu à moitié prix (en vrai, on ne pourrait pas sortir)

ACHAT (à chaque passage rapide, ~toutes les 10 s, écoute de 4 s du flux PumpPortal) :
  - token créé pendant l'écoute, tout début de courbe (market cap ≤ 60 SOL)
  - le créateur ne s'est pas acheté une grosse part (≤ 3 SOL)
  - mise fixe de 3 % du capital « lancements », 5 positions et 12 achats par heure au maximum
VENTE :
  - stop-loss à −30 %
  - à +40 % : vente de la moitié, stop au prix d'entrée, puis trailing stop de 25 %
  - sortie après 20 min quoi qu'il arrive
  - plus aucun échange depuis 5 min -> sortie à moitié prix
"""
import time

from .. import risk
from ..funnel import feed


def sol_usd(src, prices):
    if prices.get("crypto:SOL"):
        return prices["crypto:SOL"]
    try:
        _, p = src.kraken_ohlc("SOLUSD", 15)
        prices["crypto:SOL"] = p
        return p
    except Exception:  # noqa: BLE001
        return None


def run(ctx):
    st, cfg, broker, prices, src = ctx["st"], ctx["cfg"], ctx["broker"], ctx["prices"], ctx["src"]
    c = cfg["lancements"]
    mk = st["markets"]["lancements"]
    listen = getattr(src, "pumpportal_launches", None)
    if not listen or not c.get("actif", True):
        return
    sol = sol_usd(src, prices)
    if not sol:
        return
    fix_v2(st, mk)
    # on suit les positions ET la salle d'attente : sans leur prix, les jetons en attente
    # seraient tous déclarés morts, quoi qu'ils fassent vraiment.
    attendus = list((st["last_eval"].get("lancements_attente") or {}))
    data = listen(list(mk["positions"]) + attendus[:20], c["ecoute_secondes"])
    now = ctx.get("now_s") or time.time()
    fee, slip = c["frais_pct"], c["slippage_pct"]
    stats = st["last_eval"].setdefault("lancements", {"vus": 0, "refusés": 0, "achetés": 0})

    # Prix des tokens détenus : DexScreener (gratuit). Le flux d'échanges PumpPortal par token
    # n'arrive plus sans clé payante : sans cette source, tous les prix restaient figés.
    dex = getattr(src, "dex_best_pairs", None)
    a_suivre = list(mk["positions"]) + attendus[:25]
    dex_px = {}                     # prix venant de DexScreener uniquement
    if dex and a_suivre:
        try:
            pairs = dex(a_suivre, {m: mk["positions"][m].get("pool")
                                   for m in mk["positions"] if mk["positions"][m].get("pool")})
        except Exception:  # noqa: BLE001
            pairs = {}
        for mint, pair in pairs.items():
            try:
                px = float(pair.get("priceUsd") or 0)
            except (TypeError, ValueError):
                px = 0
            if px <= 0:
                continue
            m5 = (pair.get("txns") or {}).get("m5") or {}
            data["trades"][mint] = {"price_sol": px / sol,
                                    "n": (m5.get("buys") or 0) + (m5.get("sells") or 0)}
            dex_px[mint] = {"price_sol": px / sol, "pool": pair.get("pairAddress")}

    # ---- gestion des positions ----
    for mint, pos in list(mk["positions"].items()):
        t = data["trades"].get(mint)
        if t and t.get("price_sol"):
            pos["last_price"] = t["price_sol"] * sol
            if t.get("n"):
                pos["last_trade_s"] = now
        price = pos["last_price"]
        prices[f"lancements:{mint}"] = price
        pos["highest"] = max(pos["highest"], price)
        gain = (price / pos["entry_price"] - 1) * 100
        age_min = (now - pos["opened_s"]) / 60
        reason, px = None, price
        if gain <= -c["stop_pct"]:
            reason = f"stop-loss touché ({gain:.0f} %)"
        elif not pos["tp_done"] and gain >= c["tp_partiel_pct"]:
            broker.sell("lancements", mint, price, fee, slip, f"take profit partiel à {gain:+.0f} %",
                        fraction=c["tp_partiel_part"])
            pos["tp_done"] = True
            pos["stop"] = pos["entry_price"]
            continue
        elif pos["tp_done"] and price <= pos["highest"] * (1 - c["trailing_pct"] / 100):
            reason = "trailing stop touché"
        elif pos["tp_done"] and price <= pos["stop"]:
            reason = "retour au prix d'entrée"
        elif age_min >= c["duree_max_minutes"]:
            reason = f"durée max ({c['duree_max_minutes']} min) : sortie"
        elif now - pos.get("last_trade_s", pos["opened_s"]) > c["sans_echange_minutes"] * 60:
            reason, px = "plus aucun échange : sortie à moitié prix", price * 0.5
        if reason:
            broker.sell("lancements", mint, px, fee, slip, reason)

    # ---- nouveaux lancements ----
    seen = st["last_eval"].setdefault("lancements_seen", {})
    for k in [k for k, v in seen.items() if now - v > 86400]:
        del seen[k]
    buys = [x for x in st["last_eval"].get("lancements_buys", []) if now - x < 3600]
    # ---- salle d'attente : on laisse passer les premières minutes avant d'acheter ----
    # 33 % des lancements achetés à la seconde cessaient d'être échangés et partaient à
    # moitié prix. On note donc le lancement, et on ne l'achète que s'il vit encore après
    # « attente_minutes ». Mettre 0 pour revenir à l'achat immédiat.
    attente = float(c.get("attente_minutes", 0) or 0)
    salle = st["last_eval"].setdefault("lancements_attente", {})
    candidats = []
    for tok in data["new"]:
        mint = tok["mint"]
        if mint in seen:
            continue
        seen[mint] = now
        stats["vus"] += 1
        if not tok["symbol"] or tok["mcap_sol"] > c["mcap_max_sol"] or tok["dev_sol"] > c["achat_dev_max_sol"]:
            stats["refusés"] += 1
            continue
        if attente <= 0:
            candidats.append(tok)
        else:
            salle[mint] = {"t": now, "sym": tok["symbol"], "mcap": tok["mcap_sol"],
                           "dev": tok["dev_sol"], "px0": tok["price_sol"]}
    for mint, w in list(salle.items()):
        age = (now - w["t"]) / 60
        if age > attente + 10:
            del salle[mint]                      # on l'a perdu de vue, on oublie
            continue
        if age < attente:
            continue
        del salle[mint]
        # On exige un prix DexScreener : les sorties s'y réfèrent aussi. Acheter au prix de la
        # courbe de bonding PumpPortal puis sortir au prix DexScreener faisait apparaître des
        # gains et des pertes qui n'existaient pas (jusqu'à 60 points en quelques secondes).
        echange = dex_px.get(mint) or {}
        px_sol = echange.get("price_sol")
        if not px_sol:
            if age < attente + 4:
                salle[mint] = w                  # pas encore de prix : on lui laisse 4 min de plus
                continue
            stats["refusés"] += 1
            feed(st, "sniper", f"${w['sym']} abandonné : plus aucun échange après {age:.0f} min")
            continue                             # mort-né : exactement ce qu'on veut éviter
        if px_sol < w["px0"] * (1 + c.get("survie_hausse_min_pct", 0) / 100):
            stats["refusés"] += 1
            continue
        candidats.append({"mint": mint, "symbol": w["sym"], "mcap_sol": w["mcap"],
                          "dev_sol": w["dev"], "price_sol": px_sol, "survivant": True})
    for tok in candidats:
        mint = tok["mint"]
        if not risk.can_open(st, cfg, "lancements", ctx["buys_allowed"]) or len(buys) >= c["achats_max_heure"]:
            break
        price = (data["trades"].get(mint, {}).get("price_sol") or tok["price_sol"]) * sol
        eq = risk.market_equity(st, "lancements", prices)
        value = min(eq * c["mise_pct"] / 100, mk["cash"] / (1 + fee / 100))
        if value < cfg["risque"]["ordre_min_usd"] or price <= 0:
            break
        qty = value / (price * (1 + slip / 100))
        quand = (f"toujours échangé {attente:.0f} min après son lancement" if tok.get("survivant")
                 else "lancement pump.fun il y a quelques secondes")
        reason = (f"${tok['symbol']} : {quand}, "
                  f"market cap {tok['mcap_sol']:.0f} SOL, achat du créateur {tok['dev_sol']:.1f} SOL")
        p = broker.buy("lancements", mint, price, qty, fee, slip, price * (1 - c["stop_pct"] / 100), reason,
                       extra={"name": f"${tok['symbol']}", "opened_s": now, "last_trade_s": now,
                              "pool": tok.get("pool"),
                              "met": {"mcap_sol": tok["mcap_sol"], "dev_sol": tok["dev_sol"],
                                      "attente_min": attente}})
        if p:
            p["last_price"] = price
            buys.append(now)
            stats["achetés"] += 1
    st["last_eval"]["lancements_buys"] = buys


def fix_v2(st, mk):
    """Annule une seule fois les trades faussés par le bug de prix figés (v1) et rend leur capital."""
    if st["last_eval"].get("lancements_v", 1) >= 2:
        return
    bad = [t for t in st["closed_trades"] if t["market"] == "lancements"]
    if bad:
        st["closed_trades"] = [t for t in st["closed_trades"] if t["market"] != "lancements"]
        st.setdefault("trades_annules", []).extend(bad)
        mk["cash"] -= sum(t["pnl"] for t in bad)
        from ..state import log
        log(st, f"[lancements] {len(bad)} trades annulés (bug : prix jamais mis à jour), capital rendu")
    st["last_eval"]["lancements_v"] = 2
