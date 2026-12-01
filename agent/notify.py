"""Envoi Telegram (messages découpés sous la limite de 4096 caractères)."""
from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)
LIMIT = 3800


def split_message(text: str, limit: int = LIMIT) -> list[str]:
    parts, cur = [], ""
    for block in text.split("\n\n"):
        candidate = f"{cur}\n\n{block}" if cur else block
        if len(candidate) <= limit:
            cur = candidate
            continue
        if cur:
            parts.append(cur)
        while len(block) > limit:  # bloc géant : coupe par lignes
            cut = block.rfind("\n", 0, limit)
            cut = cut if cut > 0 else limit
            parts.append(block[:cut])
            block = block[cut:].lstrip("\n")
        cur = block
    if cur:
        parts.append(cur)
    return parts


def send_telegram(token: str, chat_id: str, text: str, session=None) -> bool:
    if not token or not chat_id:
        log.info("Telegram non configuré : message affiché ci-dessous seulement.")
        return False
    s = session or requests
    ok = True
    for part in split_message(text):
        r = s.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": part, "parse_mode": "HTML",
                  "disable_web_page_preview": "true"},
            timeout=30,
        )
        if r.status_code != 200:
            log.error("Telegram a refusé le message : %s", r.text[:300])
            ok = False
    return ok


def find_chat_ids(token: str) -> list[tuple[str, str]]:
    r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=30)
    r.raise_for_status()
    out = {}
    for upd in r.json().get("result", []):
        msg = upd.get("message") or upd.get("channel_post") or {}
        chat = msg.get("chat") or {}
        if chat.get("id") is not None:
            out[str(chat["id"])] = chat.get("first_name") or chat.get("title") or ""
    return list(out.items())
