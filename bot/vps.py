"""Mode VPS : le bot tourne en continu sur un serveur Windows (ou Linux), 24 h/24.

- passage complet (toutes les stratégies) toutes les 3 min
- entre deux, passages rapides memecoins + lancements pump.fun à la chaîne (~toutes les 5 s) :
  stops réactifs et écoute quasi continue des nouveaux tokens pump.fun
- sauvegarde dans GitHub toutes les 5 min (ou dès qu'un trade a eu lieu) : tableau de bord et
  Telegram restent à jour, et la boucle GitHub s'arrête d'elle-même tant que le VPS donne signe de vie
  (fichier data/vps.json). Si le VPS s'arrête, le gardien GitHub relance la boucle GitHub.
Lancement : python -m bot.vps
"""
import json
import os
import subprocess
import time
import traceback

from . import state
from .main import load_config, run_once, write_outputs
from .state import iso

FULL_EVERY = 180
SAVE_EVERY = 300
HEARTBEAT = "data/vps.json"


def git(*args):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=120)
        if r.returncode:
            print(f"git {' '.join(args)} : {r.stderr.strip()[:300]}", flush=True)
        return r.returncode == 0
    except Exception as e:  # noqa: BLE001
        print(f"git {' '.join(args)} : {e}", flush=True)
        return False


def pull():
    return git("pull", "--rebase", "--autostash", "-X", "theirs", "-q")


def save_to_github():
    with open(HEARTBEAT, "w", encoding="utf-8") as f:
        json.dump({"ts": int(time.time()), "t": iso()}, f)
    git("add", "-A", "data", "docs", "README.md", "equity.svg")
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
        return
    git("commit", "-q", "-m", f"vps: passage {iso()[:16]}Z")
    for _ in range(3):
        if pull() and git("push", "-q"):
            return
        time.sleep(5)


def trade_count(st):
    return len(st["closed_trades"]) + sum(len(m["positions"]) for m in st["markets"].values())


def loop():
    pull()
    cfg = load_config()
    st = state.load(cfg)
    last_full = last_save = 0.0
    k = 0
    print(f"{iso()} MemeBot démarré en mode VPS", flush=True)
    while True:
        try:
            before = trade_count(st)
            now = time.time()
            if now - last_full >= FULL_EVERY:
                st, prices, ok, reason = run_once(cfg, st)
                last_full = now
            else:
                st, prices, ok, reason = run_once(cfg, st, ctx_extra={"only": ["memecoins", "lancements"],
                                                                     "scan": k % 20 == 0})
                k += 1
            state.save(st)
            if now - last_save >= SAVE_EVERY or trade_count(st) != before:
                write_outputs(st, cfg, prices, ok, reason)
                save_to_github()
                last_save = now
                cfg = load_config()      # réglages modifiés sur GitHub pris en compte
                st = state.load(cfg)
        except Exception:  # noqa: BLE001 — le VPS ne doit jamais s'arrêter sur une erreur
            traceback.print_exc()
            time.sleep(10)
        time.sleep(1)


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    loop()
