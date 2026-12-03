"""État persistant du bot (fichier JSON versionné dans le dépôt GitHub)."""
import json
import os
from datetime import datetime, timezone

STATE_PATH = os.path.join("data", "state.json")
MARKETS = ("crypto", "actions", "memecoins")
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
            return json.load(f)
    return new_state(cfg)


def save(st, path=STATE_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    st["equity_history"] = st["equity_history"][-3000:]
    st["log"] = st["log"][-300:]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)  # écriture atomique : jamais d'état à moitié écrit


def log(st, msg):
    line = f"{iso()} {msg}"
    print(line)
    st["log"].append(line)
