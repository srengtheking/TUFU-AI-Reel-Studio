"""Automatic visual selection for storyboard scenes.

Order for ``source="auto"``: stock providers (Pexels / Pixabay with user keys, Openverse keyless) ->
matching items already in the media library -> local procedural template. ``source="ai"`` tries the
optional ComfyUI server first and falls back the same way. Every chosen visual is an asset in the
library with its provenance (``origin``, ``source``, ``license``, ``attribution``), so the user can
see where it came from and replace it like any other scene visual.
"""

from __future__ import annotations

import logging
from typing import Callable

from .config import Settings
from .media.render import AUTO_MOTIONS
from .providers import ProviderError, comfyui, keywords, stock
from .providers.visual import TEMPLATES
from .repository import AssetRepo
from .schemas import RESOLUTIONS, AutoVisualsOptions, Scene, Storyboard

log = logging.getLogger("tufu.visuals")

AI_STYLE = "vertical composition, natural light, high detail, photographic"


def _stock_order(settings: Settings, source: str, kind: str) -> list[str]:
    avail = stock.enabled(settings, kind)
    if source in stock.PROVIDERS:
        return [source] if source in avail else []
    return avail  # pexels, pixabay, openverse (in that order) when enabled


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
) -> tuple[dict, stock.StockItem] | None:
    orientation = (
        "portrait"
        if size[1] > size[0]
        else "landscape" if size[0] > size[1] else "square"
    )
    for prov in providers:
        if kind not in next(
            p["kinds"] for p in stock.status(settings) if p["name"] == prov
        ):
            continue
        try:
            items = stock.search(settings, prov, query, kind, orientation, per_page=12)
        except ProviderError as e:
            notes.append(f"{prov}: {e}")
            continue
        for item in stock.rank(items, size, seconds, used, query)[:4]:
            if item.origin in used:
                continue
            if stock.relevance(item, query) == 0:
                # Described, but nothing matches the query (e.g. a cactus for "fruit plate"): a template or
                # library fallback is better than an unrelated photo.
                notes.append(f"{prov}: skipped unrelated result '{item.title[:40]}'")
                continue
            try:
                asset = stock.download(settings, item, tags=tags, check=check)
            except ProviderError as e:
                notes.append(f"{prov} {item.id}: {e}")
                continue
            return asset, item
    return None


def _try_ai(
    settings: Settings,
    scene: Scene,
    query: str,
    aspect: str,
    seed: int,
    progress: Callable[[float], None] | None,
    check: Callable[[], None] | None,
) -> dict:
    from .assets import ingest_file

    prompt = scene.visual_prompt.strip() or query
    if not prompt:
        raise ProviderError("No visual prompt for AI generation")
    gen = {"9:16": (576, 1024), "1:1": (768, 768), "16:9": (1024, 576)}[aspect]
    path, info = comfyui.generate(
        settings,
        f"{prompt}, {AI_STYLE}",
        settings.tmp_dir,
        size=gen,
        seed=seed,
        progress=progress,
        check=check,
    )
    existing = AssetRepo(settings).find_by_origin(f"comfyui:{info['cache_key']}")
    if existing:
        path.unlink(missing_ok=True)
        return existing
    return ingest_file(
        path,
        settings,
        original_name=f"ai-{info['cache_key'][:12]}.png",
        source=f"AI-generated with ComfyUI ({info['checkpoint']}, seed {info['seed']})",
        license=f"AI-generated image; check the licence of model '{info['checkpoint']}'",
        origin=f"comfyui:{info['cache_key']}",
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
    if opts.source == "ai":
        st = comfyui.status(settings)
        ai_ready = bool(st.get("ready"))
    report: list[dict] = []
    n = len(sb.scenes)
    for i, sc in enumerate(sb.scenes):
        if check:
            check()
        if progress:
            progress(i / n, f"Choosing visual {i + 1}/{n}")
        entry: dict = {"scene": sc.id, "notes": []}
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
        sc.keywords = query
        entry.update(query=query, keywords_from=how)
        chosen = None
        # 1. AI image (explicit choice only)
        if opts.source == "ai":
            if ai_ready:
                try:
                    a = _try_ai(
                        settings,
                        sc,
                        query,
                        aspect,
                        seed=1000 + i,
                        progress=(
                            (
                                lambda f, i=i: progress(
                                    (i + f) / n, f"Generating AI image {i + 1}/{n}"
                                )
                            )
                            if progress
                            else None
                        ),
                        check=check,
                    )
                    chosen = (a, "ai:comfyui")
                except ProviderError as e:
                    entry["notes"].append(f"AI image: {e}")
            else:
                entry["notes"].append(
                    "AI image generation unavailable (ComfyUI not ready); used fallback"
                )
        # 2. stock
        if (
            not chosen
            and query
            and opts.source in ("auto", "stock", "ai", *stock.PROVIDERS)
        ):
            for kind in _kinds(opts, i):
                provs = _stock_order(settings, opts.source, kind)
                if not provs:
                    continue
                got = _try_stock(
                    settings,
                    provs,
                    query,
                    kind,
                    size,
                    sc.duration,
                    used,
                    query,
                    check,
                    entry["notes"],
                )
                if got:
                    a, item = got
                    chosen = (a, f"stock:{item.provider}")
                    entry["attribution"] = item.attribution
                    break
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
                    chosen = (a, "library")
                    break
        if chosen:
            a, src = chosen
            sc.asset_id = a["id"]
            sc.visual_source = src
            sc.trim_start = 0.0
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
        report.append(entry)
    if progress:
        progress(1.0, "Visuals ready")
    return sb, report
