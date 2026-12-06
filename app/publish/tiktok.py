"""TikTok Content Posting API (official). Verified against developers.tiktok.com on 2026-12-06 except where noted:

* Login Kit web authorize ``www.tiktok.com/v2/auth/authorize/`` (client_key, comma-separated scope, static HTTPS
  redirect_uri registered in the app, state, response_type=code). Token endpoint ``open.tiktokapis.com/v2/oauth/
  token/`` (the docs page could not be fetched during verification: NOT live-tested). Access tokens last 24 h
  per the current docs (older docs: 2 h), refresh tokens 365 days and may rotate on refresh;
* scopes ``user.info.basic``, ``video.publish`` (Direct Post), ``video.upload`` (send to the user's inbox as a draft);
* ``POST /v2/post/publish/creator_info/query/`` must be called before showing the post form (privacy options,
  interaction settings, max duration);
* Direct Post ``POST /v2/post/publish/video/init/`` {post_info: privacy_level, title, disable_comment/duet/stitch,
  is_aigc, brand_content_toggle, brand_organic_toggle; source_info: FILE_UPLOAD video_size, chunk_size,
  total_chunk_count}; inbox draft ``/v2/post/publish/inbox/video/init/`` {source_info}; then PUT the bytes to
  ``upload_url`` with Content-Range; chunks 5-64 MB (final chunk up to 128 MB), files under 5 MB in one chunk;
* status ``POST /v2/post/publish/status/fetch/`` -> PROCESSING_UPLOAD | PROCESSING_DOWNLOAD | SEND_TO_USER_INBOX |
  PUBLISH_COMPLETE | FAILED; cancel is not offered here;
* apps that have not passed TikTok's audit can only post SELF_ONLY (private) content, for at most 5 users/day.
UX rules (enforced in the UI): no default privacy, interaction toggles off by default, preview shown, the music
usage confirmation text, and an AI-generated content disclosure.
"""

from __future__ import annotations

import time
from urllib.parse import urlencode

import httpx

from .. import vault
from .base import TIMEOUT, AccountInfo, Outcome, Platform, PublishContext, PublishError, Tokens, http_error, net_error

API = "https://open.tiktokapis.com/v2"
MB = 1024 * 1024
CHUNK = 10 * MB


def chunk_plan(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count) per the Content Posting API media transfer rules."""
    if size <= 64 * MB:
        return size, 1
    return CHUNK, size // CHUNK  # trailing bytes go into the last chunk (allowed up to 128 MB)


class TikTok(Platform):
    name = "tiktok"
    label = "TikTok"
    docs_url = "https://developers.tiktok.com/doc/content-posting-api-get-started"
    scopes = ["user.info.basic", "video.publish", "video.upload"]
    privacy_options: list[str] = []  # from creator_info

    def config_names(self) -> tuple[str, str, str]:
        return "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"

    def client_values(self) -> tuple[str, str, str]:
        return vault.get(self.s, "TIKTOK_CLIENT_KEY"), vault.get(self.s, "TIKTOK_CLIENT_SECRET"), vault.get(self.s, "TIKTOK_REDIRECT_URI")

    def authorize_url(self, state: str, verifier: str) -> str:
        key, _, redirect = self.client_values()
        return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(
            {"client_key": key, "scope": ",".join(self.scopes), "redirect_uri": redirect, "state": state, "response_type": "code"})

    def _token(self, data: dict) -> tuple[Tokens, dict]:
        key, secret, _ = self.client_values()
        try:
            r = httpx.post(f"{API}/oauth/token/", data={**data, "client_key": key, "client_secret": secret},
                           headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise net_error("TikTok", e) from e
        d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code >= 400 or d.get("error") or "access_token" not in d:
            err = d.get("error_description") or d.get("error") or r.text[:200]
            raise PublishError(f"TikTok OAuth failed: {err}", transient=r.status_code >= 500, reconnect=True)
        now = time.time()
        t = Tokens(d["access_token"], d.get("refresh_token", ""), now + float(d.get("expires_in", 86400)),
                   now + float(d["refresh_expires_in"]) if d.get("refresh_expires_in") else None, d.get("scope", ""))
        return t, d

    def exchange(self, code: str, verifier: str) -> list[AccountInfo]:
        _, _, redirect = self.client_values()
        t, d = self._token({"code": code, "grant_type": "authorization_code", "redirect_uri": redirect})
        name, avatar = d.get("open_id", ""), ""
        try:
            r = httpx.get(f"{API}/user/info/", params={"fields": "open_id,avatar_url,display_name"},
                          headers={"Authorization": f"Bearer {t.access}"}, timeout=TIMEOUT)
            if r.status_code < 400:
                u = (r.json().get("data") or {}).get("user") or {}
                name, avatar = u.get("display_name") or name, u.get("avatar_url", "")
        except httpx.HTTPError:
            pass
        return [AccountInfo(d["open_id"], name or "TikTok user", t, "user", avatar, {"scopes": t.scopes})]

    def refresh(self, refresh_token: str) -> Tokens:
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})[0]

    def _post(self, path: str, token: str, body: dict) -> dict:
        try:
            r = httpx.post(f"{API}/{path}", json=body, timeout=TIMEOUT,
                           headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"})
        except httpx.HTTPError as e:
            raise net_error("TikTok", e) from e
        try:
            d = r.json()
        except ValueError:
            d = {}
        err = d.get("error") or {}
        if r.status_code >= 400 or (err.get("code") not in (None, "", "ok")):
            code = err.get("code", "")
            msg = err.get("message") or r.text[:200]
            transient = r.status_code >= 500 or code in ("rate_limit_exceeded", "internal_error")
            hints = {"spam_risk_too_many_posts": " (daily post cap reached)",
                     "unaudited_client_can_only_post_to_private_accounts": " (unaudited app: set the TikTok account to "
                     "private or choose SELF_ONLY; public posting needs TikTok's audit)",
                     "privacy_level_option_mismatch": " (choose one of the privacy options TikTok returned)",
                     "access_token_invalid": " (reconnect the account)", "scope_not_authorized": " (reconnect and grant the scope)"}
            raise PublishError(f"TikTok {code or r.status_code}: {msg}{hints.get(code, '')}", transient=transient,
                               reconnect=code in ("access_token_invalid", "scope_not_authorized"))
        return d.get("data") or {}

    def creator_info(self, token: str) -> dict:
        return self._post("post/publish/creator_info/query/", token, {})

    def validate(self, info: dict, job: dict) -> list[str]:
        o, probs = job["options"], []
        mode = o.get("tiktok_mode", "direct")
        if mode == "direct":
            ci = o.get("creator_info") or {}
            if not job["privacy"]:
                probs.append("Choose who can view the TikTok post (no default is allowed)")
            elif ci.get("privacy_level_options") and job["privacy"] not in ci["privacy_level_options"]:
                probs.append(f"TikTok privacy must be one of {ci['privacy_level_options']}")
            mx = ci.get("max_video_post_duration_sec")
            if mx and info.get("duration", 0) > mx:
                probs.append(f"This TikTok account can post videos up to {mx}s")
            if not o.get("music_consent"):
                probs.append("Confirm TikTok's Music Usage Confirmation before posting")
        if info.get("duration", 0) < 3:
            probs.append("TikTok videos must be at least 3 seconds")
        return probs

    def publish(self, ctx: PublishContext) -> Outcome:
        o, j = ctx.options, ctx.job
        size = ctx.video.stat().st_size
        st = ctx.state
        if not st.get("publish_id") or (st.get("upload_url_at", 0) < time.time() - 3300 and not st.get("uploaded")):
            chunk, count = chunk_plan(size)
            source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
            if o.get("tiktok_mode", "direct") == "direct":
                ci = o.get("creator_info") or {}
                title = " ".join(x for x in (j["title"], j["hashtags"]) if x).strip()[:2200]
                post = {"privacy_level": j["privacy"], "title": title,
                        "disable_comment": bool(o.get("disable_comment", True) or ci.get("comment_disabled")),
                        "disable_duet": bool(o.get("disable_duet", True) or ci.get("duet_disabled")),
                        "disable_stitch": bool(o.get("disable_stitch", True) or ci.get("stitch_disabled")),
                        "is_aigc": bool(o.get("ai_generated", True)),
                        "brand_content_toggle": bool(o.get("brand_content", False)),
                        "brand_organic_toggle": bool(o.get("brand_organic", False))}
                if isinstance(o.get("cover_timestamp_ms"), int) and o["cover_timestamp_ms"] >= 0:
                    post["video_cover_timestamp_ms"] = o["cover_timestamp_ms"]  # cover = a frame of the video
                d =self._post("post/publish/video/init/", ctx.token, {"post_info": post, "source_info": source})
            else:
                d = self._post("post/publish/inbox/video/init/", ctx.token, {"source_info": source})
            ctx.save_state({"publish_id": d["publish_id"], "upload_url": d["upload_url"], "upload_url_at": time.time(),
                            "chunk": chunk, "count": count, "next_chunk": 0, "uploaded": False})
        st = ctx.state
        chunk, count = st["chunk"], st["count"]
        for i in range(st.get("next_chunk", 0), count):
            ctx.check()
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1
            with ctx.video.open("rb") as f:
                f.seek(start)
                data = f.read(end - start + 1)
            try:
                r = httpx.put(st["upload_url"], content=data, timeout=httpx.Timeout(300.0, connect=10.0),
                              headers={"Content-Type": "video/mp4", "Content-Length": str(len(data)),
                                       "Content-Range": f"bytes {start}-{end}/{size}"})
            except httpx.HTTPError as e:
                raise net_error("TikTok", e) from e
            if r.status_code not in (200, 201, 206):
                raise http_error("TikTok upload", r)
            ctx.save_state({"next_chunk": i + 1})
            ctx.progress(10 + int(75 * (i + 1) / count), f"Uploading to TikTok ({i + 1}/{count})")
        ctx.save_state({"uploaded": True})
        return Outcome("processing", st["publish_id"], "", "Uploaded; TikTok is processing")

    def poll(self, ctx: PublishContext) -> Outcome:
        pid = ctx.job["remote_id"]
        d = self._post("post/publish/status/fetch/", ctx.token, {"publish_id": pid})
        s = d.get("status")
        if s == "FAILED":
            raise PublishError(f"TikTok could not post the video: {d.get('fail_reason', 'failed')}")
        if s == "SEND_TO_USER_INBOX":
            return Outcome("sent_to_inbox", pid, "", "Sent to the TikTok inbox: open TikTok to finish editing and post")
        if s == "PUBLISH_COMPLETE":
            ids = d.get("publicaly_available_post_id") or d.get("publicly_available_post_id") or []
            if ctx.options.get("tiktok_mode", "direct") != "direct":
                return Outcome("published", pid, "", "Posted from the TikTok app")
            user = ctx.account["extra"].get("username", "")
            url = f"https://www.tiktok.com/@{user}/video/{ids[0]}" if ids and user else ""
            note = "" if ids else " (private post: no public URL)"
            return Outcome("published", pid, url, "Posted on TikTok" + note)
        return Outcome("processing", pid, "", f"TikTok status: {s or 'processing'}")
