"""Mode RÉEL (désactivé par défaut) : exécute vraiment les achats/ventes memecoins via Jupiter (Solana).

Sécurités — il faut TOUT cela pour que de l'argent réel bouge :
  1. config.yaml : live.actif: true ET live.dry_run: false
  2. Secret GitHub LIVE_CONFIRM = OUI
  3. Secret GitHub SOLANA_PRIVATE_KEY = clé d'un portefeuille Phantom DÉDIÉ (jamais ton portefeuille principal)
En plus : plafond total (live.plafond_total_usd), mise fixe par trade, jamais d'achat si le bot est en pause.
Le bot paper reste la référence : chaque achat/vente fictif des memecoins est répliqué en réel, en petit.
Les ventes (stops, take-profit) sont toujours exécutées, même en pause.
"""
import base64
import os
import time

import requests

from .http import UA, SourceError, get_json
from .state import log

SOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
QUOTE = "https://lite-api.jup.ag/swap/v1/quote"
SWAP = "https://lite-api.jup.ag/swap/v1/swap"
DEFAULTS = {"actif": False, "dry_run": True, "plafond_total_usd": 50, "mise_usd": 5,
            "slippage_bps": 500, "priority_fee_lamports": 150000,
            "rpc_url": "https://api.mainnet-beta.solana.com"}


def conf(cfg):
    return {**DEFAULTS, **(cfg.get("live") or {})}


def armed(cfg):
    return bool(conf(cfg)["actif"]) and os.environ.get("LIVE_CONFIRM") == "OUI" and bool(os.environ.get("SOLANA_PRIVATE_KEY"))


# ---------------- primitives réseau (remplacées dans les tests) ----------------
def _keypair():
    from solders.keypair import Keypair
    return Keypair.from_base58_string(os.environ["SOLANA_PRIVATE_KEY"].strip())


def _rpc(c, method, params):
    r = requests.post(c["rpc_url"], json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                      headers=UA, timeout=20)
    r.raise_for_status()
    out = r.json()
    if "error" in out:
        raise SourceError(f"RPC {method}: {out['error']}")
    return out["result"]


def sol_price_usd():
    q = get_json(QUOTE, {"inputMint": SOL, "outputMint": USDC, "amount": 10 ** 9, "slippageBps": 100})
    return int(q["outAmount"]) / 1e6


def token_balance_raw(c, owner, mint):
    res = _rpc(c, "getTokenAccountsByOwner", [owner, {"mint": mint}, {"encoding": "jsonParsed"}])
    return sum(int(a["account"]["data"]["parsed"]["info"]["tokenAmount"]["amount"]) for a in res["value"])


def swap(c, input_mint, output_mint, amount_raw):
    """Devis + transaction Jupiter, signature, envoi, confirmation. Retourne la signature."""
    from solders.transaction import VersionedTransaction
    kp = _keypair()
    quote = get_json(QUOTE, {"inputMint": input_mint, "outputMint": output_mint,
                             "amount": int(amount_raw), "slippageBps": c["slippage_bps"]})
    r = requests.post(SWAP, json={"quoteResponse": quote, "userPublicKey": str(kp.pubkey()),
                                  "dynamicComputeUnitLimit": True,
                                  "prioritizationFeeLamports": c["priority_fee_lamports"]},
                      headers=UA, timeout=25)
    r.raise_for_status()
    tx = VersionedTransaction.from_bytes(base64.b64decode(r.json()["swapTransaction"]))
    signed = VersionedTransaction(tx.message, [kp])
    sig = _rpc(c, "sendTransaction", [base64.b64encode(bytes(signed)).decode(),
                                      {"encoding": "base64", "skipPreflight": False, "maxRetries": 3}])
    for _ in range(30):  # confirmation (~45 s max)
        time.sleep(1.5)
        stt = _rpc(c, "getSignatureStatuses", [[sig], {"searchTransactionHistory": True}])["value"][0]
        if stt:
            if stt.get("err"):
                raise SourceError(f"transaction échouée : {stt['err']}")
            if stt.get("confirmationStatus") in ("confirmed", "finalized"):
                return sig
    raise SourceError(f"transaction non confirmée ({sig})")


def owner_address():
    return str(_keypair().pubkey())


# ---------------- logique ----------------
def engaged(st):
    return sum((st.get("live", {}).get("engaged") or {}).values())


def buy_amount(st, c):
    """Montant en $ à engager pour un achat, 0 si le plafond est atteint."""
    room = c["plafond_total_usd"] - engaged(st)
    usd = min(c["mise_usd"], room)
    return round(usd, 2) if usd >= 2 else 0.0


def process(st, cfg, events, tg=None):
    c = conf(cfg)
    evs = [e for e in events if e.get("market") == "memecoins"]
    if not c["actif"] or not evs:
        return
    if not armed(cfg):
        if not st.setdefault("live", {}).get("warned"):
            st["live"]["warned"] = True
            log(st, "[LIVE] demandé mais NON armé (LIVE_CONFIRM / SOLANA_PRIVATE_KEY manquants) : aucun ordre réel")
        return
    ledger = st.setdefault("live", {}).setdefault("engaged", {})
    for ev in evs:
        mint = ev["symbol"]
        name = ev.get("name", mint[:6])
        try:
            if ev["kind"] == "ACHAT":
                if st["paused"]:
                    continue
                usd = buy_amount(st, c)
                if usd <= 0:
                    log(st, f"[LIVE] achat {name} ignoré : plafond de {c['plafond_total_usd']} $ atteint")
                    continue
                if c["dry_run"]:
                    log(st, f"[LIVE dry-run] achèterait {name} pour {usd} $")
                    ledger[mint] = ledger.get(mint, 0) + usd
                    continue
                lamports = int(usd / sol_price_usd() * 1e9)
                sig = swap(c, SOL, mint, lamports)
                ledger[mint] = ledger.get(mint, 0) + usd
                log(st, f"[LIVE] ACHAT réel {name} {usd} $ — tx {sig}")
                if tg:
                    tg.send(f"💸 <b>ACHAT RÉEL</b> {name} — {usd} $\nhttps://solscan.io/tx/{sig}")
            elif ev["kind"] == "VENTE" and mint in ledger:
                fraction = 0.5 if ev.get("partial") else 1.0
                fraction = ev.get("fraction", fraction)
                if c["dry_run"]:
                    log(st, f"[LIVE dry-run] vendrait {fraction * 100:.0f} % de {name}")
                else:
                    bal = token_balance_raw(c, owner_address(), mint)
                    amount = int(bal * fraction) if fraction < 0.999 else bal
                    if amount <= 0:
                        log(st, f"[LIVE] vente {name} : aucun solde on-chain")
                    else:
                        sig = swap(c, mint, SOL, amount)
                        log(st, f"[LIVE] VENTE réelle {name} {fraction * 100:.0f} % — tx {sig}")
                        if tg:
                            tg.send(f"💸 <b>VENTE RÉELLE</b> {name} ({fraction * 100:.0f} %)\nhttps://solscan.io/tx/{sig}")
                if fraction >= 0.999:
                    del ledger[mint]
                else:
                    ledger[mint] *= (1 - fraction)
        except Exception as e:  # noqa: BLE001 — une erreur réseau ne doit jamais bloquer le bot
            log(st, f"[LIVE] erreur {ev['kind']} {name} : {e}")
            if tg:
                tg.send(f"⚠️ Ordre réel échoué ({name}) : {e}")
