"""Facebook Page Reels via the Graph API (official). Verified against developers.facebook.com on 2026-12-06:

* Login dialog ``facebook.com/{v}/dialog/oauth`` (HTTPS redirect URI, Strict Mode), code -> user token
  (``/oauth/access_token``) -> long-lived user token (``grant_type=fb_exchange_token``) -> Page tokens from
  ``/me/accounts`` (Page tokens obtained from a long-lived user token do not expire);
* permissions ``pages_show_list, pages_read_engagement, pages_manage_posts``; Standard Access works only for
  people with a role on the app, other users need Advanced Access (App Review + Business Verification);
* three-step upload: ``POST /{page-id}/video_reels upload_phase=start`` -> ``POST rupload.facebook.com/
  video-upload/{v}/{video-id}`` (headers Authorization: OAuth <page token>, offset, file_size) ->
  ``upload_phase=finish`` with ``video_state`` PUBLISHED | DRAFT | SCHEDULED (+ ``scheduled_publish_time``,
  10 minutes to 29 days ahead), description, title; status via ``GET /{video-id}?fields=status``;
* Reels: 9:16, at least 540x960, 24-60 fps, 3-90 s, AAC audio; at most 30 API-published Reels per Page per 24 h.
"""

from __future__ import annotations

import time
from urllib.parse import urlencode

import httpx

from .. import vault
from .base import TIMEOUT, AccountInfo, Outcome, Platform, PublishContext, PublishError, Tokens, http_error, net_error


class Facebook(Platform):
    name = "facebook"
    label = "Facebook Page Reels"
    docs_url = "https://developers.facebook.com/docs/video-api/guides/reels-publishing/"
    scopes = ["pages_show_list", "pages_read_engagement", "pages_manage_posts"]
    privacy_options = ["DRAFT", "PUBLISHED"]
    default_privacy = "DRAFT"

    @property
    def graph(self) -> str:
        return f"https://graph.facebook.com/{self.s.meta_graph_version}"

    def config_names(self) -> tuple[str, str, str]:
        return "META_APP_ID", "META_APP_SECRET", "META_REDIRECT_URI"

    def client_values(self) -> tuple[str, str, str]:
        return vault.get(self.s, "META_APP_ID"), vault.get(self.s, "META_APP_SECRET"), vault.get(self.s, "META_REDIRECT_URI")

    def authorize_url(self, state: str, verifier: str) -> str:
        cid, _, redirect = self.client_values()
        return f"https://www.facebook.com/{self.s.meta_graph_version}/dialog/oauth?" + urlencode(
            {"client_id": cid, "redirect_uri": redirect, "state": state, "response_type": "code", "scope": ",".join(self.scopes)})

    def _get(self, path: str, params: dict) -> dict:
        try:
            r = httpx.get(f"{self.graph}/{path.lstrip('/')}", params=params, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise net_error("Facebook", e) from e
        if r.status_code >= 400:
            raise http_error("Facebook", r)
        return r.json()

    def _post(self, path: str, data: dict) -> dict:
        try:
            r = httpx.post(f"{self.graph}/{path.lstrip('/')}", data=data, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            raise net_error("Facebook", e) from e
        if r.status_code >= 400:
            raise http_error("Facebook", r)
        return r.json()

    def exchange(self, code: str, verifier: str) -> list[AccountInfo]:
        cid, secret, redirect = self.client_values()
        short = self._get("oauth/access_token", {"client_id": cid, "client_secret": secret, "redirect_uri": redirect, "code": code})
        long = self._get("oauth/access_token", {"grant_type": "fb_exchange_token", "client_id": cid, "client_secret": secret,
                                                "fb_exchange_token": short["access_token"]})
        pages = self._get("me/accounts", {"fields": "id,name,access_token,picture{url},tasks", "limit": 100,
                                          "access_token": long["access_token"]}).get("data") or []
        out = []
        for p in pages:
            if not p.get("access_token"):
                continue
            tasks = p.get("tasks") or []
            out.append(AccountInfo(p["id"], p.get("name") or p["id"], Tokens(p["access_token"], scopes=",".join(self.scopes)),
                                   "page", ((p.get("picture") or {}).get("data") or {}).get("url", ""), {"tasks": tasks}))
        if not out:
            raise PublishError("No Facebook Pages were shared with the app. Reconnect and select at least one Page you manage.")
        return out

    def validate(self, info: dict, job: dict) -> list[str]:
        probs = []
        w, h, d, fps = info.get("width", 0), info.get("height", 0), info.get("duration", 0), info.get("fps", 30)
        if not w or not h or abs(w / h - 9 / 16) > 0.02:
            probs.append(f"Facebook Reels must be 9:16 (this video is {w}x{h})")
        if w < 540 or h < 960:
            probs.append("Facebook Reels need at least 540x960")
        if not 3 <= d <= 90:
            probs.append(f"Facebook Reels must be 3-90 seconds (this video is {d:.1f}s)")
        if fps and not 23.5 <= fps <= 60.5:
            probs.append(f"Facebook Reels need 24-60 fps (this video is {fps:.0f})")
        if job["privacy"] not in self.privacy_options:
            probs.append("Choose DRAFT or PUBLISHED for Facebook")
        sched = job.get("scheduled_at")
        if sched and sched > time.time() + 29 * 86400:
            probs.append("Facebook can schedule Reels at most 29 days ahead")  # < 10 min ahead: published at that time
        return probs

    def publish(self, ctx: PublishContext) -> Outcome:
        page, tok = ctx.account["remote_id"], ctx.token
        size = ctx.video.stat().st_size
        st = ctx.state
        if not st.get("video_id"):
            d = self._post(f"{page}/video_reels", {"upload_phase": "start", "access_token": tok})
            ctx.save_state({"video_id": d["video_id"], "upload_url": d.get("upload_url", "")})
        vid = ctx.state["video_id"]
        if not ctx.state.get("uploaded"):
            ctx.check()
            ctx.progress(10, "Uploading to Facebook")
            url = ctx.state.get("upload_url") or f"https://rupload.facebook.com/video-upload/{self.s.meta_graph_version}/{vid}"
            try:
                with ctx.video.open("rb") as f:
                    r = httpx.post(url, content=f.read(), timeout=httpx.Timeout(600.0, connect=10.0),
                                   headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)})
            except httpx.HTTPError as e:
                raise net_error("Facebook", e) from e
            if r.status_code >= 400:
                raise http_error("Facebook upload", r)
            ctx.save_state({"uploaded": True})
        if not ctx.state.get("finished"):
            ctx.progress(85, "Finishing the Facebook Reel")
            j = ctx.job
            desc = " ".join(x for x in (j["description"], j["hashtags"]) if x).strip()
            data = {"upload_phase": "finish", "video_id": vid, "access_token": tok, "description": desc[:2200],
                    "title": j["title"][:255]}
            sched = j.get("scheduled_at")
            if sched and sched > time.time() + 600 and j["privacy"] == "PUBLISHED":
                data |= {"video_state": "SCHEDULED", "scheduled_publish_time": str(int(sched))}
            else:
                data["video_state"] = j["privacy"]
            self._post(f"{page}/video_reels", data)
            ctx.save_state({"finished": True})
        return Outcome("processing", vid, f"https://www.facebook.com/reel/{vid}", "Uploaded; Facebook is processing")

    def poll(self, ctx: PublishContext) -> Outcome:
        vid = ctx.job["remote_id"]
        d = self._get(vid, {"fields": "status", "access_token": ctx.token}).get("status") or {}
        vs = d.get("video_status")
        if vs == "error" or (d.get("processing_phase") or {}).get("status") == "error":
            errs = (d.get("processing_phase") or {}).get("errors") or [{}]
            raise PublishError(f"Facebook could not process the Reel: {errs[0].get('message', 'error')}")
        pub = (d.get("publishing_phase") or {}).get("status")
        if vs == "ready" or pub == "complete":
            j = ctx.job
            if j["privacy"] == "DRAFT":
                return Outcome("draft", vid, j["remote_url"], "Saved as a draft on the Page (publish it from Meta Business Suite)")
            sched = j.get("scheduled_at")
            if sched and sched > time.time() and pub != "complete":
                return Outcome("scheduled", vid, j["remote_url"], "Scheduled on Facebook")
            return Outcome("published", vid, j["remote_url"], "Published on the Page")
        return Outcome("processing", vid, ctx.job["remote_url"], f"Facebook status: {vs or 'processing'}")
