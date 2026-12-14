"""Swappable notification sender module (Telegram with inline buttons & message tracking)."""

import time
from typing import Protocol
import httpx

from app.config import get_settings
from app.db import get_connection
from app.lifecycle_service import _log_job


def item_action_keyboard(item_id: str) -> dict:
    """Build Telegram inline keyboard with Done, Move, Snooze 1h, and Delete buttons."""
    return {
        "inline_keyboard": [
            [
                {"text": "✓ Done", "callback_data": f"act:done:{item_id}"},
                {"text": "Move", "callback_data": f"act:move:{item_id}"},
                {"text": "Snooze 1h", "callback_data": f"act:snz:{item_id}"},
                {"text": "Delete", "callback_data": f"act:del:{item_id}"},
            ]
        ]
    }


class MessageSender(Protocol):
    """Swappable interface for outbound message channels."""

    channel_name: str

    def send(
        self,
        recipient_id: str,
        text: str,
        reply_markup: dict | None = None,
    ) -> int | bool:
        """Send a message to recipient_id; return Telegram message_id or True on success."""
        ...


class TelegramSender:
    """Telegram Bot API sender with inline keyboards, retries, and message-ID capture."""

    channel_name = "telegram"

    def __init__(self, bot_token: str | None = None):
        self.bot_token = (bot_token or get_settings().telegram_bot_token).strip()

    def _post(self, method: str, payload: dict) -> dict | None:
        if not self.bot_token:
            return None
        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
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
                return resp.json()
            except Exception as exc:
                last_err = str(exc)[:300]
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))

        try:
            user_id = get_settings().owner_user_id
            with get_connection() as conn:
                with conn.cursor() as cur:
                    _log_job(cur, user_id, "telegram_send", "error", f"{method} failed: {last_err}")
                conn.commit()
        except Exception:
            pass
        return None

    def send(
        self,
        recipient_id: str,
        text: str,
        reply_markup: dict | None = None,
    ) -> int | bool:
        if not self.bot_token or not recipient_id:
            return False
        payload: dict = {"chat_id": recipient_id, "text": text[:4000]}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        data = self._post("sendMessage", payload)
        if not data:
            return False
        msg_id = data.get("result", {}).get("message_id")
        return int(msg_id) if msg_id else True

    def answer_callback(self, callback_query_id: str, text: str = "") -> None:
        if callback_query_id:
            self._post(
                "answerCallbackQuery",
                {"callback_query_id": callback_query_id, "text": text[:200]},
            )

    def edit_message(self, chat_id: str, message_id: int, text: str) -> None:
        if chat_id and message_id:
            self._post(
                "editMessageText",
                {"chat_id": chat_id, "message_id": message_id, "text": text[:4000]},
            )


def get_sender() -> MessageSender:
    """Factory returning the active notification sender (swappable for WhatsApp later)."""
    return TelegramSender()
