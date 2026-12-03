"""Point d'entrée : un passage complet du bot (lancé toutes les 15 min par GitHub Actions).

Usage :
  python -m bot.main               # passage normal
  python -m bot.main --action resume   # lever la pause / réactiver les stratégies coupées
  python -m bot.main --action reset    # tout remettre à zéro (capital de départ)
"""
import argparse
import os
import traceback

import yaml

from . import report, risk, sources, state
from .broker import PaperBroker
from .notify import make_notifier
from .state import iso, log, now_utc
from .strategies import actions, crypto, memecoins

STRATEGIES = {"crypto": crypto, "actions": actions, "memecoins": memecoins}


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if cfg.get("mode") != "paper":
        raise SystemExit("Cette version ne fonctionne qu'en mode paper (argent fictif).")
    total = sum(cfg["allocation"].values())
    if abs(total - 1) > 1e-6:
        raise SystemExit(f"allocation doit faire 1.0 (actuellement {total})")
    return cfg


def run_once(cfg, st, src=sources, action="run", ctx_extra=None):
    notify = make_notifier(cfg)
    if action == "test":
        notify("✅ MemeBot Pro : Telegram est bien connecté ! Tu recevras une alerte à chaque achat/vente et un rapport chaque soir.")
        log(st, "Message de test Telegram envoyé")
    if action == "reset":
        st = state.new_state(cfg)
        log(st, "♻️ Remise à zéro du portefeuille fictif")
    elif action == "resume":
        st["paused"], st["pause_reason"] = False, ""
        for m in state.MARKETS:
            st["markets"][m]["enabled"], st["markets"][m]["disabled_reason"] = True, ""
        # le mois repart de l'équité actuelle pour ne pas re-déclencher la pause immédiatement
        st["month"] = {}
        st["day"] = {}
        log(st, "▶️ Relance manuelle : pause levée, stratégies réactivées")

    prices = dict(st.get("last_prices", {}))
    buys_allowed, block_reason = risk.update_periods(st, cfg, prices)
    broker = PaperBroker(st, notify)
    ctx = {"st": st, "cfg": cfg, "broker": broker, "prices": prices, "src": src,
           "buys_allowed": buys_allowed}
    ctx.update(ctx_extra or {})

    for name, module in STRATEGIES.items():
        try:
            module.run(ctx)
        except Exception as e:  # noqa: BLE001 — une stratégie qui plante ne bloque pas les autres
            log(st, f"[{name}] ERREUR : {e}")
            traceback.print_exc()

    # Coupe-circuits après les mouvements de prix de ce passage
    buys_allowed, block_reason = risk.update_periods(st, cfg, prices)
    risk.judge_strategies(st, cfg)

    total = risk.total_equity(st, prices)
    st["equity_history"].append({"t": iso(), "total": round(total, 4),
                                 **{m: round(risk.market_equity(st, m, prices), 4) for m in state.MARKETS}})
    st["last_prices"] = prices

    # Rapport quotidien Telegram
    now = now_utc()
    today = now.strftime("%Y-%m-%d")
    if now.hour >= cfg.get("telegram", {}).get("rapport_quotidien_heure_utc", 20) and st.get("last_daily_report") != today:
        st["last_daily_report"] = today
        m_pct = (total / st["month"]["start_equity"] - 1) * 100
        d_pct = (total / st["day"]["start_equity"] - 1) * 100
        npos = sum(len(st["markets"][m]["positions"]) for m in state.MARKETS)
        notify(f"📊 Rapport du jour : {total:.2f} $ | jour {d_pct:+.2f} % | mois {m_pct:+.2f} % | {npos} positions")
    return st, prices, buys_allowed, block_reason


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", default="run", choices=["run", "resume", "reset", "test"])
    args = ap.parse_args()
    cfg = load_config()
    st = state.load(cfg)
    st, prices, buys_allowed, reason = run_once(cfg, st, action=args.action)
    state.save(st)
    md, svg = report.build(st, cfg, prices, buys_allowed, reason)
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(md)
    with open("equity.svg", "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Total : {risk.total_equity(st, prices):.2f} $")


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    main()
