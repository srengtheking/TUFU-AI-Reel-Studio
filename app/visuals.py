"""Automatic visual selection for storyboard scenes.

Order for ``source="auto"``: stock providers (Pexels / Pixabay with user keys, Openverse keyless) ->
matching items already in the media library -> local procedural template. ``source="ai"`` tries the
optional ComfyUI server first and falls back the same way. Every chosen visual is an asset in the
library with its provenance (``origin``, ``source``, ``license``, ``attribution``), so the user can
see where it came from and replace it like any other scene visual.
"""

from __future__ import annotations

import logging
import time
from math import ceil
from typing import Callable

from .config import Settings
from .media.render import AUTO_MOTIONS
from .providers import ProviderError, aiimage, keywords, stock
from .providers.visual import TEMPLATES
from .repository import AssetRepo
from .schemas import RESOLUTIONS, AutoVisualsOptions, Scene, Storyboard

log = logging.getLogger("tufu.visuals")

AI_STYLE = "vertical composition, natural light, high detail, photographic"
MIN_VIDEO_QUALITY = 0.3  # skip clips that would be upscaled more than ~3x after cropping


AI_TRIES = 3  # seeds per scene for an AI picture: the first one that belongs to the sentence and shows nothing impossible
MAX_LOOKS = 8  # pictures per scene a vision model may look at, over all its searches


def _stock_order(settings: Settings, source: str, kind: str) -> list[str]:
    avail = stock.enabled(settings, kind)
    if source in stock.PROVIDERS:
        return [source] if source in avail else []
    return avail  # pexels, pixabay, openverse / wikimedia (in that order) when enabled


def _kinds(opts: AutoVisualsOptions, index: int) -> list[str]:
    if opts.media == "image":
        return ["image"]
    if opts.media == "video":
        return ["video", "image"]
    # mixed: the hook scene and every other scene try a video clip first
    return ["video", "image"] if index % 2 == 0 else ["image", "video"]


def _try_stock(
    settings: Settings,
    providers: list[str],
    query: str,
    kind: str,
    size: tuple[int, int],
    seconds: float,
    used: set[str],
    tags: str,
    check: Callable[[], None] | None,
    notes: list[str],
    fits: Callable[[dict], dict] | None = None,
    partly: list[tuple[dict, stock.StockItem, dict]] | None = None,
) -> tuple[dict, stock.StockItem] | None:
    """``fits``: looks at a downloaded picture and says whether it belongs to the sentence. "no" tries the next candidate, "partly" is kept
    in ``partly`` as a second choice, "stop" (too many looks for this scene) ends the search."""
    orientation = (
        "portrait"
        if size[1] > size[0]
        else "landscape" if size[0] > size[1] else "square"
    )
    content_query = " ".join(_content_words(query))
    terms = stock.query_terms(content_query)
    required_hits = min(len(terms), max(2, ceil(2 * len(terms) / 3)))
    for q in query_variants(query):
        for prov in providers:
            if kind not in next(
                p["kinds"] for p in stock.status(settings) if p["name"] == prov
            ):
                continue
            try:
                items = stock.search(settings, prov, q, kind, orientation, per_page=12)
            except ProviderError as e:
                notes.append(f"{prov}: {e}")
                continue
            described: list[tuple[int, stock.StockItem]] = []
            unknown: list[stock.StockItem] = []
            for item in stock.rank(items, size, seconds, used, q):
                if item.origin in used:
                    continue
                hits = stock.evidence(item, terms)
                if hits is not None and (hits < required_hits or not stock.title_match(item, content_query)):
                    notes.append(f"{prov}: skipped unrelated result '{item.title[:40]}' for '{query}'")
                    continue
                if kind == "video" and stock.crop_quality(item.width, item.height, size) < MIN_VIDEO_QUALITY:
                    notes.append(f"{prov}: skipped low-resolution clip '{item.title[:40]}' ({item.width}x{item.height})")
                    continue
                if hits is None:
                    unknown.append(item)
                else:
                    described.append((hits, item))
            described.sort(key=lambda candidate: candidate[0], reverse=True)
            candidates = [item for _, item in described] or unknown
            for item in candidates[:4]:
                try:
                    asset = stock.download(settings, item, tags=tags, check=check)
                except ProviderError as e:
                    notes.append(f"{prov} {item.id}: {e}")
                    continue
                if fits:
                    verdict = fits(asset)
                    if verdict["fit"] == "stop":
                        return None
                    if verdict["fit"] == "partly" and partly is not None:
                        used.add(item.origin)
                        partly.append((asset, item, verdict))
                        continue
                    if verdict["fit"] == "no":
                        used.add(item.origin)
                        notes.append(f"{prov}: rejected '{item.title[:40]}': {verdict['why']}")
                        continue
                if q != query:
                    notes.append(f"broadened search to '{q}'")
                return asset, item
    return None


def _content_words(query: str) -> list[str]:
    return [word for word in query.split() if word.lower() not in keywords.WEAK]


def query_variants(query: str) -> list[str]:
    """Search the full query, then broader ones: without generic words (``keywords.WEAK``), shorter
    (trailing words dropped, at least two content words) and the last two words. A single content word is
    searched alone only when it is the scene's only one. Candidates are still validated against the
    original query in ``_try_stock``, so broadening cannot accept e.g. any temple for "siem reap temple"."""
    words = _content_words(query)
    if not words:
        return []
    if len(words) == 1:
        return list(dict.fromkeys([query, words[0]]))
    out = [query]
    out += [" ".join(words[:k]) for k in range(len(words), 1, -1)]
    if len(words) >= 3:
        out.append(" ".join(words[-2:]))
    return list(dict.fromkeys(out))


def clip_start(clip_seconds: float, scene_seconds: float) -> float:
    """Start a long stock clip a little way in (openings are often static or shaky), never past the end."""
    spare = clip_seconds - scene_seconds
    if spare <= 0.5:
        return 0.0
    return round(min(spare * 0.3, 8.0), 2)


def _try_ai(
    settings: Settings,
    scene: Scene,
    query: str,
    aspect: str,
    seed: int,
    progress: Callable[[float], None] | None,
    check: Callable[[], None] | None,
    st: dict | None = None,
    picture: str = "",
) -> dict:
    from .assets import ingest_file

    prompt = scene.visual_prompt.strip() or picture or query
    if not prompt:
        raise ProviderError("No visual prompt for AI generation")
    path, info = aiimage.generate(
        settings, f"{prompt}, {AI_STYLE}", settings.tmp_dir, aspect=aspect, seed=seed,
        progress=progress, check=check, st=st,
    )
    existing = AssetRepo(settings).find_by_origin(info["origin"])
    if existing:
        path.unlink(missing_ok=True)
        return existing
    return ingest_file(
        path,
        settings,
        original_name=f"ai-{info['cache_key'][:12]}.png",
        source=info["source"],
        license=info["license"],
        origin=info["origin"],
        attribution="",
        tags=f"{query} {prompt}"[:300],
        expect={"image"},
    )


def auto_visuals(
    settings: Settings,
    sb: Storyboard,
    opts: AutoVisualsOptions,
    aspect: str = "9:16",
    progress: Callable[[float, str], None] | None = None,
    check: Callable[[], None] | None = None,
) -> tuple[Storyboard, list[dict]]:
    """Fill scene visuals in place (returns a new Storyboard) plus a per-scene report."""
    sb = sb.model_copy(deep=True)
    size = RESOLUTIONS[(aspect, "final")]
    assets = AssetRepo(settings)
    used: set[str] = set()
    for sc in sb.scenes:  # keep visuals the user already chose out of the "used" pool
        if sc.asset_id:
            a = assets.get(sc.asset_id)
            if a and a.get("origin"):
                used.add(a["origin"])
    ai_ready = False
    ai_st: dict = {}
    if opts.source == "ai":
        ai_st = aiimage.status(settings)
        ai_ready = bool(ai_st.get("ready"))
    report: list[dict] = []
    proven: list[tuple[dict, str, str]] = []  # pictures that really show the video's subject: (asset, attribution, source)
    n = len(sb.scenes)
    todo = [sc for sc in sb.scenes if opts.replace_existing or not sc.asset_id]
    planned = (keywords.plan(settings, sb.title, [{"narration": sc.narration} for sc in sb.scenes])
               if todo and opts.translate_keywords and opts.source != "template" else {})
    for i, sc in enumerate(sb.scenes):
        if check:
            check()
        if progress:
            progress(i / n, f"Choosing visual {i + 1}/{n}")
        entry: dict = {"scene": sc.id, "notes": []}
        t_scene = time.monotonic()
        if sc.asset_id and not opts.replace_existing:
            entry.update(source="kept", asset_id=sc.asset_id)
            report.append(entry)
            continue
        query, how = keywords.scene_query(
            settings,
            visual_prompt=sc.visual_prompt,
            narration=sc.narration,
            title=sb.title,
            lang=sb.lang,
            allow_llm=opts.translate_keywords,
        )
        hint = planned["scenes"][i] if planned else {"queries": [], "picture": ""}
        queries = list(dict.fromkeys([*hint["queries"], *([planned["subject"]] if planned and planned["subject"] else [])])) or [query]
        if hint["queries"]:
            query, how = queries[0], "planned for the whole video"
        sc.keywords = query
        entry.update(query=query, keywords_from=how)
        chosen = None
        def look(a: dict, sc: Scene = sc, entry: dict = entry, query: str = query, generated: bool = False) -> dict:
            from .realvideo import visualqc

            if entry.get("looks", 0) >= MAX_LOOKS:
                return {"fit": "stop", "why": ""}
            entry["looks"] = entry.get("looks", 0) + 1
            entry["match"] = visualqc.fits(settings, settings.assets_dir / a["id"] / a["filename"], a["kind"], sc.narration, sb.title, query, generated,
                                           str(a.get("attribution") or "").split(" via ")[0])
            return entry["match"]

        # 1. AI image (explicit choice only), looked at like a stock picture
        if opts.source == "ai":
            if ai_ready:
                second = None
                for attempt in range(AI_TRIES):
                    try:
                        a = _try_ai(
                            settings,
                            sc,
                            query,
                            aspect,
                            seed=1000 + i + 100 * attempt,
                            progress=((lambda f, i=i: progress((i + f) / n, f"Generating AI image {i + 1}/{n}")) if progress else None),
                            check=check,
                            st=ai_st,
                            picture=hint["picture"],
                        )
                    except ProviderError as e:
                        entry["notes"].append(f"AI image: {e}")
                        break
                    verdict = look(a, generated=True)
                    if verdict["fit"] in ("yes", "unchecked", "stop"):
                        chosen = (a, f"ai:{ai_st['backend']}")
                        break
                    if verdict["fit"] == "partly" and not second:
                        second = (a, verdict)
                    elif verdict["fit"] == "no":
                        entry["notes"].append(f"AI image {attempt + 1} rejected: {verdict['why']}")
                if not chosen and second:
                    chosen, entry["match"] = (second[0], f"ai:{ai_st['backend']}"), second[1]
                entry["ai_looks"] = entry.pop("looks", 0)  # the search for a stock picture has its own limit
            else:
                entry["notes"].append(
                    f"AI image generation unavailable ({ai_st.get('reason') or 'not set up'}); used fallback"
                )

        # 2. stock
        if (
            not chosen
            and query
            and opts.source in ("auto", "stock", "ai", *stock.PROVIDERS)
        ):
            partly: list[tuple[dict, stock.StockItem, dict]] = []
            for q, kind in ((q, k) for q in queries for k in _kinds(opts, i)):
                provs = _stock_order(settings, opts.source, kind)
                if not provs:
                    continue
                got = _try_stock(
                    settings,
                    provs,
                    q,
                    kind,
                    size,
                    sc.duration,
                    used,
                    q,
                    check,
                    entry["notes"],
                    look,
                    partly,
                )
                if got:
                    a, item = got
                    chosen = (a, f"stock:{item.provider}")
                    entry["attribution"], entry["found_with"] = item.attribution, q
                    break
            if not chosen and proven and (planned["subject"] in hint["queries"] or not partly):
                # about the video's own subject, or nothing fits: show a confirmed picture of it again, not ruins of another country (2026-12-17)
                a, entry["attribution"], src = proven[0]
                proven.append(proven.pop(0))
                chosen = (a, src)
                entry["notes"].append("no new fitting picture: a confirmed picture of the subject is shown again")
            if not chosen and partly:  # nothing better: same subject area, nothing wrong in it
                a, item, entry["match"] = partly[0]
                chosen = (a, f"stock:{item.provider}")
                entry["attribution"] = item.attribution
            if not chosen and not any(
                stock.enabled(settings, k) for k in ("image", "video")
            ):
                entry["notes"].append(
                    "No stock provider enabled (add a free Pexels/Pixabay key or enable Openverse)"
                )
        # 3. media library match
        if not chosen and query and opts.source != "template":
            in_use = {s.asset_id for s in sb.scenes if s.asset_id}
            for a in assets.search(query.split()):
                if a["id"] not in in_use and a.get("origin", "") not in used - {""}:
                    if str(a.get("origin") or "").split(":")[0] in stock.PROVIDERS and look(a)["fit"] in ("no", "stop"):
                        continue  # found for another video; your own uploads are never sent to the vision model
                    chosen = (a, "library")
                    break
        if chosen:
            a, src = chosen
            sc.asset_id = a["id"]
            sc.visual_source = src
            sc.trim_start = (
                clip_start(float(a.get("duration") or 0), sc.duration) if a.get("kind") == "video" else 0.0
            )
            if a.get("origin"):
                used.add(a["origin"])
            entry.update(source=src, asset_id=a["id"], kind=a["kind"])
        else:
            sc.asset_id = None
            sc.template = (
                sc.template or TEMPLATES[i % (len(TEMPLATES) - 1)]
            )  # skip "brand" in rotation
            sc.visual_source = "template"
            entry.update(source="template", template=sc.template)
        if opts.motion == "auto":
            sc.motion = AUTO_MOTIONS[i % len(AUTO_MOTIONS)]  # type: ignore[assignment]
        if (chosen and entry["source"].startswith("stock:") and planned and entry.get("query") and (entry.get("match") or {}).get("fit") == "yes"
                and set(planned["subject"].lower().split()[:2]) <= set(entry.get("found_with", "").lower().split()) and chosen[0] not in [p[0] for p in proven]):
            proven.append((chosen[0], entry.get("attribution", ""), entry["source"]))
        entry["seconds"] = round(time.monotonic() - t_scene, 1)
        report.append(entry)
    if progress:
        progress(1.0, "Visuals ready")
    return sb, report
