"""Swappable notification sender module (Telegram first, WhatsApp-ready)."""

import time
from typing import Protocol
import httpx

from app.config import get_settings
from app.db import get_connection
from app.lifecycle_service import _log_job


class MessageSender(Protocol):
    """Swappable interface for outbound message channels."""

    channel_name: str

    def send(self, recipient_id: str, text: str) -> bool:
        """Send a message to recipient_id; return True on success."""
        ...


class TelegramSender:
    """Telegram Bot API sender with retry and failure logging."""

    channel_name = "telegram"

    def __init__(self, bot_token: str | None = None):
        self.bot_token = (bot_token or get_settings().telegram_bot_token).strip()

    def send(self, recipient_id: str, text: str) -> bool:
        if not self.bot_token or not recipient_id:
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {"chat_id": recipient_id, "text": text[:4000]}

        last_err = ""
        for attempt in range(3):
            try:
                resp = httpx.post(url, json=payload, timeout=10.0)
                if resp.status_code == 429:
                    retry_after = float(resp.json().get("parameters", {}).get("retry_after", 2))
                    time.sleep(min(retry_after, 5.0))
                    last_err = "Telegram rate limit (429)"
                    continue
                resp.raise_for_status()
                return True
            except Exception as exc:
                last_err = str(exc)[:300]
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))

        try:
            user_id = get_settings().owner_user_id
            with get_connection() as conn:
                with conn.cursor() as cur:
                    _log_job(cur, user_id, "telegram_send", "error", f"Failed after retries: {last_err}")
                conn.commit()
        except Exception:
            pass
        return False


def get_sender() -> MessageSender:
    """Factory returning the active notification sender (swappable for WhatsApp later)."""
    return TelegramSender()
