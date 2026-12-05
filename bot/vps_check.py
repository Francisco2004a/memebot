"""Code de sortie 0 si le VPS a donné signe de vie depuis moins de 20 min (data/vps.json)."""
import json
import sys
import time

try:
    with open("data/vps.json", encoding="utf-8") as f:
        sys.exit(0 if time.time() - json.load(f)["ts"] < 1200 else 1)
except (OSError, ValueError, KeyError):
    sys.exit(1)
