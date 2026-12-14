"""Abonnés du bot Telegram : n'importe qui peut écrire /start au bot pour
recevoir les pronostics, /stop pour se désabonner, /pronos pour le dernier
message. La liste est gardée dans abonnes/abonnes.json (dépôt privé)."""
from __future__ import annotations

import json
import logging
import os
import time

import requests

from .notify import split_message

log = logging.getLogger(__name__)
API = "https://api.telegram.org/bot{token}/{method}"

WELCOME = ("⚽ <b>Bienvenue sur Penalty Direct !</b>\n"
           "Chaque matin vers 7h45, tu recevras les matchs où un penalty est le plus probable, "
           "avec la cote juste à comparer à celle de ton bookmaker.\n\n"
           "Commandes : /pronos (derniers pronostics) · /stop (se désabonner)\n\n"
           "⚠️ Probabilités statistiques, aucune garantie. Les paris sportifs sont réservés aux majeurs. "
           "Joue avec modération — Joueurs Info Service : 09 74 75 13 13.")
STOPPED = "👋 Tu es désabonné. Envoie /start pour revenir."
HELP = "Commandes : /start (s'abonner) · /pronos (derniers pronostics) · /stop (se désabonner)"


def _call(token, method, session=None, **params):
    """Appel à l'API Telegram, avec nouveaux essais en cas de coupure réseau
    (ne fait jamais planter l'agent)."""
    s = session or requests
    for attempt in range(4):
        try:
            r = s.post(API.format(token=token, method=method), data=params, timeout=30)
        except requests.RequestException as e:
            log.warning("Telegram %s : coupure réseau (%s), nouvel essai dans %d s", method, e, 5 * (attempt + 1))
            time.sleep(5 * (attempt + 1))
            continue
        try:
            return r.json()
        except ValueError:
            return {"ok": False, "description": r.text[:200]}
    log.error("Telegram %s : injoignable après plusieurs essais", method)
    return {"ok": False, "description": "Telegram injoignable"}


def send(token, chat_id, text, session=None) -> bool:
    ok = True
    for part in split_message(text):
        res = _call(token, "sendMessage", session, chat_id=chat_id, text=part, parse_mode="HTML",
                    disable_web_page_preview="true")
        if not res.get("ok"):
            log.warning("Telegram refuse l'envoi à %s : %s", chat_id, res.get("description"))
            ok = False
    return ok


class Subscribers:
    def __init__(self, path: str):
        self.path = path
        self.data = {"offset": 0, "chats": {}}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.data = json.load(fh)
        self.changed = False

    def save(self):
        if not self.changed:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=1, ensure_ascii=False)

    @property
    def chat_ids(self) -> list[str]:
        return list(self.data["chats"].keys())

    def poll(self, token: str, latest_message: str | None = None, session=None) -> dict:
        """Lit les nouveaux messages envoyés au bot et répond aux commandes."""
        stats = {"new": 0, "left": 0}
        res = _call(token, "getUpdates", session, offset=self.data.get("offset", 0) + 1, timeout=0)
        log.info("Telegram getUpdates : ok=%s, %d nouveaux messages%s", res.get("ok"), len(res.get("result") or []),
                 "" if res.get("ok") else f" ({res.get('description')})")
        for upd in res.get("result", []) if res.get("ok") else []:
            self.data["offset"] = max(self.data.get("offset", 0), upd["update_id"])
            self.changed = True
            msg = upd.get("message") or {}
            chat = msg.get("chat") or {}
            if chat.get("type") not in (None, "private"):
                continue
            cid, text = str(chat.get("id")), (msg.get("text") or "").strip().lower()
            name = chat.get("first_name") or chat.get("username") or ""
            if text.startswith("/start"):
                if cid not in self.data["chats"]:
                    self.data["chats"][cid] = {"name": name}
                    stats["new"] += 1
                send(token, cid, WELCOME, session)
                if latest_message:
                    send(token, cid, latest_message, session)
            elif text.startswith("/stop"):
                if self.data["chats"].pop(cid, None) is not None:
                    stats["left"] += 1
                send(token, cid, STOPPED, session)
            elif text.startswith("/pronos"):
                send(token, cid, latest_message or "Pas encore de pronostics aujourd'hui.", session)
            else:
                send(token, cid, HELP, session)
        return stats


def owner_ids() -> list[str]:
    return [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
