"""Backtest : rejoue les VRAIES règles du bot (mêmes fichiers de stratégie, même gestion du risque,
mêmes frais) sur l'historique, pour savoir si elles gagnent avant d'y croire.

  python -m bot.backtest            -> écrit backtest/RESULTATS.md

Cryptos : ~3 ans de bougies 1h Coinbase regroupées en 4h (les 200 premiers jours servent à
calculer les moyennes mobiles, le test porte sur le reste).
Actions/ETF : 5 ans de daily Yahoo (la première année sert au calcul du momentum 12 mois).
Memecoins : pas de backtest possible (aucun historique gratuit fiable des tokens morts).

Limites honnêtes :
  - le bot réel vérifie ses stops toutes les 15 min, le backtest toutes les 4 h (cryptos)
    ou une fois par jour (actions) : les sorties y sont un peu plus tardives ;
  - si tu remplaces les ETF par des actions individuelles, l'univers sera celui d'aujourd'hui
    (biais du survivant) -> résultats trop optimistes.
"""
import argparse
import bisect
import copy
import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import yaml

from . import charts, history, report, risk, state
from .broker import PaperBroker
from .strategies import actions, crypto
from .telegram import Telegram

NY = ZoneInfo("America/New_York")
H4, D1 = 14400, 86400


# ---------------- sources rejouées ----------------
class CryptoReplay:
    def __init__(self, cfg, h4, d1):
        self.pair_to_name = {v: k for k, v in cfg["crypto"]["paires"].items()}
        self.pair_to_name["XBTUSD"] = "BTC"
        self.h4, self.d1 = h4, d1
        self.h4_end = {n: [c["t"] + H4 for c in cs] for n, cs in h4.items()}
        self.d1_end = {n: [c["t"] + D1 for c in cs] for n, cs in d1.items()}
        self.now = 0

    def kraken_ohlc(self, pair, interval):
        name = self.pair_to_name.get(pair)
        series, ends = (self.d1, self.d1_end) if interval == 1440 else (self.h4, self.h4_end)
        if name not in series:
            raise state_error(f"pas d'historique pour {pair}")
        k = bisect.bisect_right(ends[name], self.now)
        closed = series[name][max(0, k - 720):k]
        if len(closed) < 2:
            raise state_error("pas assez de bougies")
        return closed, closed[-1]["c"]


class StockReplay:
    def __init__(self, daily):
        self.daily = daily
        self.dates = {s: [datetime.fromtimestamp(c["t"], NY).date() for c in cs] for s, cs in daily.items()}
        self.today = None

    def yahoo_daily(self, sym):
        if sym not in self.daily:
            raise state_error(f"pas d'historique pour {sym}")
        k = bisect.bisect_right(self.dates[sym], self.today)
        cs = self.daily[sym][max(0, k - 520):k]
        if not cs:
            raise state_error("vide")
        return cs, cs[-1]["c"]


def state_error(msg):
    from .http import SourceError
    return SourceError(msg)


# ---------------- moteur ----------------
def simulate(cfg, market, module, src, steps, set_time):
    cfg = copy.deepcopy(cfg)
    for m in state.MARKETS:
        if m != market:
            cfg[m]["actif"] = False
    st = state.new_state(cfg)
    broker = PaperBroker(st)
    prices = {}
    curve, pauses, last_month = [], 0, None
    for step in steps:
        set_time(step)
        month = state.now_utc().strftime("%Y-%m")
        if st["paused"] and month != last_month:  # on simule une relance manuelle le mois suivant
            st["paused"], st["pause_reason"] = False, ""
            st["month"] = {}
        last_month = month
        was_paused = st["paused"]
        buys_allowed, _ = risk.update_periods(st, cfg, prices)
        if st["paused"] and not was_paused:
            pauses += 1
        module.run({"st": st, "cfg": cfg, "broker": broker, "prices": prices, "src": src,
                    "buys_allowed": buys_allowed, "now_ny": state.now_utc().astimezone(NY)})
        curve.append((state.now_utc(), risk.market_equity(st, market, prices)))
    state.CLOCK = None
    return st, curve, pauses


def metrics(curve, start_capital):
    if len(curve) < 2:
        return None
    eqs = [e for _, e in curve]
    peak, mdd = eqs[0], 0.0
    for e in eqs:
        peak = max(peak, e)
        mdd = min(mdd, e / peak - 1)
    months = {}
    for t, e in curve:
        months[t.strftime("%Y-%m")] = e
    keys = sorted(months)
    monthly, prev = [], start_capital
    for k in keys:
        monthly.append((k, months[k] / prev - 1))
        prev = months[k]
    years = (curve[-1][0] - curve[0][0]).days / 365.25
    total = eqs[-1] / start_capital - 1
    half = len(curve) // 2
    first = curve[half][1] / start_capital - 1
    second = curve[-1][1] / curve[half][1] - 1
    return {
        "debut": curve[0][0].strftime("%Y-%m-%d"), "fin": curve[-1][0].strftime("%Y-%m-%d"),
        "total": total, "cagr": (1 + total) ** (1 / years) - 1 if years > 0 and total > -1 else 0,
        "mdd": mdd, "monthly": monthly,
        "mois_positifs": sum(1 for _, r in monthly if r > 1e-9) / len(monthly),
        "mois_neutres": sum(1 for _, r in monthly if abs(r) <= 1e-9),
        "pire_mois": min(r for _, r in monthly), "meilleur_mois": max(r for _, r in monthly),
        "moitie1": first, "moitie2": second,
    }


def buy_hold(candles, t0, t1):
    inside = [c for c in candles if t0 <= c["t"] <= t1]
    return inside[-1]["c"] / inside[0]["c"] - 1 if len(inside) > 1 else None


def pct(x):
    return "–" if x is None else f"{x * 100:+.1f} %"


def section(title, st, market, m, pauses, bench_label, bench, cfg):
    L = [f"## {title}\n"]
    if not m:
        L.append("_Pas assez de données pour ce marché._\n")
        return L
    s = report.stats([t for t in st["closed_trades"] if t["market"] == market])
    verdict = "✅ rentable sur la période" if m["total"] > 0 else "❌ perdante sur la période"
    if s and s["expectancy"] <= 0:
        verdict = "❌ espérance négative après frais"
    L.append(f"**Verdict : {verdict}**  ")
    L.append(f"Période testée : {m['debut']} → {m['fin']}\n")
    L.append("| Indicateur | Résultat |\n|---|---|")
    L.append(f"| Rendement total | **{pct(m['total'])}** |")
    L.append(f"| Rendement annuel moyen | {pct(m['cagr'])} |")
    L.append(f"| {bench_label} (acheter et garder) | {pct(bench)} |")
    L.append(f"| Pire baisse (drawdown max) | {pct(m['mdd'])} |")
    L.append(f"| **Mois en bénéfice** | **{m['mois_positifs'] * 100:.0f} %** des mois "
             f"({m['mois_neutres']} mois sans aucune position) |")
    L.append(f"| Meilleur / pire mois | {pct(m['meilleur_mois'])} / {pct(m['pire_mois'])} |")
    L.append(f"| 1re moitié / 2e moitié de la période | {pct(m['moitie1'])} / {pct(m['moitie2'])} |")
    L.append(f"| Pauses déclenchées (−{cfg['risque']['drawdown_mois_max_pct']} %/mois) | {pauses} |")
    if s:
        pf = "∞" if s["pf"] == float("inf") else f"{s['pf']:.2f}"
        L.append(f"| Trades | {s['n']} |")
        L.append(f"| Taux de réussite | {s['win_rate']:.0f} % |")
        L.append(f"| Gain moyen / perte moyenne | {s['avg_win']:+.2f} $ / {s['avg_loss']:+.2f} $ |")
        L.append(f"| Profit factor | {pf} |")
        L.append(f"| Espérance par trade (après frais) | {s['expectancy']:+.2f} $ |")
        L.append(f"| Frais payés | {s['fees']:.2f} $ |")
    L.append("\n<details><summary>Résultat mois par mois</summary>\n")
    L.append("| Mois | Résultat |\n|---|---|")
    for k, r in m["monthly"]:
        icon = "⚪" if abs(r) <= 1e-9 else ("🟢" if r > 0 else "🔴")
        L.append(f"| {k} | {icon} {pct(r)} |")
    L.append("\n</details>\n")
    return L


# ---------------- chargement + exécution (réutilisés par l'optimiseur) ----------------
def load_crypto(cfg, days=1095):
    h4, d1 = {}, {}
    for name in cfg["crypto"]["paires"]:
        try:
            hourly = history.coinbase_hourly(f"{name}-USD", days)
            h4[name] = history.aggregate(hourly, H4)
            d1[name] = history.aggregate(hourly, D1)
            print(f"crypto {name}: {len(h4[name])} bougies 4h")
        except Exception as e:  # noqa: BLE001
            print(f"crypto {name}: indisponible ({e})")
    return h4, d1


def crypto_window(h4, d1, start_frac=0.0, end_frac=1.0):
    """Pas de 4h de la période testée (après 205 jours de chauffe), découpable en fractions."""
    t_start = d1["BTC"][0]["t"] + 205 * D1
    t_end = max(cs[-1]["t"] + H4 for cs in h4.values())
    steps = list(range(t_start - t_start % H4, t_end + 1, H4))
    return steps[int(len(steps) * start_frac):int(len(steps) * end_frac)]


def run_crypto(cfg, h4, d1, steps):
    rep = CryptoReplay(cfg, h4, d1)

    def set_t(t):
        rep.now = t
        state.CLOCK = datetime.fromtimestamp(t, timezone.utc)
    return simulate(cfg, "crypto", crypto, rep, steps, set_t)


def load_stocks(cfg):
    c = cfg["actions"]
    daily = {}
    for sym in list(dict.fromkeys(list(c["univers"]) + [c.get("reference_cash", "SHY"), "SPY"])):
        try:
            daily[sym] = history.yahoo_history(sym, "5y")
        except Exception as e:  # noqa: BLE001
            print(f"action {sym}: indisponible ({e})")
    return daily


def stock_window(daily, start_frac=0.0, end_frac=1.0, ref="SPY"):
    ref = ref if ref in daily else next(iter(daily))
    dates = [datetime.fromtimestamp(c["t"], NY).date() for c in daily[ref]][265:]
    return dates[int(len(dates) * start_frac):int(len(dates) * end_frac)]


def run_stocks(cfg, daily, days):
    rep = StockReplay(daily)

    def set_d(d):
        rep.today = d
        state.CLOCK = datetime(d.year, d.month, d.day, 15, 0, tzinfo=NY).astimezone(timezone.utc)
    return simulate(cfg, "actions", actions, rep, days, set_d)


def bench_curve(candles, t0, t1):
    return [(datetime.fromtimestamp(c["t"], timezone.utc), c["c"]) for c in candles if t0 <= c["t"] <= t1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jours-crypto", type=int, default=1095)
    args = ap.parse_args()
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    out = ["# 🧪 Backtest — les règles du bot rejouées sur l'historique\n",
           f"_Généré le {state.iso()} (UTC). Mêmes stratégies, même gestion du risque, frais et slippage inclus._\n"]
    summary, tg_lines, pngs = {}, ["<b>🧪 Backtest terminé</b>", "<i>règles actuelles, frais inclus</i>", ""], {}
    os.makedirs("backtest", exist_ok=True)

    # ---- cryptos ----
    h4, d1 = load_crypto(cfg, args.jours_crypto)
    btc_d1 = d1.get("BTC", [])
    if h4 and btc_d1:
        steps = crypto_window(h4, d1)
        st, curve, pauses = run_crypto(cfg, h4, d1, steps)
        m = metrics(curve, st["markets"]["crypto"]["start_capital"])
        bench = buy_hold(btc_d1, steps[0], steps[-1])
        mode = {"tsmom": "momentum multi-horizon (TSMOM)"}.get(cfg["crypto"].get("mode"), "suivi de tendance 4h")
        out += section(f"₿ Cryptos — {mode}", st, "crypto", m, pauses, "Bitcoin", bench, cfg)
        if m:
            summary["crypto"] = {k: v for k, v in m.items() if k != "monthly"} | {"btc": bench}
            tg_lines.append(f"₿ <b>Cryptos</b> : {pct(m['total'])} (Bitcoin {pct(bench)}) · pire baisse "
                            f"{pct(m['mdd'])} · {m['mois_positifs'] * 100:.0f} % de mois positifs")
            pngs["crypto.png"] = charts.backtest_chart(
                {"Bot cryptos": (curve, charts.ORANGE),
                 "Bitcoin": (bench_curve(btc_d1, steps[0], steps[-1]), charts.MUTED)},
                "Backtest cryptos vs Bitcoin")
    else:
        out += ["## ₿ Cryptos\n", "_Historique indisponible._\n"]

    # ---- actions ----
    daily = load_stocks(cfg)
    if daily:
        days = stock_window(daily)
        st, curve, pauses = run_stocks(cfg, daily, days)
        m = metrics(curve, st["markets"]["actions"]["start_capital"])
        ref = "SPY" if "SPY" in daily else next(iter(daily))
        t0 = int(curve[0][0].timestamp()) - 86400 if curve else 0
        bench = buy_hold(daily[ref], t0, daily[ref][-1]["t"])
        out += section("📈 Actions/ETF — Dual Momentum mensuel", st, "actions", m, pauses, ref, bench, cfg)
        if m:
            summary["actions"] = {k: v for k, v in m.items() if k != "monthly"} | {"spy": bench}
            tg_lines.append(f"📈 <b>Actions/ETF</b> : {pct(m['total'])} ({ref} {pct(bench)}) · pire baisse "
                            f"{pct(m['mdd'])} · {m['mois_positifs'] * 100:.0f} % de mois positifs")
            pngs["actions.png"] = charts.backtest_chart(
                {"Bot actions/ETF": (curve, charts.BLUE),
                 ref: (bench_curve(daily[ref], t0, daily[ref][-1]["t"]), charts.MUTED)},
                f"Backtest Dual Momentum vs {ref}")
    else:
        out += ["## 📈 Actions\n", "_Historique indisponible._\n"]

    out += ["## 🐸 Memecoins\n",
            "_Pas de backtest possible : aucun historique gratuit des tokens morts (rugs). "
            "Leur performance se juge uniquement en réel fictif, sur le tableau de bord._\n",
            "---\n### Comment lire ces résultats",
            "- Une stratégie qui ne bat pas « acheter et garder » apporte surtout de la protection en cas de krach (pire baisse plus faible).",
            "- Si la 1re et la 2e moitié de la période donnent des résultats très différents, la stratégie est fragile.",
            "- Le passé ne garantit rien. Un backtest sert surtout à éliminer les règles qui perdent.\n"]
    for name in pngs:
        out.insert(2, f"![{name}]({name})\n")
    with open(os.path.join("backtest", "RESULTATS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    for name, png in pngs.items():
        with open(os.path.join("backtest", name), "wb") as f:
            f.write(png)
    try:
        with open(os.path.join("backtest", "optimisation.json"), encoding="utf-8") as f:
            opt = json.load(f)
    except (OSError, ValueError):
        opt = {}
    warn = []
    for mkt, label in (("crypto", "₿ Cryptos"), ("actions", "📈 Actions/ETF")):
        o = (opt.get("marches") or {}).get(mkt) or {}
        if o.get("applique") and o.get("validation_nouveau") is not None:
            warn.append(f"{label} : {o['validation_nouveau'] * 100:+.1f} % (anciens réglages "
                        f"{o['validation_ancien'] * 100:+.1f} %)")
    if warn:
        note = ("⚠️ Les réglages ont été optimisés sur les 60 % premiers de la période : les chiffres "
                "ci-dessus sont donc flatteurs. Le seul vrai test est la VALIDATION (40 % finaux, jamais vus) :")
        tg_lines += ["", f"<i>{note}</i>"] + warn
        out.insert(2, "> " + note + "  \n> " + "  \n> ".join(warn) + "\n")
    tg_lines += ["", "Détails : backtest/RESULTATS.md sur GitHub · /backtest pour revoir"]
    summary["telegram"] = "\n".join(tg_lines)
    summary["date"] = state.iso()
    with open(os.path.join("backtest", "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, default=str)
    print(summary["telegram"])
    if os.environ.get("BACKTEST_TELEGRAM", "1") == "1":
        tg = Telegram(cfg)
        if pngs:
            tg.album(list(pngs.values()), summary["telegram"])
        else:
            tg.send(summary["telegram"])


if __name__ == "__main__":
    main()
