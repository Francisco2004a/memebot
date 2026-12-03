"""Graphiques professionnels (PNG) pour Telegram et le dépôt : thème sombre, lisibles sur téléphone."""
import io
from datetime import datetime, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from .indicators import ema  # noqa: E402

BG = "#0d1117"
PANEL = "#161b22"
GRID = "#30363d"
TEXT = "#e6edf3"
MUTED = "#8b949e"
GREEN = "#2ea043"
RED = "#f85149"
BLUE = "#58a6ff"
ORANGE = "#d29922"
PURPLE = "#a371f7"
MARKET_COLORS = {"crypto": ORANGE, "actions": BLUE, "memecoins": PURPLE}
MARKET_LABELS = {"crypto": "Cryptos", "actions": "Actions", "memecoins": "Memecoins"}


def _style(ax):
    ax.set_facecolor(PANEL)
    for s in ax.spines.values():
        s.set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.grid(color=GRID, linewidth=0.6, alpha=0.7)
    ax.yaxis.label.set_color(MUTED)


def _fig(w=8, h=4.5, rows=1, ratios=None):
    fig, axes = plt.subplots(rows, 1, figsize=(w, h), facecolor=BG,
                             gridspec_kw={"height_ratios": ratios} if ratios else None)
    axes = axes if rows > 1 else [axes]
    for ax in axes:
        _style(ax)
    return fig, axes


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, facecolor=BG, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _footer(fig, text="MemeBot Pro · argent fictif"):
    fig.text(0.99, 0.005, text, color=MUTED, fontsize=7, ha="right", va="bottom")


def _dt(t):
    return datetime.fromtimestamp(t, timezone.utc)


def _candles(ax, candles):
    """Bougies japonaises avec axe temporel."""
    if not candles:
        return
    width = (candles[1]["t"] - candles[0]["t"]) / 86400 * 0.7 if len(candles) > 1 else 0.02
    for c in candles:
        x = mdates.date2num(_dt(c["t"]))
        color = GREEN if c["c"] >= c["o"] else RED
        ax.vlines(x, c["l"], c["h"], color=color, linewidth=0.8)
        lo, hi = sorted((c["o"], c["c"]))
        ax.add_patch(Rectangle((x - width / 2, lo), width, max(hi - lo, (c["h"] - c["l"]) * 0.01 or 1e-12),
                               facecolor=color, edgecolor=color, linewidth=0.5))
    ax.xaxis_date()
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
    ax.set_xlim(mdates.date2num(_dt(candles[0]["t"])) - width,
                mdates.date2num(_dt(candles[-1]["t"])) + width * 3)


def trade_chart(kind, label, candles, entry=None, stop=None, exit_price=None, timeframe="", pnl=None):
    """Graphique d'un trade : bougies, EMA20/50, prix d'entrée, stop, sortie."""
    candles = candles[-90:]
    fig, (ax,) = _fig(8, 4.6)
    _candles(ax, candles)
    closes = [c["c"] for c in candles]
    xs = [mdates.date2num(_dt(c["t"])) for c in candles]
    for period, color in ((20, BLUE), (50, ORANGE)):
        e = ema(closes, period)
        pts = [(x, v) for x, v in zip(xs, e) if v is not None]
        if pts:
            ax.plot([p[0] for p in pts], [p[1] for p in pts], color=color, linewidth=1.2, label=f"EMA{period}")
    if entry:
        ax.axhline(entry, color=TEXT, linestyle="--", linewidth=1, label=f"Entrée {entry:.6g}")
    if stop:
        ax.axhline(stop, color=RED, linestyle=":", linewidth=1.2, label=f"Stop {stop:.6g}")
    if exit_price:
        ax.axhline(exit_price, color=GREEN if (pnl or 0) >= 0 else RED, linestyle="-", linewidth=1.2,
                   label=f"Sortie {exit_price:.6g}")
    title_color = GREEN if kind == "ACHAT" or (pnl or 0) >= 0 else RED
    title = f"{kind}  {label}"
    if pnl is not None:
        title += f"   {pnl:+.2f} $"
    ax.set_title(title, color=title_color, fontsize=14, fontweight="bold", loc="left")
    if timeframe:
        ax.set_title(timeframe, color=MUTED, fontsize=10, loc="right")
    leg = ax.legend(loc="upper left", fontsize=8, facecolor=PANEL, edgecolor=GRID, labelcolor=TEXT)
    leg.get_frame().set_alpha(0.9)
    _footer(fig)
    return _png(fig)


def equity_chart(history, start_capital, title="Capital total", days=None):
    """Courbe du capital total + répartition par marché."""
    pts = history
    if days and pts:
        cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
        pts = [e for e in pts if _parse(e["t"]).timestamp() >= cutoff] or pts[-2:]
    fig, (ax1, ax2) = _fig(8, 6, rows=2, ratios=[2.2, 1])
    if len(pts) < 2:
        ax1.text(0.5, 0.5, "Pas encore assez de données", color=MUTED, ha="center", va="center",
                 transform=ax1.transAxes)
        _footer(fig)
        return _png(fig)
    ts = [_parse(e["t"]) for e in pts]
    tot = [e["total"] for e in pts]
    up = tot[-1] >= start_capital
    color = GREEN if up else RED
    ax1.plot(ts, tot, color=color, linewidth=2)
    ax1.fill_between(ts, tot, start_capital, where=[v >= start_capital for v in tot], color=GREEN, alpha=0.15)
    ax1.fill_between(ts, tot, start_capital, where=[v < start_capital for v in tot], color=RED, alpha=0.15)
    ax1.axhline(start_capital, color=MUTED, linestyle="--", linewidth=0.8)
    perf = (tot[-1] / start_capital - 1) * 100
    ax1.set_title(f"{title}   {tot[-1]:.2f} $  ({perf:+.2f} %)", color=TEXT, fontsize=13,
                  fontweight="bold", loc="left")
    for m, col in MARKET_COLORS.items():
        vals = [e.get(m) for e in pts]
        if None in vals or not vals[0]:
            continue
        base = vals[0]
        ax2.plot(ts, [(v / base - 1) * 100 for v in vals], color=col, linewidth=1.5, label=MARKET_LABELS[m])
    ax2.axhline(0, color=MUTED, linewidth=0.8)
    ax2.set_ylabel("% par marché")
    ax2.legend(loc="upper left", fontsize=8, facecolor=PANEL, edgecolor=GRID, labelcolor=TEXT, ncol=3)
    span_days = (ts[-1] - ts[0]).total_seconds() / 86400
    fmt = "%d/%m %Hh" if span_days < 3 else "%d/%m"
    for ax in (ax1, ax2):
        ax.xaxis.set_major_formatter(mdates.DateFormatter(fmt))
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=6))
    _footer(fig)
    fig.tight_layout()
    return _png(fig)


def monthly_bars(monthly, title="Résultat par mois"):
    """Barres vertes/rouges des résultats mensuels (liste de (mois, rendement))."""
    fig, (ax,) = _fig(8, 3.6)
    if not monthly:
        ax.text(0.5, 0.5, "Pas encore de mois complet", color=MUTED, ha="center", va="center",
                transform=ax.transAxes)
        return _png(fig)
    labels = [k[2:] for k, _ in monthly]
    vals = [r * 100 for _, r in monthly]
    ax.bar(range(len(vals)), vals, color=[GREEN if v > 0 else (RED if v < 0 else MUTED) for v in vals])
    ax.axhline(0, color=MUTED, linewidth=0.8)
    step = max(1, len(labels) // 12)
    ax.set_xticks(range(0, len(labels), step))
    ax.set_xticklabels(labels[::step], rotation=45, ha="right")
    ax.set_ylabel("%")
    pos = sum(1 for v in vals if v > 0)
    ax.set_title(f"{title}   {pos}/{len(vals)} mois positifs", color=TEXT, fontsize=12,
                 fontweight="bold", loc="left")
    _footer(fig)
    return _png(fig)


def backtest_chart(curves, title="Backtest"):
    """curves = {label: (list[(datetime, valeur)], couleur)} normalisées en % depuis le départ."""
    fig, (ax,) = _fig(8, 4.6)
    for label, (curve, color) in curves.items():
        if len(curve) < 2:
            continue
        base = curve[0][1]
        ax.plot([t for t, _ in curve], [(v / base - 1) * 100 for _, v in curve], color=color,
                linewidth=1.8 if "Bot" in label else 1.2, linestyle="-" if "Bot" in label else "--",
                label=f"{label} ({(curve[-1][1] / base - 1) * 100:+.0f} %)")
    ax.axhline(0, color=MUTED, linewidth=0.8)
    ax.set_ylabel("% depuis le départ")
    ax.set_title(title, color=TEXT, fontsize=13, fontweight="bold", loc="left")
    ax.legend(loc="upper left", fontsize=9, facecolor=PANEL, edgecolor=GRID, labelcolor=TEXT)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%y"))
    _footer(fig, "MemeBot Pro · backtest frais inclus")
    return _png(fig)


def _parse(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
