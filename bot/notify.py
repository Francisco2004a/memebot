"""Notifications Telegram (gratuites, optionnelles)."""
import os

import requests


def make_notifier(cfg):
    token = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
    chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not (cfg.get("telegram", {}).get("actif") and token and chat):
        return lambda msg: None

    def send(msg):
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": msg[:4000]}, timeout=10)
        except requests.RequestException:
            pass  # une notification ratée ne doit jamais bloquer le bot

    return send


def test_telegram():
    """Envoie un message de test et retourne un diagnostic lisible."""
    token = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
    chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not token:
        return "TEST TELEGRAM : secret TELEGRAM_TOKEN absent ou vide"
    if not chat:
        return "TEST TELEGRAM : secret TELEGRAM_CHAT_ID absent ou vide"
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": "✅ MemeBot Pro : Telegram est bien connecté !"},
                          timeout=10)
        data = r.json()
    except Exception as e:  # noqa: BLE001
        return f"TEST TELEGRAM : erreur réseau ({e})"
    if data.get("ok"):
        return "TEST TELEGRAM : message envoyé avec succès ✅"
    desc = data.get("description", "")
    if r.status_code in (401, 404):
        return "TEST TELEGRAM : token invalide (recopie le token de BotFather)"
    if "chat not found" in desc:
        return "TEST TELEGRAM : chat introuvable (envoie /start à ton bot, et vérifie ton Id)"
    if "blocked" in desc:
        return "TEST TELEGRAM : tu as bloqué le bot, débloque-le puis /start"
    return f"TEST TELEGRAM : échec ({desc})"
