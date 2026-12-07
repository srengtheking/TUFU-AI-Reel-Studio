"""Encrypted local storage for API keys and OAuth tokens.

Values are encrypted with Fernet (AES-128-CBC + HMAC-SHA256, from ``cryptography``). The key comes from
``TOKEN_ENCRYPTION_KEY`` or is generated once into ``data/secret.key`` (never served, gitignored with
``data/``). Secrets are never returned by the API: responses only say whether a value is configured and
where it comes from (``env`` / ``ui``).

Precedence for provider keys and OAuth client settings: environment (.env) first, then the value saved in
the UI. A key saved in the UI therefore never overrides one set by the administrator in ``.env``.
"""

from __future__ import annotations

import os
import re
import time
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from .config import Settings
from .db import session
from .providers import ProviderError

# Settings that may be saved from the UI (name -> Settings attribute used for the .env value)
CONFIGURABLE: dict[str, str] = {
    "GEMINI_API_KEY": "gemini_api_key",
    "GEMINI_MODEL": "gemini_model",
    "YOUTUBE_API_KEY": "youtube_api_key",
    "TEXT_PROVIDER": "text_provider",
    "HF_SPACES_ENABLED": "hf_spaces_enabled",
    "HF_TOKEN": "hf_token",
    "KAGGLE_API_TOKEN": "kaggle_api_token",
    "KAGGLE_USERNAME": "kaggle_username",
    "KAGGLE_WEEKLY_GPU_H": "kaggle_weekly_gpu_h",
    "META_APP_ID": "meta_app_id",
    "META_APP_SECRET": "meta_app_secret",
    "META_REDIRECT_URI": "meta_redirect_uri",
    "GOOGLE_CLIENT_ID": "google_client_id",
    "GOOGLE_CLIENT_SECRET": "google_client_secret",
    "GOOGLE_REDIRECT_URI": "google_redirect_uri",
    "TIKTOK_CLIENT_KEY": "tiktok_client_key",
    "TIKTOK_CLIENT_SECRET": "tiktok_client_secret",
    "TIKTOK_REDIRECT_URI": "tiktok_redirect_uri",
    "TELEGRAM_BOT_TOKEN": "telegram_bot_token",
}
# Non-secret values (shown back in the UI); everything else in CONFIGURABLE is write-only
PUBLIC_VALUES = {"GEMINI_MODEL", "TEXT_PROVIDER", "HF_SPACES_ENABLED", "KAGGLE_USERNAME", "KAGGLE_WEEKLY_GPU_H", "META_APP_ID", "META_REDIRECT_URI", "GOOGLE_CLIENT_ID", "GOOGLE_REDIRECT_URI",
                 "TIKTOK_CLIENT_KEY", "TIKTOK_REDIRECT_URI"}


def _key_path(settings: Settings):
    return settings.data_dir / "secret.key"


@lru_cache(maxsize=8)
def _fernet_for(key: bytes) -> Fernet:
    return Fernet(key)


def fernet(settings: Settings) -> Fernet:
    if settings.token_encryption_key:
        try:
            return _fernet_for(settings.token_encryption_key.encode())
        except ValueError as e:
            raise ProviderError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key (32 url-safe base64 bytes)") from e
    p = _key_path(settings)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(Fernet.generate_key())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        try:
            os.link(tmp, p)  # atomic create; another process may win the race
        except FileExistsError:
            pass
        except OSError:
            if not p.exists():
                tmp.replace(p)
        tmp.unlink(missing_ok=True)
    return _fernet_for(p.read_bytes().strip())


def encrypt(settings: Settings, value: str) -> str:
    return fernet(settings).encrypt(value.encode("utf-8")).decode("ascii") if value else ""


def decrypt(settings: Settings, token: str) -> str:
    if not token:
        return ""
    try:
        return fernet(settings).decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as e:
        raise ProviderError(
            "A stored credential cannot be decrypted (the encryption key changed). Reconnect the account "
            "or save the key again."
        ) from e


# ------------------------------------------------------------------ app settings (UI-saved values)
def _get_row(settings: Settings, key: str):
    with session(settings) as c:
        return c.execute("SELECT value, secret FROM app_settings WHERE key=?", (key,)).fetchone()


def set_value(settings: Settings, key: str, value: str, *, secret: bool) -> None:
    stored = encrypt(settings, value) if secret else value
    with session(settings) as c:
        c.execute(
            "INSERT INTO app_settings (key, value, secret, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, secret=excluded.secret, updated_at=excluded.updated_at",
            (key, stored, 1 if secret else 0, time.time()),
        )


def delete_value(settings: Settings, key: str) -> None:
    with session(settings) as c:
        c.execute("DELETE FROM app_settings WHERE key=?", (key,))


def get_value(settings: Settings, key: str, default: str = "") -> str:
    row = _get_row(settings, key)
    if not row:
        return default
    return decrypt(settings, row["value"]) if row["secret"] else row["value"]


def get(settings: Settings, name: str) -> str:
    """Effective value of a configurable setting: .env first, then the UI-saved value."""
    attr = CONFIGURABLE.get(name)
    env = str(getattr(settings, attr, "") or "") if attr else ""
    if env:
        return env
    try:
        return get_value(settings, name)
    except ProviderError:
        return ""


def source(settings: Settings, name: str) -> str:
    """'env', 'ui' or '' (not configured). Never the value itself."""
    attr = CONFIGURABLE.get(name)
    if attr and getattr(settings, attr, ""):
        return "env"
    return "ui" if _get_row(settings, name) else ""


def describe(settings: Settings) -> dict[str, dict]:
    out = {}
    for name in CONFIGURABLE:
        src = source(settings, name)
        item: dict = {"configured": bool(src), "source": src}
        if name in PUBLIC_VALUES and src:
            item["value"] = get(settings, name)
        out[name] = item
    return out


# ------------------------------------------------------------------ redaction
_BOT_TOKEN = re.compile(r"(?<![0-9])\d{5,}:[A-Za-z0-9_-]{30,}")  # Telegram bot token, e.g. in api.telegram.org/bot<token>/
_TOKENISH = re.compile(r"(?i)(access_token|refresh_token|client_secret|api[_-]?key|authorization)([\"'=:\s]+)([^\s\"'&,}]+)")


def redact(settings: Settings, text: str) -> str:
    """Remove configured secret values and token-like query/JSON values from a message before it is stored
    or shown (provider error bodies sometimes echo request parameters)."""
    if not text:
        return text
    for name in CONFIGURABLE:
        if name in PUBLIC_VALUES:
            continue
        v = get(settings, name)
        if v and len(v) >= 6:
            text = text.replace(v, "***")
    text = _BOT_TOKEN.sub("***", text)
    return _TOKENISH.sub(lambda m: f"{m[1]}{m[2]}***", text)
