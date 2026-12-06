"""État persistant du bot (fichier JSON versionné dans le dépôt GitHub)."""
import json
import os
from datetime import datetime, timezone

STATE_PATH = os.path.join("data", "state.json")
MARKETS = ("crypto", "actions", "memecoins", "or", "lancements")
CLOCK = None  # utilisé par le backtest pour simuler le temps


def now_utc():
    return CLOCK or datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_state(cfg):
    capital = float(cfg["capital_depart"])
    st = {
        "version": 1,
        "created": iso(),
        "markets": {},
        "closed_trades": [],
        "equity_history": [],
        "day": {}, "month": {},
        "paused": False, "pause_reason": "",
        "last_eval": {},
        "memes_seen": {},
        "log": [],
        "last_prices": {},
        "last_daily_report": "",
    }
    for m in MARKETS:
        alloc = float(cfg["allocation"][m])
        st["markets"][m] = {"cash": capital * alloc, "start_capital": capital * alloc,
                            "positions": {}, "enabled": True, "disabled_reason": ""}
    return st


def load(cfg, path=STATE_PATH):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
        ensure_markets(st, cfg)
        return st
    return new_state(cfg)


def ensure_markets(st, cfg):
    """Ajoute un marché apparu dans MARKETS à un portefeuille existant.
    Son capital est pris sur le cash du marché qui dépasse le plus sa nouvelle allocation :
    le total ne change pas, aucun argent fictif n'est inventé."""
    capital = float(cfg["capital_depart"])
    for m in MARKETS:
        if m in st["markets"]:
            continue
        target = capital * float(cfg["allocation"].get(m, 0))
        others = [x for x in st["markets"]]
        donor = max(others, key=lambda x: st["markets"][x]["start_capital"]
                    - capital * float(cfg["allocation"].get(x, 0)), default=None)
        amount = min(target, st["markets"][donor]["cash"]) if donor else 0.0
        if donor and amount > 0:
            d = st["markets"][donor]
            d["cash"] -= amount
            d["start_capital"] = max(0.0, d["start_capital"] - amount)
        st["markets"][m] = {"cash": amount, "start_capital": amount,
                            "positions": {}, "enabled": True, "disabled_reason": ""}
        st.setdefault("log", [])
        log(st, f"➕ Nouveau marché « {m} » : {amount:.2f} $ pris sur le cash {donor or '-'}")


def save(st, path=STATE_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    st["equity_history"] = st["equity_history"][-3000:]
    st["log"] = st["log"][-300:]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)  # écriture atomique : jamais d'état à moitié écrit


def fmt_px(v):
    """Prix lisible dans le journal : 0.0000042 plutôt que 4.2e-06."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if v == 0:
        return "0"
    if abs(v) >= 1000:
        return f"{v:,.2f}".replace(",", " ")
    if abs(v) >= 1:
        return f"{v:.4g}"
    import math as _m
    d = min(12, max(2, 4 - int(_m.floor(_m.log10(abs(v))))))
    return f"{v:.{d}f}".rstrip("0").rstrip(".")


def log(st, msg):
    line = f"{iso()} {msg}"
    print(line)
    st["log"].append(line)
