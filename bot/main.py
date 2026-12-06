"""Point d'entrée : un passage complet du bot (lancé toutes les 15 min par GitHub Actions).

Usage :
  python -m bot.main               # passage normal
  python -m bot.main --action resume   # lever la pause / réactiver les stratégies coupées
  python -m bot.main --action reset    # tout remettre à zéro (capital de départ)
"""
import argparse
import os
import time
import traceback
from datetime import datetime, timezone

import yaml

from . import pricelog, regrets, report, risk, sources, state, tgbot
from .broker import PaperBroker
from .state import iso, log, now_utc
from .telegram import Telegram, esc
from .strategies import actions, crypto, gold, launches, memecoins

STRATEGIES = {"crypto": crypto, "actions": actions, "memecoins": memecoins, "or": gold, "lancements": launches}


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if cfg.get("mode") != "paper":
        raise SystemExit("Cette version ne fonctionne qu'en mode paper (argent fictif).")
    total = sum(cfg["allocation"].values())
    if abs(total - 1) > 1e-6:
        raise SystemExit(f"allocation doit faire 1.0 (actuellement {total})")
    return cfg


def run_once(cfg, st, src=sources, action="run", ctx_extra=None, tg=None):
    tg = tg or Telegram(cfg)
    if action == "test":
        from .notify import test_telegram
        log(st, test_telegram())
        tg.send(tgbot.help_text())
    if action == "reset":
        st = state.new_state(cfg)
        log(st, "♻️ Remise à zéro du portefeuille fictif")
    elif action == "resume":
        st["paused"], st["pause_reason"], st["manual_pause"] = False, "", False
        for m in state.MARKETS:
            st["markets"][m]["enabled"], st["markets"][m]["disabled_reason"] = True, ""
        st["month"], st["day"] = {}, {}  # le mois repart du capital actuel
        log(st, "▶️ Relance manuelle : pause levée, stratégies réactivées")

    prices = dict(st.get("last_prices", {}))
    tgbot.handle_commands(tg, st, cfg, prices)  # avant les stratégies : /pause s'applique tout de suite

    # bilan du mois écoulé
    prev_month, prev_start = st["month"].get("month"), st["month"].get("start_equity")
    prev_total = risk.total_equity(st, prices)
    buys_allowed, block_reason = risk.update_periods(st, cfg, prices)
    if prev_month and prev_start and st["month"].get("month") != prev_month:
        ret = prev_total / prev_start - 1
        st.setdefault("month_history", []).append(
            {"mois": prev_month, "rendement": ret, "debut": prev_start, "fin": prev_total})
        log(st, f"Bilan {prev_month} : {ret * 100:+.2f} %")
        tgbot.send_month_review(tg, st, cfg, prev_month, ret, prev_start, prev_total)

    broker = PaperBroker(st, record=True)
    reg = ctx_extra.pop("reg", None) if ctx_extra else None
    reg = regrets.load() if reg is None else reg
    ctx = {"st": st, "cfg": cfg, "broker": broker, "prices": prices, "src": src,
           "buys_allowed": buys_allowed, "reg": reg}
    ctx.update(ctx_extra or {})
    only = ctx.get("only")
    errors = st.setdefault("error_streak", {})
    for name, module in STRATEGIES.items():
        if only and name not in only:
            continue
        try:
            module.run(ctx)
            errors[name] = 0
        except Exception as e:  # noqa: BLE001 — une stratégie qui plante ne bloque pas les autres
            log(st, f"[{name}] ERREUR : {e}")
            traceback.print_exc()
            errors[name] = errors.get(name, 0) + 1
            if errors[name] == 8:  # alerte une seule fois par série d'erreurs
                tg.send(f"⚠️ <b>Stratégie {esc(name)} en erreur</b> (8 passages de suite)\n{esc(str(e)[:300])}")

    from . import live
    live.process(st, cfg, broker.events, tg)  # mode réel (désactivé par défaut)

    # coupe-circuits après les mouvements de prix de ce passage
    was_paused = st["paused"]
    enabled_before = {m: st["markets"][m]["enabled"] for m in state.MARKETS}
    buys_allowed, block_reason = risk.update_periods(st, cfg, prices)
    reveils = risk.wake_strategies(st, cfg)   # une stratégie endormie se relance toute seule
    risk.judge_strategies(st, cfg)
    if reveils:
        tg.send("⏰ <b>Réveil</b>\n" + "\n".join(
            f"• {esc(report.LABELS.get(m, m))} reprend ses achats, à taille réduite" for m in reveils))
    moves = risk.rebalance(st, cfg)
    if moves:
        tg.send("⚖️ <b>Réallocation de la semaine</b>\n" + "\n".join(
            f"• {esc(m)} : {a:+.2f} $" for m, a in moves)
            + "\nLe capital fictif va vers les stratégies qui gagnent sur 30 jours.")

    total = risk.total_equity(st, prices)
    point = {"t": iso(), "total": round(total, 4),
             **{m: round(risk.market_equity(st, m, prices), 4) for m in state.MARKETS}}
    # repères de marché : « aurait-on fait mieux en gardant simplement du BTC ou du SOL ? »
    for sym in ("BTC", "SOL"):
        px_ = prices.get(f"crypto:{sym}")
        if px_:
            point[sym.lower()] = round(float(px_), 2)
    hist = st["equity_history"]
    if hist and (state.now_utc() - datetime.strptime(hist[-1]["t"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() < 14 * 60:
        hist[-1].update({k: v for k, v in point.items() if k != "t"})  # un point toutes les ~15 min (le bot passe toutes les 3 min)
    else:
        hist.append(point)
    pricelog.record(st, prices, time.time() * 1000)   # la courbe de chaque position ouverte
    st["last_prices"] = prices
    regrets.save(reg)   # mémoire des regrets : tokens refusés et ce qu'ils sont devenus

    # Telegram
    tgbot.send_events(tg, broker.events)
    items, ready = report.readiness(st, cfg)
    if ready and not st.get("live_ready_notified"):
        st["live_ready_notified"] = True
        tg.send("✅ <b>Critères réunis pour envisager un petit test réel</b>\n" + "\n".join(f"• {esc(l)} ({esc(d)})" for l, _, d in items)
                + "\nLe bot ne passe JAMAIS en réel tout seul : c'est à toi de décider.")
    if st["paused"] and not was_paused:
        tg.send(f"⛔ <b>PAUSE TOTALE</b>\n{esc(st['pause_reason'])}\n"
                "Les positions restent protégées par leurs stops. /reprendre pour relancer.")
    for m in state.MARKETS:
        if enabled_before[m] and not st["markets"][m]["enabled"]:
            tg.send(f"🚫 <b>Stratégie {esc(m)} coupée</b>\n{esc(st['markets'][m]['disabled_reason'])}")
    now = now_utc()
    today = now.strftime("%Y-%m-%d")
    if now.hour >= cfg.get("telegram", {}).get("rapport_quotidien_heure_utc", 20) and st.get("last_daily_report") != today:
        st["last_daily_report"] = today
        title = "📊 Rapport de la semaine" if now.weekday() == 6 else "📊 Rapport du jour"
        tgbot.send_report(tg, st, cfg, prices, title)
    return st, prices, buys_allowed, block_reason


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", default="run", choices=["run", "resume", "reset", "test"])
    ap.add_argument("--burst", type=int, default=0,
                    help="secondes : après un passage complet, surveille les positions memecoins toutes les 10 s "
                         "(stops réactifs) et scanne de nouveaux tokens toutes les 60 s")
    args = ap.parse_args()
    cfg = load_config()
    st = state.load(cfg)
    st, prices, buys_allowed, reason = run_once(cfg, st, action=args.action)
    state.save(st)
    reg = regrets.load()
    if args.burst:
        import time
        t_end, last_scan = time.time() + args.burst, time.time()
        while time.time() + 8 < t_end:
            time.sleep(1)  # passages rapides à la chaîne (~toutes les 5 s avec l'écoute pump.fun)
            scan = time.time() - last_scan >= 60
            if scan:
                last_scan = time.time()
            st, prices, buys_allowed, reason = run_once(
                cfg, st, ctx_extra={"only": ["memecoins", "lancements"], "scan": scan, "reg": reg})
            state.save(st)
    write_outputs(st, cfg, prices, buys_allowed, reason)
    print(f"Total : {risk.total_equity(st, prices):.2f} $")


def write_outputs(st, cfg, prices, buys_allowed, reason):
    """README, courbe et tableau de bord iPhone."""
    md, svg = report.build(st, cfg, prices, buys_allowed, reason)
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(md)
    with open("equity.svg", "w", encoding="utf-8") as f:
        f.write(svg)
    from . import dashboard
    os.makedirs("docs", exist_ok=True)
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(dashboard.build(st, cfg, prices, buys_allowed, reason))


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    main()
