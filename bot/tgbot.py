"""Contenu Telegram : alertes de trade avec graphique, rapports, bilans mensuels, commandes."""
import json
import os
from datetime import datetime, timezone

from . import charts, risk, sources
from .report import LABELS, stats
from .state import MARKETS, log, now_utc
from .telegram import COMMANDS, esc

ICON = {"crypto": "₿", "actions": "📈", "memecoins": "🐸", "or": "🥇", "lancements": "🚀"}
MAX_ALERTS = 10


def money(x):
    return f"{x:,.2f} $".replace(",", " ")


def pct(x):
    return f"{x:+.2f} %"


def _duration(opened):
    try:
        d = now_utc() - datetime.strptime(opened, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return "?"
    h = d.total_seconds() / 3600
    return f"{h * 60:.0f} min" if h < 1 else (f"{h:.1f} h" if h < 48 else f"{h / 24:.1f} jours")


# ---------------- alertes de trade ----------------
def event_text(ev):
    m = ev["market"]
    head = f"{ICON[m]} {esc(LABELS[m])}"
    if ev["kind"] == "ACHAT":
        stop_pct = (ev["stop"] / ev["price"] - 1) * 100 if ev["price"] else 0
        lines = [f"🟢 <b>ACHAT</b> · {head}", f"<b>{esc(ev['name'])}</b>", "",
                 f"Prix : <code>{ev['price']:.6g}</code>",
                 f"Montant : <b>{money(ev['value'])}</b>",
                 f"Stop : <code>{ev['stop']:.6g}</code> ({stop_pct:+.1f} %)", "",
                 f"<i>Pourquoi :</i> {esc(ev['reason'])}"]
    else:
        good = ev["pnl"] >= 0
        label = "VENTE PARTIELLE" if ev.get("partial") else "VENTE"
        lines = [f"{'✅' if good else '🔴'} <b>{label}</b> · {head}", f"<b>{esc(ev['name'])}</b>", "",
                 f"Entrée → sortie : <code>{ev['entry']:.6g}</code> → <code>{ev['price']:.6g}</code>",
                 f"Résultat : <b>{ev['pnl']:+.2f} $ ({ev['pnl_pct']:+.1f} %)</b>",
                 f"Durée : {_duration(ev.get('opened'))}", "",
                 f"<i>Pourquoi :</i> {esc(ev['reason'])}"]
    if ev.get("pair_url"):
        lines.append(f'<a href="{esc(ev["pair_url"])}">Voir le graphique sur DexScreener</a>')
    return "\n".join(lines)


def event_chart(ev):
    ch = ev.get("chart") or {}
    candles, tf = ch.get("candles"), ch.get("tf", "")
    if not candles and ch.get("pool"):
        try:
            candles, tf = sources.gecko_ohlcv(ch["pool"]), "bougies 15 min"
        except Exception as e:  # noqa: BLE001
            print(f"graphique memecoin indisponible : {e}")
    if not candles or len(candles) < 5:
        return None
    try:
        if ev["kind"] == "ACHAT":
            return charts.trade_chart("ACHAT", ev["name"], candles, entry=ev["price"], stop=ev["stop"],
                                      timeframe=tf)
        return charts.trade_chart("VENTE", ev["name"], candles, entry=ev["entry"], exit_price=ev["price"],
                                  timeframe=tf, pnl=ev["pnl"])
    except Exception as e:  # noqa: BLE001
        print(f"graphique impossible : {e}")
        return None


def send_events(tg, events):
    if not tg.enabled:
        return
    for ev in events[:MAX_ALERTS]:
        text, png = event_text(ev), event_chart(ev)
        if png:
            tg.photo(png, text)
        else:
            tg.send(text)
    if len(events) > MAX_ALERTS:
        tg.send(f"… et {len(events) - MAX_ALERTS} autres opérations (voir le tableau de bord GitHub).")


# ---------------- résumés ----------------
def status_line(st):
    if st["paused"]:
        return f"⛔ <b>PAUSE</b> : {esc(st['pause_reason'])} — /reprendre"
    if st.get("manual_pause"):
        return "⏸️ <b>Pause manuelle</b> : aucun nouvel achat — /reprendre"
    return "🟢 En marche (argent fictif)"


def summary_text(st, cfg, prices, title):
    total = risk.total_equity(st, prices)
    start = float(cfg["capital_depart"])
    m0 = st["month"].get("start_equity", start)
    d0 = st["day"].get("start_equity", start)
    today = now_utc().strftime("%Y-%m-%d")
    closed_today = [t for t in st["closed_trades"] if t["closed"].startswith(today)]
    lines = [f"<b>{title}</b>", status_line(st), "",
             f"💰 Capital : <b>{money(total)}</b>",
             f"📅 Aujourd'hui : <b>{pct((total / d0 - 1) * 100)}</b>",
             f"🗓️ Ce mois-ci : <b>{pct((total / m0 - 1) * 100)}</b> ({total - m0:+.2f} $)",
             f"🏁 Depuis le départ : {pct((total / start - 1) * 100)}", ""]
    for m in MARKETS:
        mk = st["markets"][m]
        eq = risk.market_equity(st, m, prices)
        state_ = "" if mk["enabled"] and cfg[m].get("actif", True) else " · 🚫 coupé"
        lines.append(f"{ICON[m]} {LABELS[m]} : {money(eq)} ({pct((eq / mk['start_capital'] - 1) * 100)}) "
                     f"· {len(mk['positions'])} pos.{state_}")
    if closed_today:
        pnl = sum(t["pnl"] for t in closed_today)
        wins = sum(1 for t in closed_today if t["pnl"] > 0)
        lines += ["", f"Trades fermés aujourd'hui : {len(closed_today)} ({wins} gagnants), {pnl:+.2f} $"]
    return "\n".join(lines)


def positions_text(st, cfg, prices):
    rows = []
    for m in MARKETS:
        for sym, p in st["markets"][m]["positions"].items():
            last = prices.get(f"{m}:{sym}", p.get("last_price", p["entry_price"]))
            pnl = last * p["qty"] - p["cost"]
            pnl_pct = pnl / p["cost"] * 100 if p["cost"] else 0
            rows.append(f"{ICON[m]} <b>{esc(p.get('name', sym))}</b> : {pnl:+.2f} $ ({pnl_pct:+.1f} %)\n"
                        f"    entrée <code>{p['entry_price']:.6g}</code> · actuel <code>{last:.6g}</code> · "
                        f"stop <code>{p['stop']:.6g}</code> · depuis {_duration(p['opened'])}")
    if not rows:
        return "<b>📂 Positions ouvertes</b>\nAucune. Le bot attend que tous les critères soient réunis."
    return "<b>📂 Positions ouvertes</b>\n" + "\n".join(rows)


def stats_text(st):
    lines = ["<b>📈 Statistiques (frais inclus)</b>"]
    for m in list(MARKETS) + ["total"]:
        trades = st["closed_trades"] if m == "total" else [t for t in st["closed_trades"] if t["market"] == m]
        s = stats(trades)
        label = "Total" if m == "total" else f"{ICON[m]} {LABELS[m]}"
        if not s:
            lines.append(f"{label} : pas encore de trade")
            continue
        pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
        lines.append(f"{label} : {s['n']} trades · {s['win_rate']:.0f} % gagnants · PF {pf} · "
                     f"{s['expectancy']:+.2f} $/trade · total {s['pnl']:+.2f} $")
    from .strategies.memecoins import shadow_stats
    groups, _ = shadow_stats(st)
    if groups:
        lines += ["", "<b>🐸 Filtres memecoins (prix 24 h après la décision)</b>"]
        for g in groups:
            lines.append(f"{esc(g['decision'])} : {g['n']} tokens · médiane {g['mediane'] * 100:+.0f} % · "
                         f"{g['effondres'] * 100:.0f} % effondrés")
    return "\n".join(lines)


def monthly_returns(st):
    out = [(h["mois"], h["rendement"]) for h in st.get("month_history", [])]
    m = st["month"]
    if m.get("month") and st["equity_history"]:
        out.append((m["month"], st["equity_history"][-1]["total"] / m["start_equity"] - 1))
    return out


def send_report(tg, st, cfg, prices, title="📊 Rapport du jour"):
    if not tg.enabled:
        return
    start = float(cfg["capital_depart"])
    pngs = [charts.equity_chart(st["equity_history"], start, title="Capital (30 jours)", days=30),
            charts.monthly_bars(monthly_returns(st))]
    tg.album(pngs, summary_text(st, cfg, prices, title))
    tg.send(positions_text(st, cfg, prices) + "\n\n" + stats_text(st))


def send_month_review(tg, st, cfg, month, ret, start_eq, end_eq):
    if not tg.enabled:
        return
    trades = [t for t in st["closed_trades"] if t["closed"].startswith(month)]
    s = stats(trades)
    verdict = "✅ Mois en BÉNÉFICE" if ret > 0 else "🔴 Mois en perte"
    lines = [f"<b>🗓️ Bilan du mois {month}</b>", f"<b>{verdict}</b>", "",
             f"Résultat : <b>{pct(ret * 100)}</b> ({end_eq - start_eq:+.2f} $)",
             f"Capital : {money(start_eq)} → <b>{money(end_eq)}</b>"]
    if s:
        lines.append(f"Trades : {s['n']} · {s['win_rate']:.0f} % gagnants · frais {s['fees']:.2f} $")
        best = max(trades, key=lambda t: t["pnl"])
        worst = min(trades, key=lambda t: t["pnl"])
        lines.append(f"Meilleur : {esc(_tname(best))} {best['pnl']:+.2f} $ · Pire : {esc(_tname(worst))} {worst['pnl']:+.2f} $")
    for m in MARKETS:
        mt = [t for t in trades if t["market"] == m]
        if mt:
            lines.append(f"{ICON[m]} {LABELS[m]} : {len(mt)} trades, {sum(t['pnl'] for t in mt):+.2f} $")
    tg.photo(charts.monthly_bars(monthly_returns(st), "Historique mensuel"), "\n".join(lines))


def _tname(t):
    return t["reason_in"].split(" :")[0] if t["market"] in ("memecoins", "lancements") else t["symbol"]


def send_backtest(tg):
    try:
        with open(os.path.join("backtest", "summary.json"), encoding="utf-8") as f:
            summary = json.load(f)
    except (OSError, ValueError):
        tg.send("Pas encore de backtest disponible.")
        return
    caption = summary.get("telegram", "Backtest")
    pngs = []
    for name in ("crypto.png", "actions.png"):
        path = os.path.join("backtest", name)
        if os.path.exists(path):
            with open(path, "rb") as f:
                pngs.append(f.read())
    if pngs:
        tg.album(pngs, caption)
    else:
        tg.send(caption)


# ---------------- commandes ----------------
def help_text():
    lines = ["<b>🤖 MemeBot Pro — commandes</b>"]
    lines += [f"/{c} — {esc(d)}" for c, d in COMMANDS]
    lines += ["", "<i>Le bot lit tes commandes à chaque passage (environ toutes les 15 min) : "
              "la réponse peut prendre quelques minutes.</i>"]
    return "\n".join(lines)


def handle_commands(tg, st, cfg, prices):
    """Lit les commandes reçues depuis le dernier passage. Seul ton chat est autorisé."""
    if not tg.enabled:
        return
    if not st.get("tg_commands_set"):
        if tg.set_commands():
            st["tg_commands_set"] = True
    for u in tg.updates(st.get("tg_offset", 0)):
        st["tg_offset"] = u["update_id"] + 1
        msg = u.get("message") or {}
        if str((msg.get("chat") or {}).get("id")) != tg.chat:
            continue  # quelqu'un d'autre : ignoré
        text = (msg.get("text") or "").strip()
        if not text.startswith("/"):
            continue
        cmd = text.split()[0][1:].split("@")[0].lower()
        log(st, f"Commande Telegram reçue : /{cmd}")
        if cmd in ("statut", "status"):
            tg.send(summary_text(st, cfg, prices, "📊 Statut"))
        elif cmd == "positions":
            tg.send(positions_text(st, cfg, prices))
        elif cmd in ("graph", "graphique"):
            tg.photo(charts.equity_chart(st["equity_history"], float(cfg["capital_depart"])),
                     summary_text(st, cfg, prices, "📈 Capital"))
        elif cmd == "rapport":
            send_report(tg, st, cfg, prices, "📊 Rapport à la demande")
        elif cmd == "backtest":
            send_backtest(tg)
        elif cmd == "pause":
            st["manual_pause"] = True
            tg.send("⏸️ <b>Pause activée.</b> Plus aucun nouvel achat. Les positions ouvertes restent "
                    "protégées par leurs stops. /reprendre pour relancer.")
        elif cmd == "reprendre":
            st["manual_pause"] = False
            if st["paused"]:  # pause pour drawdown : le mois repart du capital actuel
                st["paused"], st["pause_reason"] = False, ""
                st["month"], st["day"] = {}, {}
            tg.send("▶️ <b>Bot relancé.</b> Les achats reprennent dès que les critères sont réunis.")
        else:
            tg.send(help_text())
