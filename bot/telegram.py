"""Telegram professionnel : alertes avec graphiques, rapports, commandes.

Secrets GitHub nécessaires : TELEGRAM_TOKEN, TELEGRAM_CHAT_ID.
Les commandes sont lues à chaque passage du bot (toutes les ~15 min) : la réponse
arrive donc au passage suivant, pas instantanément.
"""
import html
import json
import os

import requests

API = "https://api.telegram.org/bot{token}/{method}"

COMMANDS = [
    ("statut", "Résumé : capital, résultat du jour et du mois"),
    ("positions", "Positions ouvertes avec leur P&L"),
    ("graph", "Graphique du capital"),
    ("rapport", "Rapport complet avec graphiques"),
    ("backtest", "Derniers résultats du backtest"),
    ("pause", "Bloquer les nouveaux achats (les ventes continuent)"),
    ("reprendre", "Relancer le bot après une pause"),
    ("aide", "Liste des commandes"),
]


def esc(x):
    return html.escape(str(x), quote=False)


class Telegram:
    def __init__(self, cfg):
        self.token = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
        self.chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
        self.enabled = bool(cfg.get("telegram", {}).get("actif", True) and self.token and self.chat)

    def _call(self, method, data=None, files=None, timeout=20):
        if not self.enabled:
            return None
        try:
            r = requests.post(API.format(token=self.token, method=method), data=data, files=files,
                              timeout=timeout)
            out = r.json()
            if not out.get("ok"):
                print(f"Telegram {method}: {out.get('description')}")
            return out
        except Exception as e:  # noqa: BLE001 — une notification ratée ne bloque jamais le bot
            print(f"Telegram {method}: {e}")
            return None

    def send(self, text):
        return self._call("sendMessage", {"chat_id": self.chat, "text": text[:4096], "parse_mode": "HTML",
                                          "disable_web_page_preview": "true"})

    def photo(self, png, caption=""):
        return self._call("sendPhoto", {"chat_id": self.chat, "caption": caption[:1024], "parse_mode": "HTML"},
                          files={"photo": ("chart.png", png, "image/png")})

    def album(self, pngs, caption=""):
        """Plusieurs images en un seul message (légende sur la première)."""
        if len(pngs) == 1:
            return self.photo(pngs[0], caption)
        media, files = [], {}
        for i, png in enumerate(pngs):
            item = {"type": "photo", "media": f"attach://p{i}"}
            if i == 0 and caption:
                item.update(caption=caption[:1024], parse_mode="HTML")
            media.append(item)
            files[f"p{i}"] = (f"p{i}.png", png, "image/png")
        return self._call("sendMediaGroup", {"chat_id": self.chat, "media": json.dumps(media)}, files=files)

    def updates(self, offset):
        out = self._call("getUpdates", {"offset": offset, "timeout": 0, "allowed_updates": '["message"]'})
        return (out or {}).get("result", []) if out else []

    def set_commands(self):
        cmds = [{"command": c, "description": d} for c, d in COMMANDS]
        return self._call("setMyCommands", {"commands": json.dumps(cmds)})


def make_notifier(cfg):
    """Compatibilité : fonction simple qui envoie un texte."""
    tg = Telegram(cfg)
    return lambda msg: tg.send(esc(msg)) if tg.enabled else None
