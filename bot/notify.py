"""Notifications Telegram (gratuites, optionnelles)."""
import os

import requests


def make_notifier(cfg):
    token = os.environ.get("TELEGRAM_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not (cfg.get("telegram", {}).get("actif") and token and chat):
        return lambda msg: None

    def send(msg):
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": msg[:4000]}, timeout=10)
        except requests.RequestException:
            pass  # une notification ratée ne doit jamais bloquer le bot

    return send
