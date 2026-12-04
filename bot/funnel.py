"""Entonnoir de décision des memecoins (Scout → Filter → Analyst → Sniper → Guard) et fil d'activité."""
from .state import iso

KEYS = ("scout", "filter", "analyst", "sniper", "guard", "copy_signals", "wallets")


def count(st, key, n=1):
    f = st.setdefault("funnel", {})
    f[key] = f.get(key, 0) + n


def feed(st, agent, text):
    fl = st.setdefault("funnel_feed", [])
    fl.append({"t": iso(), "agent": agent, "text": text})
    del fl[:-80]


def snapshot(st):
    f = st.get("funnel", {})
    return {k: f.get(k, 0) for k in KEYS}
