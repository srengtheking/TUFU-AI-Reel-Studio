"""Connected social accounts: OAuth state, encrypted token storage and refresh. Tokens never leave this module
except as the decrypted value handed to an adapter for one request."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import uuid

from .. import vault
from ..config import Settings
from ..db import immediate, session
from .base import AccountInfo, PublishError, Tokens

STATE_TTL = 15 * 60
REFRESH_MARGIN = 10 * 60


# ------------------------------------------------------------------ OAuth state (CSRF) + PKCE verifier
def new_state(settings: Settings, platform: str) -> tuple[str, str]:
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)[:96]
    with session(settings) as c:
        c.execute("DELETE FROM oauth_states WHERE created_at < ?", (time.time() - STATE_TTL,))
        c.execute("INSERT INTO oauth_states (state, platform, verifier, created_at) VALUES (?, ?, ?, ?)",
                  (state, platform, vault.encrypt(settings, verifier), time.time()))
    return state, verifier


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def consume_state(settings: Settings, platform: str, state: str) -> str:
    """Single use: returns the PKCE verifier, or raises if the state is unknown, expired or for another platform."""
    with session(settings) as c, immediate(c):
        row = c.execute("SELECT * FROM oauth_states WHERE state=?", (state or "",)).fetchone()
        if row:
            c.execute("DELETE FROM oauth_states WHERE state=?", (state,))
    if not row or row["platform"] != platform or time.time() - row["created_at"] > STATE_TTL:
        raise PublishError("The sign-in link is invalid or expired (OAuth state check failed). Start Connect again.")
    return vault.decrypt(settings, row["verifier"])


# ------------------------------------------------------------------ accounts
PUBLIC_COLS = ("id", "platform", "remote_id", "name", "avatar_url", "kind", "parent_id", "token_expires_at",
               "refresh_expires_at", "scopes", "status", "last_error", "last_published_at", "created_at", "updated_at")


def public(row) -> dict:  # type: ignore[no-untyped-def]
    d = {k: row[k] for k in PUBLIC_COLS}
    d["extra"] = json.loads(row["extra"] or "{}")
    d["has_refresh_token"] = bool(row["refresh_enc"])
    d["langs"] = [x for x in (row["langs"] if "langs" in row.keys() else "").split(",") if x]
    return d


LANGS = ("en", "km")


def set_langs(settings: Settings, aid: str, langs: list[str]) -> dict | None:
    """Languages this account posts in (empty = any). Used to pre-select the account for a video's language."""
    clean = [x for x in dict.fromkeys(langs) if x in LANGS]
    with session(settings) as c:
        if not c.execute("UPDATE social_accounts SET langs=?, updated_at=? WHERE id=?", (",".join(clean), time.time(), aid)).rowcount:
            return None
    return get(settings, aid)


def for_language(accs: list[dict], lang: str) -> list[dict]:
    """Accounts set to this language first, then accounts for any language, then the rest (each marked)."""
    def rank(a: dict) -> int:
        return 0 if lang in a.get("langs", []) else 1 if not a.get("langs") else 2
    return [a | {"lang_match": rank(a) == 0, "other_language": rank(a) == 2} for a in sorted(accs, key=rank)]


def save(settings: Settings, platform: str, acc: AccountInfo, parent_id: str | None = None) -> dict:
    t = acc.tokens
    now = time.time()
    with session(settings) as c, immediate(c):
        row = c.execute("SELECT id FROM social_accounts WHERE platform=? AND remote_id=?", (platform, acc.remote_id)).fetchone()
        aid = row["id"] if row else uuid.uuid4().hex
        fields = (acc.name[:200], acc.avatar_url[:1000], acc.kind, parent_id, vault.encrypt(settings, t.access),
                  vault.encrypt(settings, t.refresh), t.expires_at, t.refresh_expires_at, t.scopes[:1000],
                  json.dumps(acc.extra)[:4000], now)
        if row:
            c.execute("UPDATE social_accounts SET name=?, avatar_url=?, kind=?, parent_id=?, token_enc=?, refresh_enc=?, "
                      "token_expires_at=?, refresh_expires_at=?, scopes=?, extra=?, updated_at=?, status='connected', "
                      "last_error='' WHERE id=?", (*fields, aid))
        else:
            c.execute("INSERT INTO social_accounts (name, avatar_url, kind, parent_id, token_enc, refresh_enc, token_expires_at, "
                      "refresh_expires_at, scopes, extra, updated_at, id, platform, remote_id, created_at, status) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'connected')", (*fields, aid, platform, acc.remote_id, now))
        return public(c.execute("SELECT * FROM social_accounts WHERE id=?", (aid,)).fetchone())


def list_accounts(settings: Settings, platform: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM social_accounts", ()
    if platform:
        q, args = q + " WHERE platform=?", (platform,)
    with session(settings) as c:
        return [public(r) for r in c.execute(q + " ORDER BY platform, name", args).fetchall()]


def get(settings: Settings, aid: str) -> dict | None:
    with session(settings) as c:
        r = c.execute("SELECT * FROM social_accounts WHERE id=?", (aid,)).fetchone()
    return public(r) if r else None


def delete(settings: Settings, aid: str) -> bool:
    """Forget the account and its tokens locally (does not revoke the app on the platform)."""
    with session(settings) as c:
        return c.execute("DELETE FROM social_accounts WHERE id=?", (aid,)).rowcount > 0


def mark(settings: Settings, aid: str, *, error: str = "", status: str | None = None, published: bool = False) -> None:
    sets, args = ["updated_at=?", "last_error=?"], [time.time(), vault.redact(settings, error)[:500]]
    if status:
        sets.append("status=?")
        args.append(status)
    if published:
        sets.append("last_published_at=?")
        args.append(time.time())
    with session(settings) as c:
        c.execute(f"UPDATE social_accounts SET {', '.join(sets)} WHERE id=?", (*args, aid))


def token(settings: Settings, aid: str) -> str:
    """A valid access token, refreshed (and the rotated refresh token stored) when near expiry."""
    from . import platform as get_platform

    with session(settings) as c:
        row = c.execute("SELECT * FROM social_accounts WHERE id=?", (aid,)).fetchone()
    if not row:
        raise PublishError("The social account was disconnected")
    if row["status"] == "reconnect":
        raise PublishError(f"{row['name']}: authorisation expired or was revoked; reconnect the account", reconnect=True)
    access = vault.decrypt(settings, row["token_enc"])
    exp = row["token_expires_at"]
    if exp is None or exp - time.time() > REFRESH_MARGIN:
        return access
    refresh = vault.decrypt(settings, row["refresh_enc"])
    if not refresh or (row["refresh_expires_at"] and row["refresh_expires_at"] < time.time()):
        mark(settings, aid, error="Access token expired and cannot be refreshed", status="reconnect")
        raise PublishError(f"{row['name']}: the access token expired; reconnect the account", reconnect=True)
    try:
        t: Tokens = get_platform(settings, row["platform"]).refresh(refresh)
    except PublishError as e:
        if not e.transient:
            mark(settings, aid, error=str(e), status="reconnect")
        raise
    with session(settings) as c:
        c.execute("UPDATE social_accounts SET token_enc=?, refresh_enc=?, token_expires_at=?, refresh_expires_at=COALESCE(?, "
                  "refresh_expires_at), updated_at=?, status='connected', last_error='' WHERE id=?",
                  (vault.encrypt(settings, t.access), vault.encrypt(settings, t.refresh or refresh), t.expires_at,
                   t.refresh_expires_at, time.time(), aid))
    return t.access
