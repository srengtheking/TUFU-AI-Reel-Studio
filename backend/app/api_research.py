"""HTTP routes for content research, the content planner, readiness checks, monetization/revenue and the content agent."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, Field

from fastapi.responses import Response

from .assistant import money, planner, research
from .config import get_settings
from .providers import ProviderError

router = APIRouter()
ID = r"^[0-9a-f]{32}$"
LANG = r"^(en|km)$"


def _err(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


# ------------------------------------------------------------------ research
class DiscoverIn(BaseModel):
    lang: str = Field(default="km", pattern=LANG)
    include_youtube: bool = False
    region: str = Field(default="KH", pattern=r"^[A-Z]{2}$")


@router.post("/api/research/discover")
def research_discover(b: DiscoverIn) -> dict:
    try:
        return research.discover(get_settings(), b.lang, b.include_youtube, b.region)
    except ProviderError as e:
        raise _err(e) from e


class KeywordIn(DiscoverIn):
    query: str = Field(min_length=2, max_length=100)


@router.post("/api/research/keyword")
def research_keyword(b: KeywordIn) -> dict:
    try:
        return research.keyword(get_settings(), b.query, b.lang, b.include_youtube, b.region)
    except ProviderError as e:
        raise _err(e) from e


class CompetitorIn(BaseModel):
    channel: str = Field(min_length=3, max_length=200)


@router.post("/api/research/competitor")
def research_competitor(b: CompetitorIn) -> dict:
    try:
        return research.competitor(get_settings(), b.channel)
    except ProviderError as e:
        raise _err(e) from e


@router.get("/api/research/gaps")
def research_gaps(lang: str = Query(default="km", pattern=LANG)) -> dict:
    return research.gaps(get_settings(), lang)


@router.get("/api/research/audience")
def research_audience() -> dict:
    return research.audience(get_settings())


@router.get("/api/research/duplicates")
def research_duplicates(topic: str = Query(min_length=2, max_length=300)) -> dict:
    return research.duplicates(get_settings(), topic)


class VerifyIn(BaseModel):
    text: str = Field(min_length=10, max_length=6000)
    lang: str = Field(default="en", pattern=LANG)


@router.post("/api/research/verify")
def research_verify(b: VerifyIn) -> dict:
    try:
        return research.verify(get_settings(), b.text, b.lang)
    except ProviderError as e:
        raise _err(e) from e


@router.get("/api/research/history")
def research_history(kind: str = Query(default="", pattern=r"^(discover|keyword|competitor|verify)?$")) -> list[dict]:
    return research.history(get_settings(), kind)


# ------------------------------------------------------------------ content planner
@router.get("/api/plans")
def plans_list() -> list[dict]:
    return planner.plans(get_settings())


@router.post("/api/plans")
def plans_create(b: planner.PlanIn) -> dict:
    try:
        return planner.create(get_settings(), b)
    except ProviderError as e:
        raise _err(e) from e


@router.get("/api/plans/{pid}")
def plans_get(pid: str = Path(pattern=ID)) -> dict:
    p = planner.get(get_settings(), pid)
    if not p:
        raise HTTPException(404, "Unknown plan")
    return p


@router.delete("/api/plans/{pid}")
def plans_delete(pid: str = Path(pattern=ID)) -> dict:
    if not planner.delete(get_settings(), pid):
        raise HTTPException(404, "Unknown plan")
    return {"deleted": True}


class PrepareIn(BaseModel):
    use_llm: bool = True


@router.post("/api/plan-items/{iid}/prepare")
def plan_item_prepare(b: PrepareIn, iid: str = Path(pattern=ID)) -> dict:
    try:
        return planner.prepare(get_settings(), iid, b.use_llm)
    except ProviderError as e:
        raise _err(e) from e


@router.patch("/api/plan-items/{iid}")
def plan_item_patch(b: planner.ItemPatch, iid: str = Path(pattern=ID)) -> dict:
    try:
        return planner.patch(get_settings(), iid, b)
    except ProviderError as e:
        raise _err(e) from e


@router.post("/api/plan-items/{iid}/reel", status_code=202)
def plan_item_reel(iid: str = Path(pattern=ID)) -> dict:
    try:
        return planner.make_reel(get_settings(), iid)
    except ProviderError as e:
        raise _err(e) from e


# ------------------------------------------------------------------ monetization center and revenue
@router.get("/api/money/center")
def money_center() -> dict:
    return money.center(get_settings())


@router.put("/api/money/metrics")
def money_metrics(b: money.MetricsIn) -> dict:
    try:
        money.set_metrics(get_settings(), b)
    except ProviderError as e:
        raise _err(e) from e
    return money.center(get_settings())


def _filter(start: str, end: str, platform: str, account: str, lang: str, category: str, video_job_id: str) -> money.Filter:
    for d in (start, end):
        if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            raise HTTPException(422, "Dates must be YYYY-MM-DD")
    return money.Filter(start=start, end=end, platform=platform, account=account, lang=lang, category=category, video_job_id=video_job_id)


@router.get("/api/money/entries")
def money_entries(start: str = "", end: str = "", platform: str = "", account: str = "", lang: str = "", category: str = "",
                  video_job_id: str = "") -> list[dict]:
    return money.entries(get_settings(), _filter(start, end, platform, account, lang, category, video_job_id))


@router.post("/api/money/entries", status_code=201)
def money_add(b: money.EntryIn) -> dict:
    return money.add_entry(get_settings(), b)


@router.delete("/api/money/entries/{eid}")
def money_delete(eid: str = Path(pattern=ID)) -> dict:
    if not money.delete_entry(get_settings(), eid):
        raise HTTPException(404, "Unknown entry")
    return {"deleted": True}


@router.get("/api/money/summary")
def money_summary(start: str = "", end: str = "", platform: str = "", account: str = "", lang: str = "", category: str = "",
                  video_job_id: str = "") -> dict:
    return money.summary(get_settings(), _filter(start, end, platform, account, lang, category, video_job_id))


@router.get("/api/money/export.csv")
def money_export(start: str = "", end: str = "", platform: str = "", account: str = "", lang: str = "", category: str = "",
                 video_job_id: str = "") -> Response:
    text = money.export_csv(get_settings(), _filter(start, end, platform, account, lang, category, video_job_id))
    return Response(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="tufu-revenue.csv"'})


class ImportIn(BaseModel):
    text: str = Field(min_length=10, max_length=2_000_000)
    platform: str = Field(pattern=r"^(youtube|facebook|tiktok|other)$")
    status: str = Field(default="reported", pattern=r"^(actual|reported|estimate)$")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    dry_run: bool = True


@router.post("/api/money/import")
def money_import(b: ImportIn) -> dict:
    try:
        return money.import_csv(get_settings(), b.text, b.platform, b.status, b.currency, b.dry_run)
    except ProviderError as e:
        raise _err(e) from e


# ------------------------------------------------------------------ content agent controls
class ModeIn(BaseModel):
    mode: str = Field(pattern=r"^(running|paused|stopped)$")
    reason: str = Field(default="", max_length=300)


@router.get("/api/agent")
def agent_status() -> dict:
    from . import agent

    return agent.status(get_settings())


@router.post("/api/agent/mode")
def agent_mode(b: ModeIn) -> dict:
    from . import agent

    return agent.set_mode(get_settings(), b.mode, b.reason)


@router.post("/api/agent/runs/{rid}/release")
def agent_release(rid: str = Path(pattern=ID)) -> dict:
    from . import agent

    try:
        return agent.release(get_settings(), rid)
    except agent.AgentError as e:
        raise HTTPException(400, str(e)) from e
