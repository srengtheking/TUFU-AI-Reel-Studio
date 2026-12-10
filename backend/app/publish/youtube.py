"""YouTube Data API v3 (official). Verified against developers.google.com on 2026-12-06:

* OAuth 2.0 web-server flow: ``accounts.google.com/o/oauth2/v2/auth`` (access_type=offline, prompt=consent,
  PKCE S256), token endpoint ``oauth2.googleapis.com/token``; ``http://localhost`` redirect URIs are allowed;
* scope ``youtube.upload`` (+ ``youtube.readonly`` to read the channel name and video statistics);
* resumable upload: POST ``/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status`` with
  X-Upload-Content-Length/Type -> ``Location`` session URI -> PUT bytes; resume with ``Content-Range: bytes */N``
  (308 + Range header = bytes received);
* title <= 100 chars, description <= 5000 bytes, tags <= 500 chars total; privacyStatus private|unlisted|public;
  ``publishAt`` requires privacyStatus=private; ``selfDeclaredMadeForKids``; ``containsSyntheticMedia``;
* default quota allows about 100 uploads/day; ``thumbnails.set`` (50 units) needs a verified channel.
* A Short is decided by YouTube (vertical/square and up to 3 minutes); ``#Shorts`` does not guarantee it.
Videos uploaded by unverified API projects created after 28 July 2020 are restricted to private until the
project passes Google's audit.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from urllib.parse import urlencode

import httpx

from .. import vault
from .accounts import pkce_challenge
from .base import TIMEOUT, AccountInfo, Outcome, Platform, PublishContext, PublishError, Tokens, chunks, http_error, net_error

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
CHUNK = 8 * 1024 * 1024  # multiple of 256 KiB


class YouTube(Platform):
    name = "youtube"
    label = "YouTube"
    docs_url = "https://developers.google.com/youtube/v3/guides/uploading_a_video"
    scopes = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
    privacy_options = ["private", "unlisted", "public"]
    default_privacy = "private"
    https_redirect_required = False  # http://localhost is allowed by Google for testing

    def config_names(self) -> tuple[str, str, str]:
        return "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI"

    def client_values(self) -> tuple[str, str, str]:
        redirect = vault.get(self.s, "GOOGLE_REDIRECT_URI") or f"{self.s.public_base_url.rstrip('/')}/api/publish/oauth/youtube/callback"
        return vault.get(self.s, "GOOGLE_CLIENT_ID"), vault.get(self.s, "GOOGLE_CLIENT_SECRET"), redirect

    def authorize_url(self, state: str, verifier: str) -> str:
        cid, _, redirect = self.client_values()
        return AUTH + "?" + urlencode({
            "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(self.scopes),
            "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state,
            "code_challenge": pkce_challenge(verifier), "code_challenge_method": "S256",
        })

    def _token(self, data: dict) -> Tokens:
        cid, secret, _ = self.client_values()
        try:
            r = httpx.post(TOKEN, data={**data, "client_id": cid, "client_secret": secret}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise net_error("Google", e) from e
        if r.status_code >= 400:
            err = http_error("Google OAuth", r)
            err.reconnect = r.status_code in (400, 401)
            raise err
        d = r.json()
        return Tokens(d["access_token"], d.get("refresh_token", ""), time.time() + float(d.get("expires_in", 3600)),
                      None, d.get("scope", ""))

    def exchange(self, code: str, verifier: str) -> list[AccountInfo]:
        _, _, redirect = self.client_values()
        t = self._token({"code": code, "grant_type": "authorization_code", "redirect_uri": redirect, "code_verifier": verifier})
        try:
            r = httpx.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                          headers={"Authorization": f"Bearer {t.access}"}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise net_error("YouTube", e) from e
        if r.status_code >= 400:
            raise http_error("YouTube", r)
        items = r.json().get("items") or []
        if not items:
            raise PublishError("This Google account has no YouTube channel. Create a channel first, then connect again.")
        out = []
        for ch in items:
            sn = ch.get("snippet") or {}
            thumb = ((sn.get("thumbnails") or {}).get("default") or {}).get("url", "")
            out.append(AccountInfo(ch["id"], sn.get("title") or ch["id"], t, "channel", thumb,
                                   {"custom_url": sn.get("customUrl", "")}))
        return out

    def refresh(self, refresh_token: str) -> Tokens:
        return self._token({"refresh_token": refresh_token, "grant_type": "refresh_token"})

    def validate(self, info: dict, job: dict) -> list[str]:
        probs = []
        if len(job["title"]) > 100:
            probs.append("YouTube titles are limited to 100 characters")
        if len(job["description"].encode()) > 5000:
            probs.append("YouTube descriptions are limited to 5000 bytes")
        if any(c in job["title"] + job["description"] for c in "<>"):
            probs.append("YouTube does not allow < or > in titles and descriptions")
        if job["privacy"] not in self.privacy_options:
            probs.append(f"Choose a YouTube privacy status: {', '.join(self.privacy_options)}")
        return probs

    def _body(self, ctx: PublishContext) -> dict:
        j, o = ctx.job, ctx.options
        tags, total = [], 0
        for tag in [h.lstrip("#") for h in j["hashtags"].split() if h.strip("#")]:
            if total + len(tag) + 1 > 480:
                break
            tags.append(tag)
            total += len(tag) + 1
        status: dict = {"privacyStatus": j["privacy"], "selfDeclaredMadeForKids": bool(o.get("made_for_kids", False)),
                        "containsSyntheticMedia": bool(o.get("ai_generated", True))}
        if j.get("scheduled_at") and j["scheduled_at"] > time.time() + 60:
            status["privacyStatus"] = "private"  # required by the API for publishAt
            status["publishAt"] = datetime.fromtimestamp(j["scheduled_at"], UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        desc = j["description"]
        if j["hashtags"] and j["hashtags"] not in desc:
            desc = f"{desc}\n\n{j['hashtags']}".strip()
        return {"snippet": {"title": j["title"][:100] or "Untitled", "description": desc[:4900], "tags": tags,
                            "categoryId": str(o.get("category_id", "22"))}, "status": status}

    def publish(self, ctx: PublishContext) -> Outcome:
        h = {"Authorization": f"Bearer {ctx.token}"}
        size = ctx.video.stat().st_size
        session_url = ctx.state.get("session_url")
        offset = 0
        try:
            if session_url:  # resume after a crash / network error
                r = httpx.put(session_url, headers={**h, "Content-Range": f"bytes */{size}"}, timeout=TIMEOUT)
                if r.status_code in (200, 201):
                    return self._uploaded(ctx, r.json())
                if r.status_code == 308:
                    rng = r.headers.get("Range", "")
                    offset = int(rng.split("-")[1]) + 1 if "-" in rng else 0
                else:
                    session_url = None  # expired session: start a new one (nothing was published)
            if not session_url:
                r = httpx.post(UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"}, json=self._body(ctx),
                               headers={**h, "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"},
                               timeout=TIMEOUT)
                if r.status_code >= 400:
                    raise http_error("YouTube", r)
                session_url = r.headers["Location"]
                ctx.save_state({"session_url": session_url})
            while offset < size:
                ctx.check()
                data = chunks(ctx.video, offset, CHUNK)
                end = offset + len(data) - 1
                r = httpx.put(session_url, content=data, timeout=httpx.Timeout(300.0, connect=10.0),
                              headers={**h, "Content-Type": "video/mp4", "Content-Range": f"bytes {offset}-{end}/{size}"})
                if r.status_code in (200, 201):
                    return self._uploaded(ctx, r.json())
                if r.status_code != 308:
                    raise http_error("YouTube", r)
                rng = r.headers.get("Range", "")
                offset = int(rng.split("-")[1]) + 1 if "-" in rng else end + 1
                ctx.progress(5 + int(80 * offset / size), f"Uploading to YouTube ({offset * 100 // size}%)")
        except httpx.HTTPError as e:
            raise net_error("YouTube", e) from e
        raise PublishError("YouTube upload ended without a video id", transient=True)

    def _uploaded(self, ctx: PublishContext, video: dict) -> Outcome:
        vid = video["id"]
        ctx.save_state({"video_id": vid, "session_url": None})
        return Outcome("processing", vid, f"https://www.youtube.com/watch?v={vid}", "Uploaded; YouTube is processing")

    def poll(self, ctx: PublishContext) -> Outcome:
        vid = ctx.job["remote_id"]
        try:
            r = httpx.get(f"{API}/videos", params={"part": "status,processingDetails", "id": vid},
                          headers={"Authorization": f"Bearer {ctx.token}"}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise net_error("YouTube", e) from e
        if r.status_code >= 400:
            raise http_error("YouTube", r)
        items = r.json().get("items") or []
        if not items:
            return Outcome("processing", vid, ctx.job["remote_url"], "Waiting for YouTube to list the video")
        st = items[0].get("status") or {}
        up = st.get("uploadStatus")
        if up in ("failed", "rejected", "deleted"):
            why = st.get("failureReason") or st.get("rejectionReason") or up
            raise PublishError(f"YouTube {up} the video: {why}")
        if up != "processed":
            return Outcome("processing", vid, ctx.job["remote_url"], f"YouTube status: {up}")
        thumb = ctx.options.get("thumbnail_path")
        if thumb and not ctx.state.get("thumbnail_done"):
            self._thumbnail(ctx, vid, thumb)
        final = "scheduled" if st.get("publishAt") else "published"
        return Outcome(final, vid, ctx.job["remote_url"], f"YouTube: {st.get('privacyStatus')}"
                       + (f", publishes at {st['publishAt']}" if st.get("publishAt") else ""))

    def _thumbnail(self, ctx: PublishContext, vid: str, path: str) -> None:
        from pathlib import Path

        p = Path(path)
        if not p.exists() or p.stat().st_size > 2 * 1024 * 1024:
            ctx.save_state({"thumbnail_done": True, "thumbnail_note": "thumbnail missing or larger than 2 MB"})
            return
        try:
            r = httpx.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set", params={"videoId": vid},
                           content=p.read_bytes(), headers={"Authorization": f"Bearer {ctx.token}", "Content-Type": "image/jpeg"},
                           timeout=TIMEOUT)
            note = "thumbnail set" if r.status_code < 400 else f"thumbnail not set: {http_error('YouTube', r)}"
        except httpx.HTTPError as e:
            note = f"thumbnail not set ({e.__class__.__name__})"
        ctx.save_state({"thumbnail_done": True, "thumbnail_note": note[:300]})

    def metrics(self, token: str, remote_id: str) -> dict:
        try:
            r = httpx.get(f"{API}/videos", params={"part": "statistics", "id": remote_id},
                          headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise net_error("YouTube", e) from e
        if r.status_code >= 400:
            raise http_error("YouTube", r)
        items = r.json().get("items") or []
        if not items:
            raise PublishError("YouTube did not return statistics for this video")
        st = items[0].get("statistics") or {}
        return {k: int(v) for k, v in st.items() if str(v).isdigit()} | {"source": "YouTube Data API v3 videos.statistics"}
