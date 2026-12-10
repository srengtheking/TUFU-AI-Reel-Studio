"""Minimal client for the official Telegram Bot API (https://core.telegram.org/bots/api) over HTTPS with httpx.

Uses the project's existing HTTP library instead of a second async framework. The token is part of the URL, so every
error message is passed through ``vault.redact`` and the token never reaches logs, reports or API responses.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx

log = logging.getLogger("tufu.telegram")


class _RedactBotToken(logging.Filter):
    """httpx logs request URLs at INFO; Bot API URLs contain the token. Redact it wherever it would be logged."""

    def filter(self, record: logging.LogRecord) -> bool:
        if "api.telegram.org" in str(record.msg) or any("api.telegram.org" in str(a) for a in (record.args or ())):
            record.msg = _redact(record.getMessage(), "")
            record.args = ()
        return True


for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).addFilter(_RedactBotToken())

API = "https://api.telegram.org"
MAX_UPLOAD = 49 * 1024 * 1024  # Bot API upload limit is 50 MB
CAPTION_MAX = 1024
TEXT_MAX = 4096


class TelegramError(Exception):
    def __init__(self, msg: str, *, transient: bool = False, retry_after: float = 0, conflict: bool = False, unauthorized: bool = False):
        super().__init__(msg)
        self.transient, self.retry_after, self.conflict, self.unauthorized = transient, retry_after, conflict, unauthorized


def _redact(text: str, token: str) -> str:
    import re

    text = text.replace(token, "***") if token else text
    return re.sub(r"\d{5,}:[A-Za-z0-9_-]{30,}", "***", text)


class Client:
    def __init__(self, token: str, timeout: float = 40.0, transport: httpx.BaseTransport | None = None):
        if not token:
            raise TelegramError("No Telegram bot token configured")
        self._token = token
        self._http = httpx.Client(base_url=f"{API}/bot{token}/", timeout=timeout, transport=transport)

    def close(self) -> None:
        self._http.close()

    def call(self, method: str, data: dict | None = None, files: dict | None = None, timeout: float | None = None) -> dict | list | bool:
        payload = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v) for k, v in (data or {}).items() if v is not None}
        try:
            r = self._http.post(method, data=payload if files else None, json=None if files else payload, files=files,
                                timeout=timeout or self._http.timeout)
        except httpx.HTTPError as e:
            raise TelegramError(_redact(f"Network error talking to Telegram: {e.__class__.__name__}", self._token), transient=True) from None
        try:
            body = r.json()
        except ValueError:
            raise TelegramError(f"Telegram returned HTTP {r.status_code}", transient=r.status_code >= 500) from None
        if body.get("ok"):
            return body.get("result")
        desc = _redact(str(body.get("description") or f"HTTP {r.status_code}"), self._token)
        params = body.get("parameters") or {}
        raise TelegramError(f"Telegram: {desc}", transient=r.status_code in (429,) or r.status_code >= 500,
                            retry_after=float(params.get("retry_after") or 0), conflict=r.status_code == 409,
                            unauthorized=r.status_code in (401, 404))

    # convenience wrappers
    def get_me(self) -> dict:
        return self.call("getMe")  # type: ignore[return-value]

    def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict]:
        return self.call("getUpdates", {"offset": offset, "timeout": timeout, "allowed_updates": ["message", "callback_query"]},
                         timeout=timeout + 15)  # type: ignore[return-value]

    def send_message(self, chat_id: str, text: str, keyboard: list | None = None, reply_to: int | None = None) -> dict:
        data = {"chat_id": chat_id, "text": text[:TEXT_MAX], "disable_web_page_preview": True}
        if keyboard:
            data["reply_markup"] = {"inline_keyboard": keyboard}
        if reply_to:
            data["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        return self.call("sendMessage", data)  # type: ignore[return-value]

    def send_video(self, chat_id: str, path: Path, caption: str = "", thumb: Path | None = None, info: dict | None = None) -> dict:
        info = info or {}
        data = {"chat_id": chat_id, "caption": caption[:CAPTION_MAX], "supports_streaming": "true",
                "duration": int(info.get("duration") or 0) or None, "width": info.get("width") or None, "height": info.get("height") or None}
        with path.open("rb") as f:
            files = {"video": (path.name, f, "video/mp4")}
            if thumb and thumb.is_file():
                files["thumbnail"] = (thumb.name, thumb.read_bytes(), "image/jpeg")
            return self.call("sendVideo", data, files=files, timeout=300)  # type: ignore[return-value]

    def send_photo(self, chat_id: str, path: Path, caption: str = "", keyboard: list | None = None) -> dict:
        data = {"chat_id": chat_id, "caption": caption[:CAPTION_MAX]}
        if keyboard:
            data["reply_markup"] = {"inline_keyboard": keyboard}
        with path.open("rb") as f:
            return self.call("sendPhoto", data, files={"photo": (path.name, f, "image/jpeg")}, timeout=120)  # type: ignore[return-value]

    def answer_callback(self, callback_id: str, text: str = "", alert: bool = False) -> None:
        try:
            self.call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:200], "show_alert": alert})
        except TelegramError as e:  # the answer is cosmetic (expired query): never fail the action for it
            log.info("answerCallbackQuery: %s", e)

    def edit_keyboard(self, chat_id: str, message_id: int, keyboard: list | None) -> None:
        try:
            self.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id,
                                                 "reply_markup": {"inline_keyboard": keyboard or []}})
        except TelegramError as e:
            log.info("editMessageReplyMarkup: %s", e)

    def set_commands(self, commands: list[tuple[str, str]], language: str = "") -> None:
        self.call("setMyCommands", {"commands": [{"command": c, "description": d[:256]} for c, d in commands],
                                    "language_code": language or None})
