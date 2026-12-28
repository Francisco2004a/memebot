"""Application web pour téléphone (docs/index.html) : onglets Accueil / Bots / Activité / Compte.

Une seule page HTML autonome, installable sur l'écran d'accueil de l'iPhone. Toutes les données
affichées viennent de l'état réel du bot (portefeuille fictif) : rien n'est inventé.
"""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from html import escape as e
from urllib.parse import quote

from . import funnel, risk
from .report import LABELS, readiness, stats
from .state import MARKETS, iso, now_utc

COLORS = {"crypto": "#f59e0b", "actions": "#38bdf8", "memecoins": "#a78bfa", "or": "#facc15", "lancements": "#fb7185"}
RANGES = [("1H", 3600), ("4H", 4 * 3600), ("1J", 86400), ("1S", 7 * 86400), ("TOUT", None)]


def _ts(t):
    return datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def pct(x):
    return f"{x:+.2f} %"


def cls(x):
    return "pos" if x > 0 else "neg" if x < 0 else ""


def avatar(name):
    n = str(name).replace("$", "").strip() or "?"
    hue = sum(map(ord, n)) * 47 % 360
    return f'<span class="av" style="background:hsl({hue} 60% 38%)">{e(n[:2].upper())}</span>'


def markers(st):
    """Événements du graphique : achats (bleu), ventes gagnantes (vert), stops (rouge)."""
    out = []
    for m in MARKETS:
        for sym, p in st["markets"][m]["positions"].items():
            out.append((_ts(p["opened"]), "buy", str(p.get("name", sym))))
    for t in st["closed_trades"][-60:]:
        name = t["reason_in"].split(" :")[0] if t["market"] in ("memecoins", "lancements") else t["symbol"]
        out.append((_ts(t["closed"]), "win" if t["pnl"] > 0 else "loss", f"{name} {t['pnl']:+.2f}$"))
    return out


def chart(history, evs, seconds, w=640, h=230):
    pts = [(_ts(p["t"]), p["total"]) for p in history]
    if seconds and pts:
        pts = [p for p in pts if p[0] >= pts[-1][0] - seconds] or pts[-2:]
    if len(pts) < 2:
        return f'<svg viewBox="0 0 {w} {h}" width="100%"><text x="14" y="{h // 2}" fill="#9ca3af" font-size="13">Courbe disponible après quelques passages du bot</text></svg>'
    t0, t1 = pts[0][0], pts[-1][0]
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    span = (hi - lo) or 1
    pad = 16

    def X(t):
        return pad + (t - t0) / ((t1 - t0) or 1) * (w - 2 * pad)

    def Y(v):
        return h - pad - (v - lo) / span * (h - 2 * pad - 14)
    line = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in pts)
    up = pts[-1][1] >= pts[0][1]
    col = "#22c55e" if up else "#ef4444"
    area = f"{X(t0):.1f},{h - pad} {line} {X(t1):.1f},{h - pad}"
    dots = ""
    palette = {"buy": "#3b82f6", "win": "#22c55e", "loss": "#ef4444"}
    for t, kind, label in evs:
        if t0 <= t <= t1:
            nearest = min(pts, key=lambda p: abs(p[0] - t))
            dots += f'<circle cx="{X(t):.1f}" cy="{Y(nearest[1]):.1f}" r="4.5" fill="{palette[kind]}" stroke="#0b1020" stroke-width="1.5"/>'
    lx, ly = X(t1), Y(pts[-1][1])
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" role="img"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{col}" stop-opacity=".35"/><stop offset="1" stop-color="{col}" stop-opacity="0"/></linearGradient></defs>'
            f'<polygon points="{area}" fill="url(#g)"/><polyline fill="none" stroke="{col}" stroke-width="2.5" points="{line}"/>{dots}'
            f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="6" fill="{col}"><animate attributeName="r" values="5;8;5" dur="2s" repeatCount="indefinite"/></circle>'
            f'<text x="{pad}" y="12" fill="#6b7280" font-size="11">{hi:.2f} $</text><text x="{pad}" y="{h - 3}" fill="#6b7280" font-size="11">{lo:.2f} $</text></svg>')


def gauge(roi):
    """Jauge circulaire du ROI (échelle 1× → 50×, logarithmique)."""
    import math
    frac = max(0.0, min(1.0, math.log(max(roi, 1e-6)) / math.log(50))) if roi >= 1 else 0.0
    col = "#22d3ee" if roi >= 1 else "#fb7185"
    r, c = 52, 2 * math.pi * 52
    return (f'<svg viewBox="0 0 130 130" width="104" height="104"><circle cx="65" cy="65" r="{r}" fill="none" stroke="#3b1456" stroke-width="10"/>'
            f'<circle cx="65" cy="65" r="{r}" fill="none" stroke="{col}" stroke-width="10" stroke-linecap="round" '
            f'stroke-dasharray="{c * frac:.1f} {c:.1f}" transform="rotate(-90 65 65)" style="filter:drop-shadow(0 0 6px {col})"/>'
            f'<text x="65" y="66" text-anchor="middle" fill="#fff" font-size="23" font-weight="800">{roi:.2f}×</text>'
            f'<text x="65" y="84" text-anchor="middle" fill="#c084fc" font-size="10" letter-spacing="2">ROI</text></svg>')


CHECKS = ["liquidité ≥ min", "âge 1–72 h", "volume en accélération", "flux acheteur > vendeur",
          "pas de pump > +60 % / 1 h", "RugCheck : mint/freeze/holders OK", "LP verrouillée", "test Jupiter anti-arnaque"]


def terminal(st, cfg):
    """Panneau « moteur de copie » : portefeuilles suivis, fiche du dernier token, journal des agents."""
    f = funnel.snapshot(st)
    feedl = st.get("funnel_feed") or []
    nw = len([1 for v in (st.get("wallets") or {}).values() if v["wins"] >= cfg["memecoins"].get("copie", {}).get("victoires_min", 2)])
    held = list(st["markets"]["memecoins"]["positions"].items())
    sym, pos = held[-1] if held else (None, None)
    if pos:
        name = str(pos.get("name", sym))
        copy_n = ""
        m = re.search(r"COPIE (\d+) smart", pos.get("reason", ""))
        if m:
            copy_n = f'<div class="ir"><span>smart wallets</span><b>{m.group(1)}</b></div>'
        intel = (f'<div class="it">{avatar(name)}<b style="font-size:17px">{e(name)}</b></div>'
                 f'<div class="ig"><div class="ir"><span>entrée</span><b>{pos["entry_price"]:.4g}</b></div>'
                 f'<div class="ir"><span>liquidité</span><b>{pos.get("entry_liquidity", 0) / 1000:.0f}k$</b></div>'
                 f'<div class="ir"><span>taille</span><b>{pos["cost"]:.2f} $</b></div>{copy_n}</div>'
                 + "".join(f'<div class="ck">✓ {c}</div>' for c in CHECKS))
        target = name
    else:
        last_scan = next((x["text"] for x in reversed(feedl) if x["agent"] == "scout"), "en attente de cibles")
        intel = (f'<div class="muted" style="font-size:12px">Aucune position memecoin ouverte.</div>'
                 f'<div class="ck" style="color:#c084fc">⌕ {e(last_scan)}</div>'
                 + "".join(f'<div class="ck" style="opacity:.55">○ {c}</div>' for c in CHECKS))
        target = "SCAN"
    tags = {"scout": "SCOUT", "analyst": "ANALYST", "sniper": "SNIPER", "guard": "GUARD"}
    lines = "".join(f'<div class="ln"><span class="muted">{x["t"][11:16]}</span><b class="tg-{x["agent"]}">{tags.get(x["agent"], x["agent"].upper())}</b>'
                    f'<span>{e(x["text"])}</span></div>' for x in reversed(feedl[-7:])) or '<div class="muted ln">en attente du premier signal…</div>'
    return (f'<div class="term"><div class="th"><i style="background:#ff5f56"></i><i style="background:#ffbd2e"></i><i style="background:#27c93f"></i>'
            f'<span>memebot@solana: ~/copy-engine</span><b class="livep">● LIVE</b></div>'
            f'<div class="tb"><div class="tgt"><div class="muted" style="font-size:10px;letter-spacing:2px">TARGET · {nw} WALLETS</div>'
            f'<div class="radar"><span>{e(str(target)[:6])}</span></div><div class="muted" style="font-size:10px">{f["scout"]} tokens scannés</div></div>'
            f'<div class="intel"><div class="muted" style="font-size:10px;letter-spacing:2px">INTEL</div>{intel}</div></div>'
            f'<div class="logs">{lines}</div></div>')


def fx_events(st):
    """Derniers achats / ventes, pour les animations de la page (vrais trades uniquement)."""
    def nm(market, symbol, reason, name=None):
        if name:
            return name
        if market in ("memecoins", "lancements") and reason:
            return reason.split(" :")[0]
        return symbol
    evs, seen = [], set()
    for m in MARKETS:
        for sym, p in st["markets"][m]["positions"].items():
            seen.add((m, sym, p["opened"]))
            evs.append({"ts": _ts(p["opened"]), "k": "buy", "n": nm(m, sym, p.get("reason"), p.get("name")),
                        "m": LABELS.get(m, m), "v": round(p["cost"], 2)})
    for t in st["closed_trades"][-40:]:
        key = (t["market"], t["symbol"], t["opened"])
        name = nm(t["market"], t["symbol"], t.get("reason_in"))
        if key not in seen:
            seen.add(key)
            evs.append({"ts": _ts(t["opened"]), "k": "buy", "n": name, "m": LABELS.get(t["market"], t["market"]),
                        "v": round(t["cost"], 2)})
        evs.append({"ts": _ts(t["closed"]), "k": "win" if t["pnl"] > 0 else "loss", "n": name,
                    "m": LABELS.get(t["market"], t["market"]), "v": round(t["pnl"], 2),
                    "r": t.get("reason_out", "")[:60]})
    evs.sort(key=lambda x: x["ts"])
    return json.dumps(evs[-20:], ensure_ascii=False).replace("</", "<\\/")


def presque(reg, cfg, n=6):
    """Les tokens qu'il a failli acheter : recalés sur un seul critère, et de peu."""
    c = cfg.get("memecoins") or {}
    bornes = {"liquidité": ("liq", c.get("liquidite_min_usd"), ">"),
              "âge": ("age_h", c.get("age_max_heures"), "<"),
              "accélération volume": ("accel", c.get("acceleration_volume_min"), ">"),
              "achats/ventes": ("ratio", c.get("ratio_achats_ventes_min"), ">"),
              "hausse 1h": ("ch1", c.get("hausse_h1_max_pct"), "<")}
    out = []
    for x in list(reg.get("pending", {}).values())[-700:]:
        b = bornes.get(x.get("f"))
        if not b or not b[1]:
            continue
        v = (x.get("met") or {}).get(b[0])
        if v is None:
            continue
        ecart = (1 - v / b[1]) * 100 if b[2] == ">" else (v / b[1] - 1) * 100
        if 0 < ecart <= 35:
            out.append((ecart, x, b[0], v, b[1]))
    out.sort(key=lambda t: t[0])
    if not out:
        return ""
    unites = {"liq": lambda v: f"{v / 1000:.0f} k$", "age_h": lambda v: f"{v:.0f} h",
              "accel": lambda v: f"{v:.2f}×", "ratio": lambda v: f"{v:.2f}", "ch1": lambda v: f"{v:+.0f} %"}
    rows = ""
    for ecart, x, cle, v, seuil in out[:n]:
        f = unites.get(cle, str)
        rows += (f'<div class="ex"><span class="chip c-test">−{ecart:.0f} %</span><div>'
                 f'<b>{e(str(x.get("n", "?")))}</b> <span class="muted">{e(x.get("f", ""))}</span>'
                 f'<div class="muted" style="font-size:11.5px">{f(v)} au lieu de {f(seuil)} demandé</div></div></div>')
    return (f'<h2>Il a failli acheter <span class="muted">{len(out)} tokens</span></h2><div class="box">{rows}'
            f'<p class="muted" style="font-size:11px;margin:8px 0 0">Recalés sur un seul critère, et de peu. '
            f'La mémoire des regrets dira dans 24 h si le bot a eu raison de les laisser passer.</p></div>')


def benchmark(st, jours=30):
    """La courbe du bot contre « j'achète du BTC et je ne touche plus à rien »."""
    h = [p for p in st.get("equity_history", []) if p.get("btc")][-400:]
    if len(h) < 6:
        return ""
    e0, b0 = h[0]["total"], h[0]["btc"]
    bot = [(p["total"] / e0 - 1) * 100 for p in h]
    btc = [(p["btc"] / b0 - 1) * 100 for p in h]
    lo, hi = min(bot + btc), max(bot + btc)
    span = (hi - lo) or 1
    W, H, P = 300.0, 92.0, 8.0

    def pts(serie):
        return " ".join(f"{P + i / (len(serie) - 1) * (W - 2 * P):.1f},"
                        f"{P + (hi - v) / span * (H - 2 * P):.1f}" for i, v in enumerate(serie))
    zero = P + (hi - 0) / span * (H - 2 * P) if lo <= 0 <= hi else None
    ligne0 = (f'<line x1="{P}" x2="{W - P}" y1="{zero:.1f}" y2="{zero:.1f}" stroke="rgb(var(--off))" '
              f'stroke-width="1" stroke-dasharray="2 4" opacity=".6"/>') if zero is not None else ""
    d_bot, d_btc = bot[-1], btc[-1]
    verdict = ("Le bot fait mieux que de garder du bitcoin." if d_bot > d_btc
               else "Garder du bitcoin aurait mieux marché sur cette période.")
    return (f'<h2>Le bot contre le bitcoin</h2><div class="box">'
            f'<svg viewBox="0 0 {W:.0f} {H:.0f}" style="width:100%;height:92px">{ligne0}'
            f'<polyline points="{pts(btc)}" fill="none" stroke="rgb(var(--off))" stroke-width="1.4"/>'
            f'<polyline points="{pts(bot)}" fill="none" stroke="rgb(var({"--up" if d_bot >= 0 else "--dn"}))" '
            f'stroke-width="2"/></svg>'
            f'<div class="lgd"><span><i style="background:rgb(var({"--up" if d_bot >= 0 else "--dn"}))"></i>'
            f'bot {d_bot:+.1f} %</span><span><i style="background:rgb(var(--off))"></i>bitcoin {d_btc:+.1f} %</span></div>'
            f'<p class="muted" style="font-size:11px;margin:8px 0 0">{verdict} Mesuré depuis le premier point '
            f'enregistré, pas depuis le départ du bot.</p></div>')


def repartition_r(trades, cfg):
    """Histogramme des résultats en R (le gain rapporté au risque pris)."""
    seaux = [("≤ −2 R", -99, -2), ("−2 à −1", -2, -1), ("−1 à 0", -1, 0),
             ("0 à +1", 0, 1), ("+1 à +2", 1, 2), ("+2 à +3", 2, 3), ("> +3 R", 3, 99)]
    vals = []
    for t in trades:
        sp = (cfg.get(t.get("market")) or {}).get("stop_pct")
        if sp:
            vals.append((t.get("pnl_pct") or 0) / sp)
    if len(vals) < 5:
        return ""
    cnt = [sum(1 for v in vals if lo <= v < hi) for _, lo, hi in seaux]
    mx = max(cnt) or 1
    moy = sum(vals) / len(vals)
    barres = "".join(
        f'<div class="hb"><u>{lab}</u><div class="hbar"><i style="width:{n / mx * 100:.0f}%;'
        f'background:rgb(var({"--up" if lo >= 0 else "--dn"}))"></i></div><b>{n}</b></div>'
        for (lab, lo, _), n in zip(seaux, cnt))
    return (f'<h2>Gains et pertes en R <span class="muted">{len(vals)} trades</span></h2><div class="box">{barres}'
            f'<p class="muted" style="font-size:11px;margin:8px 0 0">1 R = ce que le bot risquait sur le trade. '
            f'Moyenne : <b class="{cls(moy)}">{moy:+.2f} R</b> par trade.</p></div>')


def par_raison(trades, n=8):
    """Ce qui rapporte et ce qui coûte, par raison de sortie."""
    g = {}
    for t in trades:
        k = re.sub(r"\s*[:(].*", "", str(t.get("reason_out") or "?"))
        k = re.sub(r"\s*(à|de)?\s*[+-]?[\d.,]+\s*%.*$", "", k).strip()[:28] or "?"
        d = g.setdefault(k, {"n": 0, "pnl": 0.0, "win": 0})
        d["n"] += 1
        d["pnl"] += t.get("pnl") or 0
        d["win"] += 1 if (t.get("pnl") or 0) > 0 else 0
    rows = sorted(g.items(), key=lambda kv: -abs(kv[1]["pnl"]))[:n]
    if not rows:
        return ""
    mx = max(abs(d["pnl"]) for _, d in rows) or 1
    out = "".join(
        f'<div class="hb"><u>{e(k)}</u><div class="hbar"><i style="width:{abs(d["pnl"]) / mx * 100:.0f}%;'
        f'background:rgb(var({"--up" if d["pnl"] >= 0 else "--dn"}))"></i></div>'
        f'<b class="{cls(d["pnl"])}">{d["pnl"]:+.1f} $</b></div>'
        f'<div class="muted" style="font-size:10.5px;margin:-4px 0 6px">{d["n"]} trades · '
        f'{d["win"] / d["n"] * 100:.0f} % gagnants</div>' for k, d in rows)
    return f'<h2>Pourquoi il sort</h2><div class="box">{out}</div>'


def par_heure(trades):
    """À quelles heures le bot gagne — et à quelles heures il ferait mieux de dormir."""
    h = [[0, 0.0] for _ in range(24)]
    for t in trades:
        try:
            k = int(str(t.get("opened"))[11:13])
        except (ValueError, TypeError):
            continue
        h[k][0] += 1
        h[k][1] += t.get("pnl") or 0
    if sum(x[0] for x in h) < 10:
        return ""
    mx = max(abs(x[1]) for x in h) or 1
    cols = "".join(
        f'<div class="hcol" title="{k}h : {x[0]} trades, {x[1]:+.2f} $">'
        f'<i style="height:{abs(x[1]) / mx * 46 + 2:.0f}px;background:rgb(var({"--up" if x[1] >= 0 else "--dn"}));'
        f'align-self:{"flex-end" if x[1] >= 0 else "flex-start"}"></i></div>' for k, x in enumerate(h))
    return (f'<h2>Par heure d\'entrée <span class="muted">utc</span></h2><div class="box">'
            f'<div class="hours">{cols}</div><div class="hax"><span>0 h</span><span>6 h</span>'
            f'<span>12 h</span><span>18 h</span><span>23 h</span></div></div>')


def calendrier(trades, jours=35):
    """Un carré par jour, vert s'il a gagné, rouge s'il a perdu."""
    par_jour = {}
    for t in trades:
        d = str(t.get("closed") or "")[:10]
        if d:
            par_jour[d] = par_jour.get(d, 0.0) + (t.get("pnl") or 0)
    if len(par_jour) < 2:
        return ""
    fin = now_utc().date()
    suite = [(fin - timedelta(days=i)) for i in range(jours - 1, -1, -1)]
    mx = max(abs(v) for v in par_jour.values()) or 1
    cases = ""
    for d in suite:
        k = d.strftime("%Y-%m-%d")
        v = par_jour.get(k)
        if v is None:
            st_ = "background:rgba(var(--sf),.07)"
        else:
            op = 0.18 + min(1.0, abs(v) / mx) * 0.8
            st_ = f"background:rgba(var({'--up' if v >= 0 else '--dn'}),{op:.2f})"
        cases += f'<i style="{st_}" title="{k} : {("%+.2f $" % v) if v is not None else "aucun trade"}"></i>'
    tot = sum(par_jour.values())
    verts = sum(1 for v in par_jour.values() if v > 0)
    return (f'<h2>Jour par jour <span class="muted">{jours} derniers jours</span></h2><div class="box">'
            f'<div class="cal">{cases}</div><p class="muted" style="font-size:11px;margin:8px 0 0">'
            f'{verts} journées positives sur {len(par_jour)} · total <b class="{cls(tot)}">{tot:+.2f} $</b></p></div>')


def export_csv(trades):
    """Un lien qui télécharge tous les trades, sans serveur."""
    cols = ["closed", "market", "symbol", "entry", "exit", "qty", "cost", "pnl", "pnl_pct",
            "fees", "opened", "reason_in", "reason_out"]
    lignes = [";".join(cols)]
    for t in trades:
        vals = []
        for c in cols:
            v = t.get(c, "")
            if isinstance(v, (int, float)):
                v = f"{v:.10f}".rstrip("0").rstrip(".").replace(".", ",")   # Excel français
            vals.append('"' + str(v).replace('"', "'")[:120] + '"')
        lignes.append(";".join(vals))
    data = quote("\n".join(lignes))
    return (f'<a class="ext" download="memebot-trades.csv" href="data:text/csv;charset=utf-8,{data}">'
            f'télécharger les {len(trades)} trades (CSV) ↓</a>')


def _reg():
    try:
        from . import regrets
        return regrets.load()
    except Exception:  # noqa: BLE001
        return {}


def px(v):
    """Prix lisible, jamais en notation scientifique (les memecoins ont beaucoup de zéros)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    if v == 0:
        return "0"
    if abs(v) >= 1000:
        return f"{v:,.2f}".replace(",", " ")
    if abs(v) >= 1:
        return f"{v:.4g}"
    d = min(12, max(2, 4 - int(math.floor(math.log10(abs(v))))))
    return f"{v:.{d}f}".rstrip("0").rstrip(".")


def price_chart(hist, entry, stop=None, tp=None, h=78, idp=""):
    """Courbe d'une position : le prix, l'entrée en pointillés, le stop en rouge, l'objectif en vert."""
    pts = [(int(a), float(b)) for a, b in (hist or []) if b]
    if len(pts) < 2:
        return '<div class="muted" style="font-size:11px;padding:6px 0">Courbe en cours de constitution…</div>'
    W, H, PAD = 300.0, float(h), 6.0
    vals = [p[1] for p in pts] + [v for v in (entry, stop, tp) if v]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or (hi or 1) * 0.02
    lo, hi = lo - span * 0.08, hi + span * 0.08
    t0, t1 = pts[0][0], pts[-1][0]
    dt = (t1 - t0) or 1

    def X(t):
        return PAD + (t - t0) / dt * (W - 2 * PAD)

    def Y(v):
        return PAD + (hi - v) / (hi - lo) * (H - 2 * PAD)

    line = " ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in pts)
    up = pts[-1][1] >= (entry or pts[0][1])
    col = "--up" if up else "--dn"
    area = f"{PAD:.1f},{Y(entry or pts[0][1]):.1f} {line} {X(t1):.1f},{Y(entry or pts[0][1]):.1f}"
    rules, placed = "", []
    for v, c, dash, lab in ((entry, "--lbl", "3 3", "entrée"), (stop, "--dn", "2 4", "stop"),
                            (tp, "--up", "2 4", "objectif")):
        if v and lo < v < hi:
            y = Y(v)
            if any(abs(y - o) < 8 for o in placed):      # trop près d'une autre étiquette
                rules += (f'<line x1="{PAD}" x2="{W - PAD}" y1="{y:.1f}" y2="{y:.1f}" '
                          f'stroke="rgb(var({c}))" stroke-width="1" stroke-dasharray="{dash}" opacity=".7"/>')
                continue
            placed.append(y)
            rules += (f'<line x1="{PAD}" x2="{W - PAD}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" '
                      f'stroke="rgb(var({c}))" stroke-width="1" stroke-dasharray="{dash}" opacity=".75"/>'
                      f'<text x="{W - PAD - 1}" y="{Y(v) - 2.5:.1f}" text-anchor="end" font-size="7.5" '
                      f'fill="rgb(var({c}))" opacity=".9">{lab}</text>')
    gid = f"g{idp}"
    return (f'<svg viewBox="0 0 {W:.0f} {H:.0f}" class="pchart" preserveAspectRatio="none">'
            f'<defs><linearGradient id="{gid}" x1="0" x2="0" y1="0" y2="1">'
            f'<stop offset="0" stop-color="rgb(var({col}))" stop-opacity=".30"/>'
            f'<stop offset="1" stop-color="rgb(var({col}))" stop-opacity="0"/></linearGradient></defs>'
            f'<polygon points="{area}" fill="url(#{gid})"/>{rules}'
            f'<polyline points="{line}" fill="none" stroke="rgb(var({col}))" stroke-width="1.6" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{X(t1):.1f}" cy="{Y(pts[-1][1]):.1f}" r="2.6" fill="rgb(var({col}))"/></svg>')


def reveil_dans(quand):
    """« réveil dans 3 h 20 » à partir d'une date ISO future."""
    try:
        s = (datetime.strptime(str(quand)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc) - now_utc()).total_seconds()
    except (ValueError, TypeError):
        return "en sommeil"
    if s <= 0:
        return "réveil imminent"
    return f"réveil dans {s / 3600:.0f} h" if s >= 3600 else f"réveil dans {s / 60:.0f} min"


def duree(depuis):
    """« il y a 2 h 13 » à partir d'une date ISO."""
    try:
        s = (now_utc() - datetime.strptime(str(depuis)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)).total_seconds()
    except (ValueError, TypeError):
        return ""
    if s < 3600:
        return f"{s / 60:.0f} min"
    if s < 86400:
        return f"{s // 3600:.0f} h {(s % 3600) // 60:02.0f}"
    return f"{s // 86400:.0f} j"


def lien_token(market, sym):
    if market in ("memecoins", "lancements") and len(str(sym)) > 20:
        return f'<a class="ext" href="https://dexscreener.com/solana/{e(str(sym))}" target="_blank" rel="noopener">graphique complet ↗</a>'
    if market == "actions":
        return f'<a class="ext" href="https://finance.yahoo.com/quote/{e(str(sym))}" target="_blank" rel="noopener">cours ↗</a>'
    return ""


def positions_cards(st, cfg, prices):
    """Chaque position ouverte avec sa courbe en direct."""
    out, n = "", 0
    for m in MARKETS:
        c = cfg.get(m) or {}
        for sym, p in st["markets"][m]["positions"].items():
            n += 1
            last_p = prices.get(f"{m}:{sym}", p.get("last_price", p["entry_price"]))
            entry = p["entry_price"]
            pnl = last_p * p["qty"] - p["cost"]
            pc = (last_p / entry - 1) * 100 if entry else 0
            tp = entry * (1 + c["tp_partiel_pct"] / 100) if c.get("tp_partiel_pct") and not p.get("tp_done") else None
            stop = p.get("stop")
            vers_stop = (last_p / stop - 1) * 100 if stop else None
            out += (f'<div class="pcard"><div class="ph">{avatar(p.get("name", sym))}'
                    f'<div style="flex:1;min-width:0"><b>{e(str(p.get("name", sym)))}</b>'
                    f'<div class="muted" style="font-size:11px">{LABELS[m]} · depuis {duree(p.get("opened"))}'
                    f'{" · moitié vendue" if p.get("tp_done") else ""}</div></div>'
                    f'<div style="text-align:right"><b class="{cls(pnl)}">{pnl:+.2f} $</b>'
                    f'<div class="{cls(pc)}" style="font-size:11px">{pc:+.1f} %</div></div></div>'
                    f'{price_chart(p.get("hist"), entry, stop, tp, idp=f"{m}{n}")}'
                    f'<div class="pf"><span><u>entrée</u>{px(entry)}</span>'
                    f'<span><u>actuel</u>{px(last_p)}</span>'
                    + (f'<span><u>stop</u>{px(stop)} <i class="muted">({vers_stop:+.0f} %)</i></span>' if stop else "")
                    + (f'<span><u>plus haut</u>{px(p["highest"])}</span>' if p.get("highest") else "")
                    + f'{lien_token(m, sym)}</div></div>')
    if not out:
        return ('<p class="muted">Aucune position ouverte. Dès que le bot achète, sa courbe apparaît ici, '
                'avec le prix d\'entrée, le stop et l\'objectif.</p>')
    return out


def _rgb(h):
    """#rrggbb -> « r,g,b » pour les variables CSS."""
    h = str(h or "").strip().lstrip("#")
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        return ""
    return ",".join(str(int(h[i:i + 2], 16)) for i in (0, 2, 4))


def _cut(txt, n):
    txt = str(txt or "")
    return txt if len(txt) <= n else txt[:n].rsplit(" ", 1)[0] + "…"


def _short(s):
    s = str(s or "?")
    return s if len(s) <= 14 else s[:6] + "…" + s[-4:]


def status_bar():
    """Bandeau terminal : horloge, état des marchés, règle graduée."""
    return ('<div class="sb"><u>horloge</u><b id="clk">--:--:--</b> <u>utc</u>'
            '<u>or</u><b id="s-or">…</b><u>actions us</u><b id="s-us">…</b>'
            '<u>crypto</u><b class="o">24/7</b><u>memecoins</u><b class="o">24/7</b>'
            f'<u>passage</u><b id="maj">{iso()[11:16]}Z</b>'
            f'<b class="rfr" onclick="recharger()">↻ actualiser</b></div><div class="ruler"></div>')


def look_picker():
    """Sélecteur d'ambiance, comme sur les terminaux de trading."""
    looks = [("neon", "NEON"), ("obsidian", "OBSIDIAN"), ("paper", "PAPER"), ("cerveau", "CERVEAU")]
    opts = "".join(f'<option value="{k}">{v}</option>' for k, v in looks)
    return (f'<div class="look"><span>pour tes écrans · look</span>'
            f'<select id="look" onchange="setLook(this.value)">{opts}</select></div>')


def r_gauge(r, net):
    """Anneau du multiple de R, comme sur une fiche de trade pro."""
    if r is None:
        return '<div class="gauge" style="background:rgba(var(--off),.25)"><span><u>r</u>—</span></div>'
    frac = max(0.02, min(1.0, abs(r) / 3))
    col = "--up" if r >= 0 else "--dn"
    return (f'<div class="gauge" style="background:conic-gradient(rgb(var({col})) 0 {frac * 100:.0f}%,'
            f'rgba(var(--off),.22) {frac * 100:.0f}% 100%)">'
            f'<span style="color:rgb(var({col}))">{r:+.2f}<u>r sur 3</u></span></div>')


def specimens(st, cfg, n=6):
    """Les derniers trades, présentés comme des fiches d'analyse."""
    out = []
    for i, t in enumerate(reversed(st.get("closed_trades", [])[-n:])):
        m = t.get("market", "")
        stop_pct = (cfg.get(m) or {}).get("stop_pct")
        pct_ = t.get("pnl_pct") or 0
        r = round(pct_ / stop_pct, 2) if stop_pct else None
        dur = ""
        try:
            dur = f"{(_ts(t['closed']) - _ts(t['opened'])) / 60:.0f} min"
        except Exception:  # noqa: BLE001
            pass
        num = len(st.get("closed_trades", [])) - i
        side = "LONG"
        tick = re.match(r"\$[A-Za-z0-9_]{1,12}", t.get("reason_in") or "")
        titre = tick.group(0) if tick else _short(t.get("symbol", "?"))
        lignes = [("date", t.get("closed", "")[:10]), ("marché", LABELS.get(m, m)),
                  ("décidé par", "le bot, sans intervention"), ("pourquoi", _cut(t.get("reason_in", ""), 46)),
                  ("sens", f"{side} · {t.get('qty', 0):,.0f}".replace(",", " ")), ("entrée", f"{px(t.get('entry', 0))} $"),
                  ("sortie", f"{px(t.get('exit', 0))} $"), ("variation", f"{pct_:+.2f} %"),
                  ("frais", f"{t.get('fees', 0):.3f} $"), ("dans le trade", dur or "—")]
        grid = "".join(f"<u>{e(k)}</u><span>{e(str(v))}</span>" for k, v in lignes)
        net = t.get("pnl", 0)
        col = "--up" if net >= 0 else "--dn"
        out.append(f'<div class="spec"><div class="sh"><i>fiche {num:03d}</i>'
                   f'<b>{e(titre)}</b>'
                   f'<span style="color:rgb(var({col}))">{net:+.2f} $</span></div>'
                   + (price_chart(t.get("hist"), t.get("entry"), None, None, h=52, idp=f"s{num}")
                      if t.get("hist") else "")
                   + f'<div class="sgrid">{grid}</div>'
                   f'<div class="sfoot">{r_gauge(r, net)}'
                   f'<div class="swhy">{e(t.get("reason_out", ""))}'
                   f'<div style="color:rgb(var(--off));font-size:10px;margin-top:3px">'
                   f'{e(t.get("opened", "")[5:16].replace("T", " "))} → '
                   f'{e(t.get("closed", "")[5:16].replace("T", " "))} utc</div></div></div></div>')
    return "".join(out) or '<p class="muted">Aucun trade clôturé pour le moment.</p>'


def constellation(st):
    """Carte 3D de l'univers que le bot observe : chaque point est un token qu'il a jugé."""
    try:
        from . import regrets
        reg = regrets.load()
    except Exception:  # noqa: BLE001
        return ""
    src = (reg.get("replay") or [])[-350:] + list(reg.get("pending", {}).values())[-350:]
    rows = []
    for x in src:
        met = x.get("met") or {}
        try:
            rows.append((max(1.0, float(met.get("liq") or 1)), float(met.get("accel") or 0),
                         float(met.get("ch1") or 0),
                         2 if x.get("f") == "acheté" else (1 if (x.get("res") or 0) > 0 else 0)))
        except (TypeError, ValueError):
            continue
    pts = []
    if rows:
        # chaque mesure est transformée en rang (0 à 1) : le nuage reste lisible quelles que soient
        # les valeurs réelles. Rayon = liquidité, angles = accélération et variation 1 h.
        n = len(rows)
        ranks = []
        for k in range(3):
            order = sorted(range(n), key=lambda i: rows[i][k])
            r = [0.0] * n
            for pos, i in enumerate(order):
                r[i] = pos / max(1, n - 1)
            ranks.append(r)
        for i, (_, _, _, kind) in enumerate(rows):
            rad = 0.55 + 1.15 * ranks[0][i]
            theta = 6.28318 * ranks[1][i]
            phi = math.acos(2 * ranks[2][i] - 1)
            pts.append({"x": round(rad * math.sin(phi) * math.cos(theta), 3),
                        "y": round(rad * math.cos(phi), 3),
                        "z": round(rad * math.sin(phi) * math.sin(theta), 3), "k": kind})
    if len(pts) < 12:
        return ""
    achetes = sum(1 for p in pts if p["k"] == 2)
    return (f'<h2>Univers observé <span class="muted">{len(pts)} tokens</span></h2>'
            f'<canvas class="cnv" id="cnv"></canvas>'
            f'<div class="lgd"><span><i style="background:rgb(var(--b))"></i>acheté ({achetes})</span>'
            f'<span><i style="background:rgb(var(--up))"></i>refusé mais gagnant</span>'
            f'<span><i style="background:rgba(var(--sf),.55)"></i>refusé</span></div>'
            f'<script>var PTS={json.dumps(pts, separators=(",", ":"))};</script>')

STATIONS = [
    ("scout", "SCOUT", "repère les jetons", "🛰"),
    ("filter", "FILTRE", "élimine le bruit", "⚗"),
    ("analyst", "ANALYSTE", "vérifie le contrat", "🔬"),
    ("sniper", "SNIPER", "passe l'ordre", "⚡"),
    ("guard", "GARDE", "surveille la position", "🛡"),
    ("exit", "SORTIE", "encaisse ou coupe", "🚪"),
]


def usine(st):
    """Le tapis roulant : combien de jetons passent par chaque poste, et ce qu'il reste."""
    f = st.get("funnel", {}) or {}
    sorties = len(st.get("closed_trades", []))
    vals = {"scout": f.get("scout", 0), "filter": f.get("scout", 0) - f.get("filter", 0),
            "analyst": f.get("analyst", 0), "sniper": f.get("sniper", 0),
            "guard": f.get("guard", 0), "exit": sorties}
    dernier = (st.get("last_eval") or {}).get("memecoins_scan") or {}
    cartes = ""
    for i, (k, nom, quoi, emo) in enumerate(STATIONS):
        n = vals.get(k, 0)
        suiv = vals.get(STATIONS[i + 1][0], 0) if i + 1 < len(STATIONS) else 0
        taux = (suiv / n * 100) if n else 0
        actif = n > 0
        cartes += (f'<div class="stn{" on" if actif else ""}"><div class="sn">{emo} {nom}</div>'
                   f'<div class="sv">{_milliers(n)}</div>'
                   f'<div class="sq">{e(quoi)}</div>'
                   + (f'<div class="sr">{taux:.2f} % passent</div>' if i + 1 < len(STATIONS) and n else
                      '<div class="sr">&nbsp;</div>')
                   + '</div>')
        if i + 1 < len(STATIONS):
            cartes += '<div class="tapis"><i></i><i></i><i></i></div>'
    return (f'<h2>Le tapis roulant <span class="muted">{len(STATIONS)} postes</span></h2>'
            f'<div class="conv">{cartes}</div>'
            f'<p class="muted" style="font-size:11px;margin:6px 0 0">Dernier scan : '
            f'{dernier.get("scannés", 0)} jetons examinés, {dernier.get("filtrés", 0)} retenus '
            f'({e(str(dernier.get("t", ""))[11:16])} UTC). Fais glisser le tapis vers la gauche.</p>')


def _milliers(n):
    return f"{n / 1e6:.1f} M" if n >= 1e6 else (f"{n / 1000:.1f} k" if n >= 1000 else str(int(n)))


def screener(st):
    """Les meilleurs jetons du dernier scan, notés sur 100 comme sur un vrai terminal."""
    rows = st.get("screener") or []
    if not rows:
        return ""
    out = ""
    for r in rows:
        sc = int(r.get("score", 0))
        col = "--up" if r.get("verdict") == "ACHAT" else ("--wn" if sc >= 60 else "--dn")
        ch = r.get("ch1", 0)
        out += (f'<div class="scr"><div class="sc1"><b>{e(str(r.get("nom", "?")))}</b>'
                f'<span class="muted">{px(r.get("prix", 0))} $</span></div>'
                f'<div class="sc2"><div class="scb"><i style="width:{sc}%;background:rgb(var({col}))"></i></div></div>'
                f'<div class="sc3"><b style="color:rgb(var({col}))">{sc}</b>'
                f'<u>{e(str(r.get("verdict", "")))}</u></div>'
                f'<div class="sc4">liq {_milliers(r.get("liq", 0))}$ · vol ×{r.get("accel", 0)} · '
                f'a/v {r.get("ratio", 0)} · 1 h <span class="{cls(ch)}">{ch:+.0f} %</span> · '
                f'{r.get("age_h", 0):.1f} h</div></div>')
    return (f'<h2>Screener <span class="muted">dernier scan</span></h2><div class="box">{out}'
            f'<p class="muted" style="font-size:11px;margin:8px 0 0">Note sur 100 : à quel point le jeton '
            f'remplit <b>tous</b> les critères. Elle ne décide rien seule — l\'achat exige que chacun '
            f'soit vraiment franchi, d\'où le motif de refus à droite.</p></div>')


TAGS = (("🟢 ACHAT", "--up", "ACHAT"), ("🔴 VENTE", "--dn", "VENTE"), ("😴", "--wn", "SOMMEIL"),
        ("⏰", "--b", "RÉVEIL"), ("🚫", "--dn", "STOP"), ("✅", "--up", "OK"), ("⚖️", "--b", "ÉQUILIBRE"))


def terminal_log(st, n=40):
    """Le journal brut, comme une console qui défile."""
    lignes = ""
    for l in (st.get("log") or [])[-n:][::-1]:
        txt, tag, col = str(l), "SCAN", "--off"
        for marqueur, c, nom in TAGS:
            if marqueur in txt:
                tag, col = nom, c
                break
        heure = txt[11:19] if len(txt) > 19 else ""
        corps = txt[21:] if len(txt) > 21 else txt
        for marqueur, _, _ in TAGS:
            corps = corps.replace(marqueur, "").strip()
        lignes += (f'<div class="lg"><u>{e(heure)}</u>'
                   f'<b style="color:rgb(var({col}));border-color:rgba(var({col}),.5)">{tag}</b>'
                   f'<span>{e(corps[:150])}</span></div>')
    return (f'<h2>Journal en direct</h2><div class="term2">{lignes}</div>')


def labo_view(cfg):
    """Le laboratoire : ce qu'auraient donné d'autres réglages de sortie, sur les vrais trades."""
    try:
        from . import labo
        rap = labo.load()
    except Exception:  # noqa: BLE001
        return ""
    blocs = ""
    for m, g in (rap.get("marches") or {}).items():
        if not g.get("combinaisons"):
            blocs += (f'<div class="ex"><span class="chip c-test">{g.get("trades", 0)}</span><div>'
                      f'<b>{e(LABELS.get(m, m))}</b><div class="muted" style="font-size:11.5px">'
                      f'pas encore assez de trades avec courbe ({labo.MIN_TRADES} minimum)</div></div></div>')
            continue
        cur, best = g.get("actuel_mesure") or {}, g["meilleur"]
        lignes = ""
        for d in g["combinaisons"][:6]:
            actuel_ = (d["stop"] == cur.get("stop") and d["tp"] == cur.get("tp")
                       and d["trail"] == cur.get("trail"))
            ecart = d["moyenne"] - (cur.get("moyenne") or 0)
            lignes += (f'<div class="lab{" cur" if actuel_ else ""}">'
                       f'<u>stop {d["stop"]} %</u><u>TP {d["tp"] or "aucun"}</u><u>trail {d["trail"]} %</u>'
                       f'<b class="{cls(ecart)}">{ecart:+.1f} pts</b>'
                       f'<i>{d["gagnants"] * 100:.0f} % gagnants</i></div>')
        if cur:
            lignes += (f'<div class="lab cur"><u>stop {cur["stop"]} %</u><u>TP {cur["tp"] or "aucun"}</u>'
                       f'<u>trail {cur["trail"]} %</u><b>aujourd\'hui</b>'
                       f'<i>{cur["gagnants"] * 100:.0f} % gagnants</i></div>')
        ecart_ctrl = g.get("ecart_controle")
        garde = ""
        if ecart_ctrl is not None:
            garde = (f'<p class="muted" style="font-size:11px;margin:7px 0 0">Contrôle : avec les réglages '
                     f'd\'aujourd\'hui le laboratoire annonce {cur.get("moyenne", 0):+.1f} % alors que le bot '
                     f'a vraiment fait {g.get("reel", 0):+.1f} %. Il est donc optimiste d\'environ '
                     f'<b>{abs(ecart_ctrl):.0f} points</b> : compare les lignes entre elles, pas les valeurs '
                     f'absolues.</p>')
        blocs += (f'<h2>{e(LABELS.get(m, m))} <span class="muted">{g["trades"]} trades rejoués</span></h2>'
                  f'<div class="box">{lignes}{garde}</div>')
    if not blocs:
        return ""
    return ('<h2>🔬 Le laboratoire</h2><p class="muted" style="font-size:11.5px;margin:0 0 8px">'
            "Chaque trade clos garde sa vraie courbe de prix. On la rejoue avec d'autres sorties pour voir "
            "ce que ça aurait donné — sans rien risquer. L'écart est en points de pourcentage par trade, "
            "face aux réglages d'aujourd'hui.</p>" + blocs)


def regime_view(st):
    """Ce que le filtre de régime a coûté ou évité : 150 $ dorment, il faut le justifier."""
    j = st.get("regime_journal") or {}
    if len(j) < 5:
        return ""
    jours = sorted(j)
    fermes = [d for d in jours if not j[d].get("ouvert")]
    # mouvement du BTC sur les jours où le filtre bloquait, d'un jour au suivant
    cout = 0.0
    for i, d in enumerate(jours[:-1]):
        if not j[d].get("ouvert"):
            a, b = j[d].get("btc") or 0, j[jours[i + 1]].get("btc") or 0
            if a > 0 and b > 0:
                cout += (b / a - 1) * 100
    cash = st["markets"]["crypto"]["cash"]
    usd = cout / 100 * cash
    bon = usd <= 0
    return (f'<h2>Le filtre de régime</h2><div class="box">'
            f'<div class="ex"><span class="chip {"c-ok" if bon else "c-ko"}">{-usd:+.2f} $</span>'
            f'<div><b>{len(fermes)} jours sur {len(jours)} sans achat crypto</b>'
            f'<div class="muted" style="font-size:11.5px">Pendant ces journées le bitcoin a fait '
            f'{cout:+.1f} % au total. Rester en liquide a donc '
            f'{"évité" if bon else "coûté"} {abs(usd):.2f} $ sur les {cash:.0f} $ en attente.'
            f'</div></div></div>'
            f'<p class="muted" style="font-size:11px;margin:7px 0 0">Ce filtre existe pour éviter '
            f'les marchés baissiers. Quelques semaines ne suffisent pas à le juger — ce compteur sert '
            f'à trancher plus tard, avec des chiffres plutôt qu\'une intuition.</p></div>')


def avantage_view():
    """Le verdict : ce bot bat-il des stratégies qui ne demandent aucun travail ?"""
    try:
        from . import avantage
        a = avantage.load()
    except Exception:  # noqa: BLE001
        return ""
    if not a or not a.get("verdicts"):
        return ""
    lignes = "".join(
        f'<div class="ex"><span class="chip {"c-ok" if v["ecart"] > 0 else "c-ko"}">'
        f'{v["ecart"]:+.1f}</span><div><b>contre {e(v["contre"])}</b>'
        f'<div class="muted" style="font-size:11.5px">{e(v["detail"])}</div></div></div>'
        for v in a["verdicts"])
    gagne = a.get("battues", 0)
    col = "--up" if gagne == a.get("total") else ("--wn" if gagne else "--dn")
    return (f'<h2>⚖️ A-t-il un avantage ?</h2><div class="box">'
            f'<div style="font-size:15px;margin-bottom:7px"><b style="color:rgb(var({col}))">'
            f'{gagne} référence sur {a.get("total", 3)}</b> battue{"s" if gagne > 1 else ""}</div>'
            f'{lignes}<p class="muted" style="font-size:11.5px;margin:8px 0 0">{e(a.get("conclusion", ""))}</p>'
            f'<p class="muted" style="font-size:11px;margin:6px 0 0">Tout est en % de la mise, frais '
            f'compris. La moyenne est tirée par quelques gros gains, c\'est la <b>médiane</b> qui dit ce '
            f'qui arrive au trade ordinaire.</p></div>')


def regrets_view(st):
    """Ce que sont devenus les tokens refusés : quels filtres nous coûtent de l'argent."""
    try:
        from . import regrets
        reg = regrets.load()
        mise = regrets.mise_moyenne(st)
        rows = regrets.stats(reg, mise)
    except Exception:  # noqa: BLE001
        return ""
    pend = len(reg.get("pending", {}))
    if not rows:
        return ('<h2>🧪 Mes regrets</h2><div class="box"><p class="muted">Le bot note chaque token qu&rsquo;il refuse, '
                f'puis revient voir son prix 1 h, 6 h et 24 h plus tard. {pend} tokens sous observation, '
                'les premiers verdicts arrivent au bout de 24 h.</p></div>')
    ref = next((r for r in rows if r["filtre"] == "acheté"), None)
    filt = [r for r in rows if r["filtre"] != "acheté"][:6]
    head = (f'<div class="ex"><span class="chip c-ok">référence</span><div><b>Les tokens que j&rsquo;achète vraiment</b>'
            f'<div class="muted" style="font-size:12px">{ref["n"]} tokens · médiane {ref["mediane_pct"]:+.0f} % · '
            f'{ref["part_gagnants"] * 100:.0f} % de gagnants</div></div></div>') if ref else ""
    body = "".join(
        f'<div class="ex"><span class="chip {"c-ko" if r["regret_usd"] > 0 else "c-ok"}">'
        f'{"−" if r["regret_usd"] > 0 else "+"}{abs(r["regret_usd"]):.0f} $</span>'
        f'<div><b>{e(r["filtre"])}</b> <span class="muted">{r["n"]} tokens refusés</span>'
        f'<div class="muted" style="font-size:12px">médiane {r["mediane_pct"]:+.0f} %, '
        f'{r["part_gagnants"] * 100:.0f} % auraient gagné — '
        f'{"ce refus m&rsquo;a coûté de l&rsquo;argent" if r["regret_usd"] > 0 else "ce refus m&rsquo;a protégé"}'
        '</div></div></div>' for r in filt)
    return (f'<h2>🧪 Mes regrets</h2><div class="box">{head}{body}</div>'
            f'<p class="muted" style="font-size:11px">Estimation sur une mise de {mise:.0f} $ avec nos règles de sortie, '
            f'{pend} tokens encore sous observation. On ne voit que 3 prix par token : c&rsquo;est un ordre de grandeur '
            'pour comparer les filtres entre eux, pas un gain réel.</p>')


def evolution_view():
    """L'arbre des génomes : sélection naturelle des réglages."""
    try:
        from . import evolution as ev
        evo = ev.load()
    except Exception:  # noqa: BLE001
        return ""
    champ, hist = evo.get("champion"), evo.get("histoire") or []
    if not champ:
        return ('<h2>🧬 Évolution</h2><div class="box"><p class="muted">Dès que la mémoire des regrets aura assez '
                'd&rsquo;observations, 8 jeux de réglages vont s&rsquo;affronter sur ces données et les meilleurs '
                'se reproduiront.</p></div>')
    scores = [h["score"] for h in hist if h.get("score") is not None]
    spark = ""
    if len(scores) >= 2:
        lo, hi = min(scores), max(scores)
        rng = (hi - lo) or 1
        pts = " ".join(f'{i / (len(scores) - 1) * 300:.0f},{40 - (s - lo) / rng * 34:.0f}' for i, s in enumerate(scores))
        spark = (f'<svg viewBox="0 0 300 44" style="width:100%;height:44px;margin-top:6px">'
                 f'<polyline points="{pts}" fill="none" stroke="#34d399" stroke-width="2"/></svg>')
    noms = {"liquidite_min_usd": "liquidité minimum ($)", "age_max_heures": "âge maximum (h)",
            "hausse_h1_max_pct": "hausse 1 h maximum (%)", "ratio_achats_ventes_min": "ratio achats/ventes mini",
            "acceleration_volume_min": "accélération du volume mini", "stop_pct": "stop-loss (%)",
            "tp_partiel_pct": "prise de bénéfice (%)", "trailing_pct": "trailing stop (%)"}
    genes = "".join(f'<div class="ex"><span class="chip c-test">{v}</span><div>{e(noms.get(g, g.replace("_", " ")))}</div></div>'
                    for g, v in (champ.get("genes") or {}).items())
    tree = "".join(
        f'<div class="ex"><span class="chip {"c-ok" if i["id"] == champ["id"] else "c-test"}">'
        f'{"👑" if i["id"] == champ["id"] else "🧬"} {e(i["id"])}</span><div>'
        + (f'{i["score"]:+.1f} % par trade · {i["trades"]} trades rejoués' if i.get("score") is not None
           else '<span class="muted">🥚 nouveau-né, noté à la prochaine génération</span>'
           if i.get("ne") == evo.get("generation") else '<span class="muted">pas assez de trades pour être noté</span>')
        + (f'<div class="muted" style="font-size:12px">né de {e(" × ".join(i["parents"]))}</div>'
           if i.get("parents") else "")
        + '</div></div>'
        for i in sorted(evo.get("pop") or [], key=lambda x: (x.get("score") is None, -(x.get("score") or 0))))
    return (f'<h2>🧬 Évolution · génération {evo.get("generation", 0)}</h2><div class="box">'
            f'<div style="font-size:13px"><b>👑 Champion {e(champ["id"])}</b> — '
            f'{champ.get("score") or 0:+.1f} % par trade sur {champ.get("trades", 0)} trades rejoués</div>'
            f'{spark}{genes}</div><h2>Population</h2><div class="box">{tree}</div>'
            '<p class="muted" style="font-size:11px">8 jeux de réglages s&rsquo;affrontent sur les tokens réellement '
            'observés. Les 3 meilleurs se croisent et mutent, les autres meurent. Le champion est proposé au cerveau, '
            'qui le teste en vrai et l&rsquo;annule si ça ne marche pas.</p>')


def brain_view(st, cfg):
    """Onglet 🧠 : le cerveau en direct (niveau, réseau, pensées, expériences, journal) + thème choisi par l'IA."""
    try:
        with open("data/brain.json", encoding="utf-8") as fh:
            b = json.load(fh)
    except (OSError, ValueError):
        b = {}
    if isinstance(b, list):
        b = {"journal": b}
    journal, exps = b.get("journal") or [], b.get("experiences") or []
    theme = b.get("theme") or {}
    lvl, xp = b.get("niveau", 1), b.get("xp", 0)
    # réseau de neurones animé : plus il a d'expériences, plus il a de synapses actives
    layers = [4, 6, 6, 3]
    pts = [[(30 + li * 100, 20 + (i + 0.5) * 160 / n) for i in range(n)] for li, n in enumerate(layers)]
    lines, k = [], 0
    for a, bl in zip(pts, pts[1:]):
        for (x1, y1) in a:
            for (x2, y2) in bl:
                lines.append(f'<line class="syn" x1="{x1}" y1="{y1:.0f}" x2="{x2}" y2="{y2:.0f}"/>')
                if k % max(1, 9 - min(8, len(exps))) == 0:
                    lines.append(f'<line class="pulse" style="animation-delay:{(k % 11) * 0.2:.1f}s" x1="{x1}" y1="{y1:.0f}" x2="{x2}" y2="{y2:.0f}"/>')
                k += 1
    nodes = "".join(f'<circle class="nd" style="animation-delay:{(i % 7) * 0.3:.1f}s" cx="{x}" cy="{y:.0f}" r="7"/>'
                    for i, (x, y) in enumerate(p for layer in pts for p in layer))
    net = f'<svg class="net" viewBox="0 0 360 200">{"".join(lines)}{nodes}</svg>'
    last = journal[-1] if journal else {}
    thoughts = "".join(f'<div class="th" data-t="› {e(t)}"></div>'
                       for t in (last.get("pensees") or [])) or '<div class="th" data-t="› Je me réveille… première analyse bientôt."></div>'
    chip = {"en test": ("🧪 en test", "c-test"), "gardé": ("✅ gardé", "c-ok"), "annulé": ("↩️ annulé", "c-ko")}
    ex_html = "".join(
        f'<div class="ex"><span class="chip {chip.get(x["statut"], ("?", ""))[1]}">{chip.get(x["statut"], (x["statut"], ""))[0]}</span>'
        f'<div><b>{e(x["section"])}.{e(x["parametre"])}</b> {e(str(x["avant"]))} → {e(str(x["valeur"]))}'
        f'<div class="muted" style="font-size:12px">{"🧬 " if x.get("source") == "évolution" else ""}{e(x.get("raison", ""))} · avant {x.get("esp_avant", 0):+.2f} $/trade'
        + (f' · après {x["esp_apres"]:+.2f} $/trade' if "esp_apres" in x else "") + '</div></div></div>'
        for x in reversed(exps[-12:])) or '<p class="muted">Aucune expérience pour l\'instant.</p>'
    jr = "".join(f'<div class="ex"><span class="chip c-test">{e(j["date"][5:16].replace("T", " "))}</span><div>{e(j.get("analyse", ""))}'
                 + "".join(f'<div class="muted" style="font-size:12px">{e(v)}</div>' for v in j.get("verdicts", [])) + '</div></div>'
                 for j in reversed(journal[-6:]) if j.get("analyse") or j.get("verdicts")) or '<p class="muted">Le journal se remplira à chaque analyse (toutes les 30 min).</p>'
    kept = sum(1 for x in exps if x["statut"] == "gardé")
    killed = sum(1 for x in exps if x["statut"] == "annulé")
    html = (f'<div class="bh"><div class="em">{e(theme.get("humeur", "🧠"))}</div><div><div class="lvl">CERVEAU · NIVEAU {lvl}</div>'
            f'<div class="bt neon">{e(theme.get("titre", "MemeBot Pro"))}</div>'
            f'<div class="bar" style="width:180px"><i style="width:{(xp % 5) * 20}%"></i></div>'
            f'<div class="muted" style="font-size:11px">{len(journal)} analyses · {kept} idées gardées · {killed} annulées</div></div></div>'
            f'<div class="synth">{net}</div><h2>Pensées</h2><div class="box">{thoughts}</div>'
            f'<h2>Expériences</h2><div class="box">{ex_html}</div>'
            + avantage_view() + regime_view(st) + regrets_view(st) + labo_view(cfg) + evolution_view()
            + f'<h2>Journal</h2><div class="box">{jr}</div>'
            '<p class="muted" style="font-size:11px;margin-top:12px">Le cerveau ajuste seul des réglages bornés (argent fictif), '
            'annule ce qui ne marche pas et choisit le style de l\'appli. Il ne touche ni au code ni au mode réel.</p>')
    return html, theme


def build(st, cfg, prices, buys_allowed, block_reason):
    total = risk.total_equity(st, prices)
    start = float(cfg["capital_depart"])
    m0 = st["month"].get("start_equity", start)
    d0 = st["day"].get("start_equity", start)
    if st["paused"]:
        status = f"⛔ PAUSE — {e(st['pause_reason'])}"
    elif not buys_allowed:
        status = f"🟠 Achats bloqués — {e(block_reason)}"
    else:
        status = "● LIVE"
    paused = st["paused"] or not buys_allowed

    # ---------- Accueil : héros + graphique à plages ----------
    evs = markers(st)
    charts = "".join(f'<div class="rg" id="rg{i}" style="display:{"block" if i == 4 else "none"}">{chart(st["equity_history"], evs, sec)}</div>'
                     for i, (_, sec) in enumerate(RANGES))
    tabs_r = "".join(f'<button class="rb{" on" if i == 4 else ""}" onclick="rg({i})">{n}</button>' for i, (n, _) in enumerate(RANGES))
    profit = total - start
    roi = total / start

    allt = st["closed_trades"]
    best = max(allt, key=lambda t: t["pnl"], default=None)
    worst = min(allt, key=lambda t: t["pnl"], default=None)
    wr = (sum(1 for t in allt if t["pnl"] > 0) / len(allt) * 100) if allt else 0
    copied = sum(1 for t in allt if t["market"] == "memecoins" and "COPIE" in t.get("reason_in", ""))
    openp = sum(len(st["markets"][m]["positions"]) for m in MARKETS)
    kpi = "".join(f'<div class="card"><div class="k">{k}</div><div class="v {c}">{v}</div>{x}</div>' for k, v, c, x in [
        ("MEILLEUR", f"{best['pnl']:+.2f} $" if best else "–", cls(best["pnl"]) if best else "", ""),
        ("PIRE", f"{worst['pnl']:+.2f} $" if worst else "–", cls(worst["pnl"]) if worst else "", ""),
        ("RÉUSSITE", f"{wr:.0f} %", "", f'<div class="bar"><i style="width:{wr:.0f}%"></i></div>'),
        ("COPIÉS", str(copied), "", "")])

    cl = st.get("climate") or {}
    climate_html = (f'<div class="box" style="margin-top:10px;font-size:13px">🌡️ Climat de marché : <b>{e(cl.get("label", "…"))}</b> '
                    f'<span class="muted">· mise ×{cl.get("mult", 1.0):.2f}'
                    + (f' · peur/avidité {cl["fng"]}' if cl.get("fng") is not None else "")
                    + (" · " + e(", ".join(cl["notes"])) if cl.get("notes") else "") + '</span></div>')
    gauge_svg = gauge(roi)
    term_html = terminal(st, cfg)
    ticker = "".join(f'<span>{e(x["text"])}</span>' for x in (st.get("funnel_feed") or [])[-12:]) or "<span>MemeBot Pro · en attente de signaux</span>"

    # ---------- Bots ----------
    f = funnel.snapshot(st)
    feedl = st.get("funnel_feed") or []

    def last(agent, default):
        for x in reversed(feedl):
            if x["agent"] == agent:
                return f'{x["t"][11:16]} · {x["text"]}'
        return default
    mem = st["markets"]["memecoins"]
    nw = len([1 for v in (st.get("wallets") or {}).values() if v["wins"] >= 2])
    BOTS = [("🔍", "Scanner", last("scout", "scanne les tokens Solana et suit les portefeuilles gagnants"), f"{f['scout']} tokens", "#38bdf8"),
            ("🧹", "Filter", "règles dures : liquidité, âge, volume, flux acheteur", f"{f['filter']} éliminés", "#f59e0b"),
            ("🛡️", "Analyst", last("analyst", "RugCheck + test anti-arnaque Jupiter"), f"{f['analyst']} refusés", "#a78bfa"),
            ("🧠", "Brain", f"mise selon le risque · {mem['cash']:.2f} $ libres", f"{cfg['memecoins']['risque_par_trade_pct']:.1f} %/trade", "#eab308"),
            ("🎯", "Executor", last("sniper", "achète ou copie les smart wallets"), f"{f['sniper']} achats", "#22c55e"),
            ("🚨", "Guard", last("guard", "stops, trailing, sorties de sécurité"), f"{f['guard']} sorties", "#f472b6")]
    bot_rows = "".join(
        f'<div class="ag"><span class="ic" style="background:{col}33">{ic}</span><div class="gr"><b>{nm}</b> <span class="live">●</span>'
        f'<div class="muted">{e(ds)}</div></div><span class="pill" style="background:{col}33;color:{col}">{val}</span></div>'
        for ic, nm, ds, val, col in BOTS)
    bot_cards = "".join(
        f'<div class="bc"><div style="font-size:20px">{ic}</div><b>{nm}</b><div class="muted s2">{e(ds[:46])}</div>'
        f'<span class="pill" style="background:{col}33;color:{col}">{val}</span></div>' for ic, nm, ds, val, col in BOTS)
    funnel_html = (f'<div class="fn"><div style="flex:{max(f["scout"], 1)}">{f["scout"]}<span>Scout</span></div>'
                   f'<div style="flex:{max(f["scout"] - f["filter"], 1)}">{f["scout"] - f["filter"]}<span>Filter OK</span></div>'
                   f'<div style="flex:{max(f["sniper"] + 1, 1)}">{f["sniper"]}<span>Achetés</span></div></div>')

    # ---------- Activité ----------
    rows = []
    for t in allt[-25:]:
        sym = t["reason_in"].split(" :")[0] if t["market"] in ("memecoins", "lancements") else t["symbol"]
        rows.append((t["closed"], f'<div class="act">{avatar(sym)}<div class="gr"><b>{"Vendu" if t["pnl"] > 0 else "Stoppé"} {e(sym)}</b>'
                     f'<div class="muted">{e(t["reason_out"])} · {t["closed"][5:16].replace("T", " ")}</div></div>'
                     f'<div class="r"><b class="{cls(t["pnl"])}">{t["pnl"]:+.2f} $</b><div class="muted">{t["pnl_pct"]:+.1f} %</div></div></div>'))
    for m in MARKETS:
        for sym, p in mem_items(st, m):
            rows.append((p["opened"], f'<div class="act">{avatar(p.get("name", sym))}<div class="gr"><b>Acheté {e(str(p.get("name", sym)))}</b>'
                         f'<div class="muted">{LABELS[m]} · {p["opened"][5:16].replace("T", " ")}</div></div>'
                         f'<div class="r"><b>{p["cost"]:.2f} $</b><div class="muted">en cours</div></div></div>'))
    rows.sort(key=lambda r: r[0], reverse=True)
    act_html = "".join(r[1] for r in rows) or '<p class="muted">Aucune activité encore.</p>'
    act_top = "".join(r[1] for r in rows[:4]) or '<p class="muted">Aucune activité encore.</p>'
    # on ne garde qu'une ligne « N tokens scannés » : répétée 20 fois elle noyait le reste
    vus, utiles = set(), []
    for x in reversed(feedl[-120:]):
        cle = re.sub(r"\d+", "#", str(x.get("text", "")))
        if cle in vus and "scannés" in cle:
            continue
        vus.add(cle)
        utiles.append(x)
        if len(utiles) >= 20:
            break
    feed_html = "".join(
        f'<div class="fe"><span class="muted">{x["t"][11:16]}</span> <b>{e(x["agent"].capitalize())}</b> {e(x["text"])}</div>'
        for x in utiles) or '<p class="muted">En attente des premiers signaux.</p>'

    # ---------- Compte ----------
    mk_rows = ""
    for m in MARKETS:
        mk = st["markets"][m]
        eq = risk.market_equity(st, m, prices)
        r = (eq / mk["start_capital"] - 1) * 100
        on = "✅" if mk["enabled"] and cfg[m].get("actif", True) else "🚫"
        if not mk["enabled"] and mk.get("sleep_until"):
            on = f'<span title="{e(str(mk.get("disabled_reason") or ""))}">😴 {e(reveil_dans(mk["sleep_until"]))}</span>'
        elif mk.get("prudence", 1) < 1:
            on = f'✅ <span class="muted" style="font-size:10px">½ taille</span>' 
        mk_rows += (f'<tr><td><span class="dot" style="background:{COLORS[m]}"></span>{LABELS[m]} {on}</td>'
                    f'<td>{eq:.2f} $</td><td class="{cls(r)}">{pct(r)}</td><td>{len(mk["positions"])}/{cfg[m]["positions_max"]}</td></tr>')
    positions = positions_cards(st, cfg, prices)
    st_rows = ""
    for m in list(MARKETS) + ["total"]:
        trades = allt if m == "total" else [t for t in allt if t["market"] == m]
        s = stats(trades)
        label = "Total" if m == "total" else LABELS[m]
        st_rows += (f"<tr><td>{label}</td><td>0</td><td>–</td><td>–</td></tr>" if not s else
                    f'<tr><td>{label}</td><td>{s["n"]}</td><td>{s["win_rate"]:.0f} %</td><td class="{cls(s["pnl"])}">{s["pnl"]:+.2f} $</td></tr>')
    from .strategies.memecoins import shadow_stats
    groups, pending = shadow_stats(st)
    sh_rows = "".join(f'<tr><td>{e(g["decision"])}</td><td>{g["n"]}</td><td>{g["mediane"] * 100:+.0f} %</td><td>{g["effondres"] * 100:.0f} %</td></tr>' for g in groups)
    shadow = (f'<table><tr><th>Décision</th><th>Nb</th><th>Médiane 24h</th><th>Effondrés</th></tr>{sh_rows}</table>' if groups
              else f'<p class="muted">Premières mesures à 24 h ({pending} tokens en attente).</p>')
    sel = st["last_eval"].get("actions_selection")
    etf = f'<p class="muted">Sélection ETF {e(sel["mois"])} : <b>{e(", ".join(sel["cible"]) or "cash")}</b></p>' if sel else ""
    items, ready = readiness(st, cfg)
    ready_html = "".join(f'<div class="ck" style="color:{"#34d399" if ok else "#fb7185"}">{"✓" if ok else "✗"} {e(lbl)} <span class="muted">· {e(d)}</span></div>' for lbl, ok, d in items)
    ready_html = (f'{ready_html}<p class="muted" style="font-size:12px;margin:8px 0 0">'
                  + ("✅ Critères réunis : tu peux envisager un tout petit test réel (le bot ne l'active jamais seul)."
                     if ready else "Le mode réel reste éteint tant que tous les critères ne sont pas verts.") + "</p>")
    log = e("\n".join(st["log"][-14:]))
    fx = fx_events(st)
    brain_tab, theme = brain_view(st, cfg)
    deflook = "cerveau" if theme.get("accent") else "neon"

    page = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>MemeBot Pro</title>
<link rel="manifest" href="manifest.webmanifest"><link rel="apple-touch-icon" href="icon-180.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="MemeBot">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent"><meta name="theme-color" content="#0b1020">
<style>
:root{{--a:255,79,216;--b:34,211,238;--bg:13,4,32;--bg2:18,5,43;--bg3:27,8,51;--fg:245,233,255;
--mut:180,151,214;--off:139,107,176;--lbl:192,132,252;--up:52,211,153;--dn:251,113,133;--wn:253,186,116;
--upbg:5,46,43;--dnbg:63,13,29;--wnbg:67,20,7;--sf:255,255,255;--hi:255,255,255;--rad:16px;
--ff:-apple-system,system-ui,sans-serif;--up:52,211,153}}
body[data-look=obsidian]{{--a:148,163,184;--b:45,212,191;--bg:7,9,11;--bg2:13,16,20;--bg3:22,26,32;
--fg:232,237,243;--mut:125,137,152;--off:88,98,111;--lbl:148,163,184;--up:74,222,128;--dn:248,113,113;
--wn:251,191,36;--upbg:6,26,16;--dnbg:32,10,12;--wnbg:32,24,6;--rad:6px;
--ff:ui-monospace,SFMono-Regular,Menlo,monospace;
background:radial-gradient(rgba(var(--a),.17) 1px,transparent 1px) 0 0/21px 21px,rgb(var(--bg))}}
body[data-look=paper]{{--a:24,28,34;--b:13,148,136;--bg:243,242,238;--bg2:255,255,255;--bg3:228,226,220;
--fg:20,22,27;--mut:108,112,120;--off:152,156,164;--lbl:62,66,74;--up:21,128,61;--dn:190,30,45;
--wn:180,100,10;--upbg:220,240,225;--dnbg:250,226,226;--wnbg:250,240,220;--sf:0,0,0;--hi:0,0,0;--rad:6px;
--ff:ui-monospace,SFMono-Regular,Menlo,monospace;
background:radial-gradient(rgba(var(--sf),.13) 1px,transparent 1px) 0 0/21px 21px,rgb(var(--bg))}}
body[data-look=obsidian],body[data-look=paper]{{font-family:var(--ff)}}
body[data-look=obsidian] [class],body[data-look=paper] [class]{{box-shadow:none}}
body[data-look=obsidian] .neon,body[data-look=paper] .neon{{text-shadow:none;color:rgb(var(--fg))}}
body[data-look=obsidian] .pnl,body[data-look=paper] .pnl{{text-shadow:none}}
body[data-look=obsidian] h2,body[data-look=paper] h2{{font-weight:400}}
body[data-look=obsidian] .big,body[data-look=paper] .big{{letter-spacing:-2px}}
body[data-look=paper] nav{{background:rgba(255,255,255,.93)}}
body[data-look=paper] .term,body[data-look=paper] .box,body[data-look=paper] .card,body[data-look=paper] .bc,body[data-look=paper] .synth{{background:rgb(var(--bg2))}}
.conv{{display:flex;align-items:stretch;gap:0;overflow-x:auto;padding:2px 0 8px;scrollbar-width:none}}
.conv::-webkit-scrollbar{{display:none}}
.stn{{flex:none;width:118px;border:1px solid rgba(var(--a),.28);border-radius:var(--rad);
background:rgba(var(--sf),.04);padding:8px;opacity:.45}}
.stn.on{{opacity:1;border-color:rgba(var(--b),.55);background:rgba(var(--b),.07)}}
.sn{{font:10px var(--ff);letter-spacing:.1em;color:rgb(var(--mut))}}
.sv{{font-size:21px;font-weight:700;letter-spacing:-.5px;margin:2px 0;font-variant-numeric:tabular-nums}}
.sq{{font-size:10.5px;color:rgb(var(--off));line-height:1.25;min-height:26px}}
.sr{{font:9.5px var(--ff);color:rgb(var(--b));letter-spacing:.05em;margin-top:3px}}
.tapis{{flex:none;width:30px;display:flex;align-items:center;justify-content:center;gap:3px}}
.tapis i{{width:4px;height:4px;border-radius:50%;background:rgba(var(--b),.75);animation:flux 1.6s linear infinite}}
.tapis i:nth-child(2){{animation-delay:.25s}} .tapis i:nth-child(3){{animation-delay:.5s}}
@keyframes flux{{0%,100%{{opacity:.15;transform:translateX(-5px)}}50%{{opacity:1;transform:translateX(5px)}}}}
.scr{{border-bottom:1px solid rgba(var(--a),.14);padding:7px 0;display:grid;
grid-template-columns:1fr 58px 68px;grid-template-areas:"a b c" "d d d";gap:3px 8px;align-items:center}}
.scr:last-of-type{{border:0}}
.sc1{{grid-area:a;display:flex;gap:7px;align-items:baseline;min-width:0}}
.sc1 b{{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.sc1 span{{font-size:10.5px;flex:none}}
.sc2{{grid-area:b}} .scb{{height:7px;border-radius:4px;background:rgba(var(--sf),.1);overflow:hidden}}
.scb i{{display:block;height:100%;border-radius:4px}}
.sc3{{grid-area:c;text-align:right}} .sc3 b{{font-size:15px;font-variant-numeric:tabular-nums}}
.sc3 u{{display:block;font:8.5px var(--ff);color:rgb(var(--off));text-decoration:none;letter-spacing:.06em;text-transform:uppercase}}
.sc4{{grid-area:d;font:10px var(--ff);color:rgb(var(--off));letter-spacing:.02em}}
.term2{{background:rgba(var(--sf),.05);border:1px solid rgba(var(--a),.22);border-radius:var(--rad);
padding:8px;max-height:340px;overflow-y:auto;font-family:var(--ff)}}
.lg{{display:flex;gap:7px;align-items:baseline;font-size:10.5px;padding:2.5px 0;border-bottom:1px solid rgba(var(--sf),.05)}}
.lg u{{color:rgb(var(--off));text-decoration:none;flex:none;font-size:9.5px}}
.lg b{{flex:none;font-size:8.5px;letter-spacing:.08em;border:1px solid;border-radius:3px;padding:0 3px}}
.lg span{{color:rgb(var(--mut));overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.lab{{display:flex;flex-wrap:wrap;gap:3px 9px;align-items:baseline;font:11px var(--ff);
padding:5px 6px;border-bottom:1px solid rgba(var(--a),.12);border-radius:4px}}
.lab:last-of-type{{border-bottom:0}}
.lab.cur{{background:rgba(var(--b),.1);border:1px solid rgba(var(--b),.4)}}
.lab u{{color:rgb(var(--off));text-decoration:none;letter-spacing:.03em}}
.lab b{{margin-left:auto;font-variant-numeric:tabular-nums}}
.lab i{{font-style:normal;color:rgb(var(--off));font-size:10px;width:100%}}
.hb{{display:flex;align-items:center;gap:8px;font-size:11.5px;margin:5px 0}}
.hb u{{text-decoration:none;color:rgb(var(--mut));min-width:74px;flex:none}}
.hb b{{min-width:52px;text-align:right;font-variant-numeric:tabular-nums}}
.hbar{{flex:1;height:9px;border-radius:5px;background:rgba(var(--sf),.08);overflow:hidden}}
.hbar i{{display:block;height:100%;border-radius:5px}}
.hours{{display:flex;align-items:center;gap:1.5px;height:104px}}
.hcol{{flex:1;height:100%;display:flex;flex-direction:column;justify-content:center}}
.hcol i{{display:block;width:100%;border-radius:2px;min-height:2px}}
.hax{{display:flex;justify-content:space-between;font-size:9.5px;color:rgb(var(--off));margin-top:4px;letter-spacing:.06em}}
.cal{{display:grid;grid-template-columns:repeat(7,1fr);gap:4px}}
.cal i{{display:block;aspect-ratio:1;border-radius:3px}}
.pcard{{border:1px solid rgba(var(--a),.26);border-radius:var(--rad);background:rgba(var(--sf),.04);
padding:10px;margin-bottom:10px}}
.ph{{display:flex;align-items:center;gap:9px;margin-bottom:6px}}
.pchart{{width:100%;height:78px;display:block;margin:2px 0 4px;overflow:visible}}
.pf{{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:11px;color:rgb(var(--fg));font-variant-numeric:tabular-nums}}
.pf u{{color:rgb(var(--off));text-decoration:none;text-transform:uppercase;font-size:9.5px;letter-spacing:.08em;margin-right:4px}}
.pf i{{font-style:normal}}
a.ext{{color:rgb(var(--b));text-decoration:none;font-size:11px;border-bottom:1px dotted rgba(var(--b),.6)}}
/* ——— barre d'état façon terminal ——— */
.sb{{font:10px/1.5 var(--ff);letter-spacing:.1em;color:rgb(var(--mut));text-transform:uppercase;
display:flex;flex-wrap:nowrap;gap:4px 11px;align-items:baseline;padding-bottom:5px;
overflow-x:auto;white-space:nowrap;scrollbar-width:none}} .sb::-webkit-scrollbar{{display:none}}
.sb b{{color:rgb(var(--fg));font-weight:600}} .sb u{{color:rgb(var(--off));text-decoration:none}}
.sb .o{{color:rgb(var(--up))}} .sb .rfr{{cursor:pointer;color:rgb(var(--b));border-bottom:1px dotted}} .sb .c{{color:rgb(var(--off))}}
.ruler{{height:11px;margin-bottom:10px;border-bottom:1px solid rgba(var(--a),.28);
background:repeating-linear-gradient(90deg,rgba(var(--a),.42) 0 1px,transparent 1px 100%) bottom/22px 5px no-repeat;
background-size:22px 5px}}
/* ——— fiche de trade (« specimen ») ——— */
.spec{{border:1px solid rgba(var(--a),.3);border-radius:var(--rad);background:rgba(var(--sf),.04);
margin-bottom:10px;overflow:hidden;font-family:var(--ff)}}
.spec .sh{{display:flex;align-items:center;gap:8px;padding:7px 10px;border-bottom:1px solid rgba(var(--a),.24);
font-size:11px;letter-spacing:.12em;text-transform:uppercase}}
.spec .sh i{{font-style:normal;color:rgb(var(--off))}} .spec .sh b{{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.sgrid{{display:grid;grid-template-columns:auto 1fr;gap:1px 10px;padding:8px 10px;font-size:11.5px}}
.sgrid u{{color:rgb(var(--off));text-decoration:none;letter-spacing:.08em;text-transform:uppercase;font-size:10px}}
.sgrid span{{text-align:right;color:rgb(var(--fg))}}
.sfoot{{display:flex;align-items:center;gap:12px;padding:8px 10px;border-top:1px solid rgba(var(--a),.18)}}
.gauge{{width:54px;height:54px;border-radius:50%;flex:none;display:flex;align-items:center;justify-content:center;
font-size:12px;font-weight:700;position:relative}}
.gauge:before{{content:"";position:absolute;inset:5px;border-radius:50%;background:rgb(var(--bg))}}
.gauge span{{position:relative}} .gauge u{{display:block;font-size:8px;color:rgb(var(--off));text-decoration:none;letter-spacing:.1em}}
.swhy{{font-size:11px;color:rgb(var(--mut));flex:1;min-width:0}}
/* ——— sélecteur de thème ——— */
.look{{display:flex;align-items:center;gap:8px;margin:18px 0 4px;font:10px var(--ff);
letter-spacing:.14em;text-transform:uppercase;color:rgb(var(--off))}}
.look select{{font:11px var(--ff);letter-spacing:.1em;text-transform:uppercase;color:rgb(var(--fg));
background:rgba(var(--sf),.06);border:1px solid rgba(var(--a),.4);border-radius:var(--rad);padding:5px 9px}}
/* ——— constellation ——— */
.cnv{{width:100%;height:300px;display:block;border:1px solid rgba(var(--a),.24);border-radius:var(--rad);
background:rgba(var(--sf),.03)}}
.lgd{{display:flex;gap:12px;flex-wrap:wrap;font:10px var(--ff);letter-spacing:.08em;color:rgb(var(--off));margin-top:6px;text-transform:uppercase}}
.lgd i{{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:4px}}
*{{box-sizing:border-box}} body{{margin:0;color:rgb(var(--fg));font:15px/1.4 -apple-system,system-ui,sans-serif;padding:calc(env(safe-area-inset-top) + 10px) 14px 96px;max-width:760px;margin:auto;
background:radial-gradient(120% 60% at 50% -10%,rgba(var(--a),.33),transparent 60%),radial-gradient(80% 40% at 100% 30%,rgba(var(--b),.27),transparent 60%),rgb(var(--bg));min-height:100vh}}
h2{{font-size:12px;margin:22px 0 8px;color:rgb(var(--lbl));text-transform:uppercase;letter-spacing:.14em;display:flex;justify-content:space-between}}
.hero{{padding:10px 0 2px}} .big{{font-size:46px;font-weight:800;letter-spacing:-1px;line-height:1.05}}
.neon{{color:rgb(var(--hi));text-shadow:0 0 8px rgb(var(--a)),0 0 22px rgba(var(--a),.6),0 0 40px rgba(var(--b),.33)}}
.pnl{{font-size:22px;font-weight:800;margin:2px 0 4px;text-shadow:0 0 12px currentColor}}
.row{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px}}
.badge{{padding:3px 10px;border-radius:99px;font-weight:700;font-size:12px;background:rgb(var(--bg3));border:1px solid rgba(var(--a),.33)}}
.badge.pos{{background:rgb(var(--upbg));color:rgb(var(--up));border-color:rgba(var(--up),.33)}} .badge.neg{{background:rgb(var(--dnbg));color:rgb(var(--dn));border-color:rgba(var(--dn),.33)}}
.livep{{background:rgb(var(--upbg));color:rgb(var(--up));padding:3px 10px;border-radius:99px;font-size:11px;font-weight:800;border:1px solid rgba(var(--up),.4);box-shadow:0 0 10px rgba(var(--up),.27)}}
.livep.off{{background:rgb(var(--wnbg));color:rgb(var(--wn));border-color:rgba(var(--wn),.4);box-shadow:none}}
.tiles{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:12px 0}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}}
.card{{background:rgba(var(--sf),.05);border:1px solid rgba(var(--a),.27);border-radius:14px;padding:9px;box-shadow:0 0 14px rgba(var(--a),.12) inset}} .k{{font-size:9px;color:rgb(var(--lbl));letter-spacing:.12em}} .v{{font-size:16px;font-weight:800}}
.bar{{height:5px;border-radius:9px;background:rgb(var(--bg3));margin-top:6px;overflow:hidden}} .bar i{{display:block;height:100%;background:linear-gradient(90deg,rgb(var(--b)),rgb(var(--up)))}}
.pos{{color:rgb(var(--up))}} .neg{{color:rgb(var(--dn))}} .muted{{color:rgb(var(--mut))}} .s2{{font-size:11px;margin:2px 0 6px}}
.synth{{border:1px solid rgba(var(--a),.27);border-radius:18px;padding:6px 6px 2px;background:linear-gradient(180deg,rgba(var(--bg3),.8),rgba(var(--bg),.8)),repeating-linear-gradient(0deg,transparent 0 22px,rgba(var(--a),.08) 22px 23px),repeating-linear-gradient(90deg,transparent 0 40px,rgba(var(--a),.08) 40px 41px);box-shadow:0 0 24px rgba(var(--a),.13)}}
.rbar{{display:flex;justify-content:space-between;margin-top:4px}} .rb{{background:none;border:0;color:rgb(var(--off));font-weight:800;font-size:12px;padding:8px 12px;border-radius:99px}} .rb.on{{background:rgba(var(--a),.2);color:rgb(var(--hi));box-shadow:0 0 12px rgba(var(--a),.33)}}
table{{width:100%;border-collapse:collapse;font-size:13px}} th,td{{text-align:left;padding:7px 4px;border-bottom:1px solid rgba(var(--a),.13)}} th{{color:rgb(var(--lbl));font-weight:500}}
.dot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}}
.box{{background:rgba(var(--sf),.04);border:1px solid rgba(var(--a),.2);border-radius:16px;padding:10px 12px}} pre{{white-space:pre-wrap;font-size:11px;color:rgb(var(--mut));margin:0}}
.ag,.act{{display:flex;align-items:center;gap:11px;padding:9px 0;border-bottom:1px solid rgba(var(--a),.13)}} .ag:last-child,.act:last-child{{border:0}}
.gr{{flex:1;min-width:0;font-size:14px}} .gr .muted{{font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .r{{text-align:right}}
.ic{{width:38px;height:38px;border-radius:11px;display:flex;align-items:center;justify-content:center;font-size:18px}}
.av{{width:34px;height:34px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:11px;font-weight:800;color:rgb(var(--hi));box-shadow:0 0 10px rgba(var(--a),.33)}} td .av{{width:26px;height:26px;font-size:9px}}
.live{{color:rgb(var(--up));font-size:9px;animation:b 1.6s infinite}} @keyframes b{{50%{{opacity:.25}}}}
.pill{{font-size:11px;padding:4px 9px;border-radius:99px;white-space:nowrap;font-weight:700}}
.scroll{{display:flex;gap:10px;overflow-x:auto;padding-bottom:4px;scrollbar-width:none}} .bc{{min-width:150px;background:rgba(var(--sf),.05);border:1px solid rgba(var(--a),.2);border-radius:16px;padding:12px}}
.fe{{font-size:12px;padding:3px 0}} .fn{{display:flex;gap:6px;margin-bottom:8px}} .fn div{{background:rgba(var(--a),.13);border-radius:10px;padding:8px 6px;text-align:center;font-weight:800;font-size:17px;min-width:70px}} .fn span{{display:block;font-size:10px;color:rgb(var(--lbl));font-weight:500}}
.ticker{{overflow:hidden;white-space:nowrap;font:11px ui-monospace,monospace;color:rgb(var(--b));border-bottom:1px solid rgba(var(--a),.2);padding-bottom:6px}} .ticker div{{display:inline-block;padding-left:100%;animation:tk 60s linear infinite}} .ticker span{{margin-right:34px}} @keyframes tk{{to{{transform:translateX(-100%)}}}}
.term{{margin-top:12px;border:1px solid rgba(var(--b),.4);border-radius:16px;background:rgba(var(--bg),.85);box-shadow:0 0 20px rgba(var(--b),.13);font-family:ui-monospace,Menlo,monospace;overflow:hidden}}
.th{{display:flex;align-items:center;gap:6px;padding:8px 10px;border-bottom:1px solid rgba(var(--b),.2);font-size:11px;color:rgb(var(--mut))}} .th i{{width:9px;height:9px;border-radius:50%}} .th span{{flex:1;margin-left:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.tb{{display:grid;grid-template-columns:1fr 1.25fr;gap:8px;padding:10px}} .tgt{{border:1px solid rgba(var(--b),.2);border-radius:12px;padding:8px;text-align:center}}
.radar{{margin:8px auto;width:104px;height:104px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:800;color:rgb(var(--hi));background:radial-gradient(circle,rgba(var(--b),.33) 0 28%,transparent 29%),repeating-radial-gradient(circle,transparent 0 16px,rgba(var(--b),.2) 16px 17px);box-shadow:0 0 24px rgba(var(--b),.33);position:relative}}
.radar:after{{content:"";position:absolute;inset:0;border-radius:50%;background:conic-gradient(from 0deg,rgba(var(--b),.0) 70%,rgba(var(--b),.6));animation:sp 2.4s linear infinite}} @keyframes sp{{to{{transform:rotate(360deg)}}}} .radar span{{position:relative;z-index:1;font-size:12px}}
.intel{{border:1px solid rgba(var(--a),.4);border-radius:12px;padding:8px}} .it{{display:flex;align-items:center;gap:8px;margin:6px 0}} .ig{{display:grid;grid-template-columns:1fr 1fr;gap:4px 8px;margin-bottom:6px}} .ir{{font-size:11px;display:flex;flex-direction:column}} .ir span{{color:rgb(var(--mut));font-size:9px}}
.ck{{font-size:10.5px;color:rgb(var(--up));padding:1px 0}}
.logs{{padding:6px 10px 10px;border-top:1px solid rgba(var(--b),.13);font-size:11px}} .ln{{display:grid;grid-template-columns:38px 62px 1fr;gap:6px;padding:2px 0}} .ln span:last-child{{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.tg-scout{{color:rgb(var(--b))}} .tg-analyst{{color:rgb(var(--lbl))}} .tg-sniper{{color:rgb(var(--up))}} .tg-guard{{color:rgb(var(--dn))}}
nav{{position:fixed;left:0;right:0;bottom:0;background:rgba(var(--bg2),.93);backdrop-filter:blur(14px);display:flex;justify-content:space-around;padding:8px 0 calc(env(safe-area-inset-bottom) + 8px);border-top:1px solid rgba(var(--a),.27)}}
nav button{{background:none;border:0;color:rgb(var(--off));font-size:11px;display:flex;flex-direction:column;align-items:center;gap:2px;padding:4px 14px}} nav button i{{font-style:normal;font-size:21px}} nav button.on{{color:rgb(var(--a));text-shadow:0 0 10px rgb(var(--a))}}
.tab{{display:none}} .tab.on{{display:block}}
.fx{{position:fixed;inset:0;z-index:50;display:flex;align-items:center;justify-content:center;pointer-events:auto;background:radial-gradient(circle,#0000 30%,rgba(var(--bg),.8));animation:fxbg 2.6s ease forwards}}
.fxc{{position:relative;text-align:center;padding:22px 28px;border-radius:24px;background:rgba(var(--bg2),.95);border:2px solid var(--c);box-shadow:0 0 30px var(--c),0 0 80px var(--c) inset;animation:pop .5s cubic-bezier(.2,1.6,.4,1) both}}
.fxc .em{{font-size:54px;animation:bob .8s ease-in-out infinite alternate}} .fxc .t{{font-size:13px;letter-spacing:.2em;color:var(--c);font-weight:800}}
.fxc .n{{font-size:30px;font-weight:900;color:rgb(var(--hi));text-shadow:0 0 14px var(--c)}} .fxc .v{{font-size:22px;font-weight:800;color:var(--c)}} .fxc .m{{font-size:12px;color:rgb(var(--mut))}}
.fx.loss .fxc{{animation:pop .5s both,shake .45s .5s 2}}
.pt{{position:fixed;left:50%;top:50%;font-size:22px;pointer-events:none;z-index:51;animation:fly 1.6s ease-out forwards}}
.fl{{position:fixed;inset:0;z-index:49;pointer-events:none;background:var(--c);animation:flash .5s ease-out forwards}}
@keyframes pop{{from{{transform:scale(.3) rotate(-8deg);opacity:0}}to{{transform:none;opacity:1}}}}
@keyframes bob{{to{{transform:translateY(-8px) scale(1.08)}}}}
@keyframes shake{{25%{{transform:translateX(-10px)}}75%{{transform:translateX(10px)}}}}
@keyframes fly{{0%{{transform:translate(-50%,-50%) scale(.4);opacity:1}}100%{{transform:translate(calc(-50% + var(--x)),calc(-50% + var(--y))) rotate(var(--r)) scale(1.1);opacity:0}}}}
@keyframes flash{{from{{opacity:.35}}to{{opacity:0}}}} @keyframes fxbg{{0%,85%{{opacity:1}}100%{{opacity:0}}}}
.bh{{display:flex;align-items:center;gap:14px;margin:6px 0 10px}} .bh .em{{font-size:54px;animation:bob 1.6s ease-in-out infinite alternate;filter:drop-shadow(0 0 14px rgb(var(--a)))}}
.lvl{{font-size:12px;color:rgb(var(--lbl));letter-spacing:.12em}} .bt{{font-size:22px;font-weight:900}}
.net{{width:100%;height:auto;display:block}} .net .syn{{stroke:rgba(var(--b),.27);stroke-width:1}} .net .pulse{{stroke:rgb(var(--a));stroke-width:2;stroke-dasharray:6 140;animation:fire 2.2s linear infinite}}
.net .nd{{fill:rgb(var(--bg2));stroke:rgb(var(--b));stroke-width:2;animation:glow 2s ease-in-out infinite alternate}} @keyframes fire{{to{{stroke-dashoffset:-146}}}} @keyframes glow{{to{{fill:rgba(var(--b),.33)}}}}
.th{{font:13px ui-monospace,Menlo,monospace;color:rgb(var(--fg));margin:6px 0;min-height:1.4em}} .th.typing:after{{content:"▌";color:rgb(var(--a));animation:caret .8s step-end infinite}} @keyframes caret{{50%{{opacity:0}}}}
.ex{{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-bottom:1px solid rgba(var(--a),.13);font-size:13px}} .ex:last-child{{border:0}}
.chip{{font-size:10px;font-weight:800;padding:3px 8px;border-radius:99px;white-space:nowrap}} .c-test{{background:rgba(var(--b),.13);color:rgb(var(--b))}} .c-ok{{background:rgba(var(--up),.13);color:rgb(var(--up))}} .c-ko{{background:rgba(var(--dn),.13);color:rgb(var(--dn))}}
.replay{{background:rgba(var(--a),.13);border:1px solid rgba(var(--a),.4);color:rgb(var(--hi));border-radius:99px;font-size:11px;font-weight:800;padding:4px 10px}}
</style></head><body data-look="{deflook}" data-maj="{iso()}">
{status_bar()}
<div class="tab on" id="t0">
 <div class="ticker"><div>{ticker}</div></div>
 <div class="hero"><div class="row" style="justify-content:space-between"><span class="muted" style="letter-spacing:3px;font-size:11px">EQUITY</span><span><button class="replay" onclick="fxReplay()">🎬 Rejouer</button> <span class="livep{" off" if paused else ""}">{status}</span></span></div>
 <div class="row" style="justify-content:space-between;align-items:center;flex-wrap:nowrap"><div>
  <div class="big neon">{total:,.2f} $</div>
  <div class="pnl {cls(profit)}">{profit:+.2f} $ <span class="muted" style="font-size:12px">PNL depuis le départ</span></div>
  <div class="row"><span class="badge {cls(profit)}">{pct(profit / start * 100)}</span><span class="badge">jour {pct((total / d0 - 1) * 100)}</span><span class="badge">mois {pct((total / m0 - 1) * 100)}</span></div>
 </div>{gauge_svg}</div></div>
 <div class="tiles">{kpi}</div>
 <div class="synth">{charts}<div class="rbar">{tabs_r}</div></div>
 {term_html}{climate_html}
 <h2>Bots <span class="muted">{len(BOTS)} en marche</span></h2><div class="scroll">{bot_cards}</div>
 <h2>Activité <a href="#" onclick="tab(2);return false" style="color:#22d3ee;text-transform:none">Tout voir</a></h2><div class="box">{act_top}</div>
 {constellation(st)}
 {look_picker()}
 <p class="muted" style="font-size:11px;margin-top:14px">Argent fictif · mis à jour {iso()[5:16].replace("T", " ")} UTC</p>
</div>
<div class="tab" id="t1">
 {usine(st)}
 {screener(st)}
 <h2>Copy funnel <span class="muted" style="text-transform:none">{nw} smart wallets suivis · {f['copy_signals']} signaux</span></h2>
 <div class="box">{funnel_html}</div>
 <h2>Bots <span class="muted">{len(BOTS)} en marche</span></h2><div class="box">{bot_rows}</div>
 <h2>Fil en direct</h2><div class="box">{feed_html}</div>
 {terminal_log(st)}
</div>
<div class="tab" id="t4">{brain_tab}</div>
<div class="tab" id="t2"><h2>Derniers trades <span class="muted">fiches</span></h2>{specimens(st, cfg)}<h2>Activité</h2><div class="box">{act_html}</div></div>
<div class="tab" id="t3">
 <h2>Par marché</h2><table><tr><th>Marché</th><th>Capital</th><th>Résultat</th><th>Pos.</th></tr>{mk_rows}</table>
 <h2>Positions ouvertes</h2>{positions}{etf}
 <h2>Statistiques</h2><table><tr><th>Marché</th><th>Trades</th><th>Réussite</th><th>P&amp;L</th></tr>{st_rows}</table>
 <p style="margin:8px 0 0">{export_csv(allt)}</p>
 {repartition_r(allt, cfg)}
 {par_raison(allt)}
 {par_heure(allt)}
 {calendrier(allt)}
 {benchmark(st)}
 {presque(_reg(), cfg)}
 <h2>Les filtres marchent-ils ? (suivi 24 h)</h2><div class="box">{shadow}</div>
 <h2>Prêt pour le réel ?</h2><div class="box">{ready_html}</div>
 <h2>Journal</h2><div class="box"><pre>{log}</pre></div>
 <p class="muted" style="margin-top:20px">⚠️ Argent fictif uniquement. Les performances passées ne garantissent rien.</p>
</div>
<nav><button class="on" onclick="tab(0)"><i>🏠</i>Accueil</button><button onclick="tab(1)"><i>🤖</i>Bots</button>
<button onclick="tab(2)"><i>⚡</i>Activité</button><button onclick="tab(4)"><i>🧠</i>Cerveau</button><button onclick="tab(3)"><i>👤</i>Compte</button></nav>
<script>
function tab(i){{document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('on',t.id=='t'+i));document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.getAttribute('onclick')=='tab('+i+')'));try{{localStorage.setItem('tab',i)}}catch(e){{}};window.scrollTo(0,0)}}
function rg(i){{document.querySelectorAll('.rg').forEach((r,k)=>r.style.display=k==i?'block':'none');document.querySelectorAll('.rb').forEach((b,k)=>b.classList.toggle('on',k==i))}}
try{{var s=localStorage.getItem('tab');if(s)tab(+s)}}catch(e){{}}
var FX={fx};
var FXS={{buy:{{c:'#22d3ee',e:'🚀',t:'ACHAT',p:['💎','🚀','✨','🟢']}},win:{{c:'#34d399',e:'🤑',t:'VENTE GAGNANTE',p:['💰','💵','🤑','✨']}},loss:{{c:'#fb7185',e:'💀',t:'VENTE À PERTE',p:['💀','🩸','📉']}}}};
function fxShow(ev){{var s=FXS[ev.k];var d=document.createElement('div');d.className='fx '+ev.k;d.style.setProperty('--c',s.c);
var v=ev.k=='buy'?ev.v.toFixed(2)+' $ investis':(ev.v>0?'+':'')+ev.v.toFixed(2)+' $';
d.innerHTML='<div class="fxc"><div class="em">'+s.e+'</div><div class="t">'+s.t+'</div><div class="n"></div><div class="v">'+v+'</div><div class="m"></div></div>';
d.querySelector('.n').textContent=ev.n;d.querySelector('.m').textContent=ev.m+(ev.r?' · '+ev.r:'');
d.onclick=function(){{d.remove()}};document.body.appendChild(d);
var f=document.createElement('div');f.className='fl';f.style.setProperty('--c',s.c);document.body.appendChild(f);
for(var i=0;i<(ev.k=='loss'?14:34);i++){{var p=document.createElement('span');p.className='pt';p.textContent=s.p[i%s.p.length];
var a=Math.random()*6.28,r=120+Math.random()*220;p.style.setProperty('--x',Math.cos(a)*r+'px');p.style.setProperty('--y',(Math.sin(a)*r+(ev.k=='loss'?160:-40))+'px');
p.style.setProperty('--r',(Math.random()*720-360)+'deg');p.style.animationDelay=(Math.random()*.25)+'s';document.body.appendChild(p);setTimeout(function(x){{x.remove()}},2000,p)}}
try{{navigator.vibrate&&navigator.vibrate(ev.k=='loss'?[80,60,80]:[40,30,40,30,120])}}catch(e){{}}
setTimeout(function(){{d.remove();f.remove()}},2600)}}
function typeTh(){{var els=[].slice.call(document.querySelectorAll('.th'));var i=0;function next(){{if(i>=els.length)return;var el=els[i++],t=el.getAttribute('data-t')||'',k=0;el.classList.add('typing');
var iv=setInterval(function(){{el.textContent=t.slice(0,++k);if(k>=t.length){{clearInterval(iv);el.classList.remove('typing');setTimeout(next,500)}}}},28)}}next()}}
var typed=0,_tab=tab;tab=function(i){{_tab(i);if(i==4&&!typed){{typed=1;typeTh()}}}};
if(document.getElementById('t4').classList.contains('on')){{typed=1;typeTh()}}
function fxPlay(l,i){{if(i>=l.length)return;fxShow(l[i]);setTimeout(function(){{fxPlay(l,i+1)}},2800)}}
function fxReplay(){{if(FX.length)fxPlay(FX.slice(-3),0)}}
(function(){{var seen=0;try{{seen=+localStorage.getItem('fxSeen')||0}}catch(e){{}}
var last=FX.length?FX[FX.length-1].ts:0;try{{localStorage.setItem('fxSeen',Math.max(seen,last))}}catch(e){{}}
var fresh=seen?FX.filter(function(x){{return x.ts>seen}}).slice(-5):FX.slice(-1);setTimeout(function(){{fxPlay(fresh,0)}},600)}})();
function two(n){{return (n<10?'0':'')+n}}
function sess(){{
var d=new Date(),u=d.getUTCDay(),h=d.getUTCHours()+d.getUTCMinutes()/60;
var o=!((u==6)||(u==0&&h<22)||(u==5&&h>=21)),s=(u>=1&&u<=5&&h>=14.5&&h<21);
var k=document.getElementById('clk');if(k)k.textContent=two(d.getUTCHours())+':'+two(d.getUTCMinutes())+':'+two(d.getUTCSeconds());
var a=document.getElementById('s-or'),b=document.getElementById('s-us');
if(a){{a.textContent=o?'ouvert':'fermé';a.className=o?'o':'c'}}
if(b){{b.textContent=s?'ouvert':'fermé';b.className=s?'o':'c'}}}}
setInterval(sess,1000);sess();
function setLook(v){{document.body.dataset.look=v;try{{localStorage.setItem('look',v)}}catch(e){{}}
var s=document.getElementById('look');if(s)s.value=v}}
(function(){{var v=null;try{{v=localStorage.getItem('look')}}catch(e){{}}setLook(v||'{deflook}')}})();
(function(){{var c=document.getElementById('cnv');if(!c||!window.PTS||!c.getContext)return;
var ctx=c.getContext('2d'),ang=0,dpr=Math.min(2,window.devicePixelRatio||1),W=0,H=0;
function cv(n,al){{var v=getComputedStyle(document.body).getPropertyValue(n).trim();return al?'rgba('+v+','+al+')':'rgb('+v+')'}}
function size(){{W=c.width=c.clientWidth*dpr;H=c.height=c.clientHeight*dpr}}
window.addEventListener('resize',size);size();
function draw(){{
if(document.hidden||!document.getElementById('t0').classList.contains('on')){{return setTimeout(draw,700)}}
if(!W)size();
var s=Math.min(W,H)*.95,ca=Math.cos(ang),sa=Math.sin(ang),pr=[],i,j;
ctx.clearRect(0,0,W,H);
for(i=0;i<PTS.length;i++){{var p=PTS[i],x=p.x*ca-p.z*sa,z=p.x*sa+p.z*ca,d=3.8+z;
pr.push({{X:W/2+x*s/d,Y:H/2+p.y*s/d,d:d,k:p.k}})}}
pr.sort(function(a,b){{return b.d-a.d}});
ctx.lineWidth=Math.max(.5,dpr*.45);ctx.strokeStyle=cv('--a','.16');
var lim=46*dpr*46*dpr;
for(i=0;i<pr.length;i+=3){{for(j=i+1;j<Math.min(i+6,pr.length);j++){{
var dx=pr[i].X-pr[j].X,dy=pr[i].Y-pr[j].Y;
if(dx*dx+dy*dy<lim){{ctx.beginPath();ctx.moveTo(pr[i].X,pr[i].Y);ctx.lineTo(pr[j].X,pr[j].Y);ctx.stroke()}}}}}}
for(i=0;i<pr.length;i++){{var r=Math.max(.9,3.2*dpr/pr[i].d*1.6);
ctx.fillStyle=pr[i].k==2?cv('--b'):pr[i].k==1?cv('--up'):cv('--sf','.5');
ctx.beginPath();ctx.arc(pr[i].X,pr[i].Y,r,0,6.284);ctx.fill()}}
ang+=.0032;requestAnimationFrame(draw)}}
draw()}})();
var LASTMAJ='{iso()}',IDLE=0;
['scroll','touchstart','click','keydown'].forEach(function(ev){{document.addEventListener(ev,function(){{IDLE=0}},{{passive:true}})}});
function majAuto(){{
IDLE++;
if(document.hidden||IDLE<7)return;
fetch(location.pathname+'?v='+Date.now(),{{cache:'no-store'}}).then(function(r){{return r.text()}}).then(function(t){{
var m=t.match(/data-maj="([^"]+)"/);
if(m&&m[1]!==LASTMAJ&&window.scrollY<40){{location.reload()}}
else if(m&&m[1]!==LASTMAJ){{var d=document.getElementById('maj');if(d){{d.textContent='nouveau';d.className='o'}}}}
}}).catch(function(){{}})}}
setInterval(majAuto,10000);
function recharger(){{location.reload()}}
</script></body></html>"""
    rgb = {k: _rgb(theme.get(k)) for k in ("accent", "accent2")}
    if rgb["accent"] or rgb["accent2"]:
        css = "body[data-look=cerveau]{" + "".join(
            f"--{v}:{rgb[k]};" for k, v in (("accent", "a"), ("accent2", "b")) if rgb[k]) + "}"
        page = page.replace("</style>", css + "</style>")
    if theme.get("titre"):
        page = page.replace("<title>MemeBot Pro</title>", f"<title>{e(theme['titre'])}</title>")
    return page


def mem_items(st, m):
    return list(st["markets"][m]["positions"].items())
