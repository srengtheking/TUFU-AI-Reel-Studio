"""Automatic voice cloning (job ``voice_auto_clone``): clean → pick one speaker → transcribe + language → emotion →
style/acoustics → reference → VoxCPM2 preview → validate → saved voice profile (Voice Library preset).

Consent is checked by the API and recorded on the preset. When several voices are found and none clearly dominates,
the job stops with ``needs_speaker`` and lists them; run it again with ``speaker`` set. Heavy models run one at a time:
the cleaner service (Demucs/DeepFilterNet/ECAPA/emotion), Whisper and VoxCPM2 each take the shared heavy lock in turn.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

from ..config import Settings
from ..providers import ProviderError
from . import client, expressive, measure, pipeline

MAIN_SPEAKER_SHARE = 0.70  # below this share of the speech, the intended speaker is unclear: ask
SIMILARITY_REF = 0.25  # SpeechBrain's default ECAPA verification threshold (a reference point, not validated for clones)
PREVIEW_TEXT = {
    "en": "This is a preview of my cloned voice, created with my permission.",
    "km": "នេះជាការសាកល្បងសំឡេងដែលបានចម្លង ដោយមានការអនុញ្ញាតពីម្ចាស់សំឡេង។",
}
MAX_EMOTION_SECONDS = 120.0


def speaker_shares(segs: list[dict]) -> list[dict]:
    by: dict[int, float] = {}
    for s in segs:
        if s.get("speaker") is not None:
            by[s["speaker"]] = by.get(s["speaker"], 0.0) + s["end"] - s["start"]
    total = sum(by.values()) or 1.0
    return sorted(({"speaker": k, "seconds": round(v, 1), "share": round(v / total, 3)} for k, v in by.items()),
                  key=lambda d: -d["seconds"])


def needs_speaker(segs: list[dict], chosen: int | None) -> list[dict] | None:
    """The speakers to choose from when several voices are present and none has MAIN_SPEAKER_SHARE of the speech."""
    if chosen is not None:
        return None
    sh = speaker_shares(segs)
    if len(sh) > 1 and sh[0]["share"] < MAIN_SPEAKER_SHARE:
        return sh
    return None


def speaker_segments(segs: list[dict], speaker: int | None, cap: float = MAX_EMOTION_SECONDS) -> list[dict]:
    """The main (or chosen) speaker's segments of at least 1 s, in time order, up to ``cap`` seconds."""
    if speaker is None and (sh := speaker_shares(segs)):
        speaker = sh[0]["speaker"]
    out, total = [], 0.0
    for s in segs:
        if s["end"] - s["start"] < 1.0 or (speaker is not None and s.get("speaker") not in (None, speaker)):
            continue
        if total >= cap:
            break
        out.append({"start": s["start"], "end": s["end"]})
        total += s["end"] - s["start"]
    return out


def language_of(detected: str | None, forced: str) -> tuple[str, list[str]]:
    """The profile language (km/en only). Thai is refused by the transcriber before this point."""
    notes: list[str] = []
    if forced in ("km", "en"):
        if detected and detected != forced:
            notes.append(f"Whisper heard '{detected}', but you chose '{forced}': your choice is used")
        return forced, notes
    if detected in ("km", "en"):
        return detected, notes
    notes.append(f"Whisper detected '{detected or 'unknown'}', which TUFU does not support for voices: English used for the "
                 "preview (choose the language by hand to change it)")
    return "en", notes


def validate(preview: dict, similarity: float | None) -> dict:
    problems = []
    if preview["duration"] < 0.5:
        problems.append("the preview is empty or too short")
    if preview["speech_seconds"] < 0.3:
        problems.append("the preview contains no measurable speech")
    if preview["peak_db"] is not None and preview["peak_db"] > -0.1:
        problems.append("the preview is clipped")
    sim = None
    if similarity is not None:
        sim = {"cosine": similarity, "reference_threshold": SIMILARITY_REF, "above_reference": similarity >= SIMILARITY_REF,
               "note": "ECAPA cosine between the reference and the preview; the 0.25 line is SpeechBrain's default verification "
                       "threshold, not a validated clone-quality score"}
    return {"ok": not problems, "problems": problems, "speaker_similarity": sim}


def _sub_ctx(ctx, cleaning_id: str):  # type: ignore[no-untyped-def]
    """The cleaning pipeline expects a job context whose params name the cleaning record."""
    return SimpleNamespace(settings=ctx.settings, params={"cleaning_id": cleaning_id}, job=ctx.job, progress=ctx.progress,
                           check=ctx.check)


def run(ctx) -> tuple[list[str], dict]:  # type: ignore[no-untyped-def]
    from ..media.ffmpeg import media_info
    from ..providers import voxcpm
    from ..providers.transcribe import transcribe
    from ..repository import AssetRepo, VoicePresetRepo

    s: Settings = ctx.settings
    p = ctx.params
    t0 = time.time()
    asset = AssetRepo(s).get(p["asset_id"])
    if not asset:
        raise ProviderError("The recording is no longer in the media library")
    timings: dict[str, float] = {}
    log: list[dict] = []

    def done(step: str, t: float, **extra: object) -> None:
        timings[step] = round(time.time() - t, 2)
        log.append({"step": step, "seconds": timings[step]} | extra)

    # 1-7. clean (music, noise, echo report), speech, speakers, reference — the AI Voice Cleaner pipeline
    opts = pipeline.defaults(s)
    if not s.voice_auto_clean_enabled or p.get("clean") is False:
        opts |= {"music": False, "noise": False}
    if p.get("speaker") is not None:
        opts["speaker"] = int(p["speaker"])
    if p.get("segment") or not s.voice_auto_reference_selection:
        if not p.get("segment"):
            raise ProviderError("Automatic reference selection is off (VOICE_AUTO_REFERENCE_SELECTION=false): choose the segment")
        opts["segment"] = [round(float(p["segment"][0]), 2), round(float(p["segment"][1]), 2)]
    row, reused = pipeline.create(s, asset, opts)
    t = time.time()
    if not reused and row["status"] not in ("done", "unsuitable"):
        with ctx.stage(0, 45):
            pipeline.run(_sub_ctx(ctx, row["id"]))
    row = pipeline.get(s, row["id"])
    res = row["result"]  # type: ignore[index]
    done("clean", t, reused=reused, cleaning_id=row["id"])  # type: ignore[index]
    base = {"cleaning_id": row["id"], "asset_id": asset["id"], "timings": timings, "log": log}  # type: ignore[index]
    if row["status"] != "done":  # type: ignore[index]
        return [], base | {"status": "unsuitable", "problems": res.get("problems", [])}
    segs = res["after"]["segments"]
    if not p.get("segment") and (choices := needs_speaker(segs, p.get("speaker"))) is not None:
        return [], base | {"status": "needs_speaker", "speakers": choices,
                           "message": "Several voices were found and none has most of the speech: choose the speaker to clone"}
    wd = pipeline.work_dir(s, row["cache_key"])  # type: ignore[index]
    ref, cleaned = wd / "reference.wav", wd / "cleaned.wav"
    # 8-9. language + transcript of the reference (Whisper; Khmer through the Khmer model when installed)
    ctx.progress(50, "Transcribing the reference and detecting the language")
    t = time.time()
    ref16 = wd / "reference-16k.wav"
    pipeline._ffmpeg(["-y", "-i", ref, "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", ref16])
    forced = p.get("lang") or "auto"
    transcript, detected, tr_notes, tr_model = p.get("ref_text") or "", None, [], None
    if not transcript and (s.voice_auto_transcribe or s.voice_auto_language_detection):
        try:
            tr = transcribe(s, ref16, forced if forced in ("km", "en") else None, check=ctx.check)
            detected, tr_model = tr.get("language"), tr.get("model")
            transcript = " ".join(x["text"] for x in tr.get("segments", []) if x.get("text")).strip()
            tr_notes = tr.get("notes", [])
        except ProviderError as e:
            if "Thai" in str(e):
                raise
            tr_notes = [f"transcription unavailable: {e}"]
    lang, lang_notes = language_of(detected, forced)
    done("transcribe", t, language=lang, detected=detected, model=tr_model)
    # 10-12. emotion, style (acoustics), pitch/speed/voice characteristics — measured on the speaker's own segments
    seg = [{"start": opts["segment"][0], "end": opts["segment"][1]}] if opts.get("segment") else speaker_segments(segs, p.get("speaker"))
    emotion: dict = {"emotion": "unknown", "score": None, "notes": ["emotion detection turned off"], "segments": []}
    acoustics: dict = {}
    style: dict = {"styles": [], "checks": [], "genre_style": "unknown", "method": "not run"}
    from ..heavy import heavy

    with heavy(s, "Voice analysis (emotion, style, pitch)", check=ctx.check, uses="voiceclean"):
        if s.voxcpm_url:
            voxcpm.unload(s)
        if s.voice_auto_emotion_detection and p.get("emotion", True) and seg:
            ctx.progress(58, "Detecting emotion (SpeechBrain IEMOCAP)")
            t = time.time()
            try:
                er = client.call(s, "/emotion", {"path": client.rel(s, cleaned), "segments": seg, "model": s.voice_emotion_model})
                emotion = expressive.summarize_emotion(er, lang)
                emotion["usage"] = {k: er.get(k) for k in ("seconds", "peak_rss_mb", "vram_peak_mb", "device")}
            except ProviderError as e:
                emotion = {"emotion": "unknown", "score": None, "segments": [], "notes": [f"emotion model unavailable: {e}"]}
            done("emotion", t, emotion=emotion["emotion"], score=emotion.get("score"))
        if seg:  # acoustics (pitch, speed, pauses) are measured even when style labels are turned off
            ctx.progress(64, "Measuring pitch, speed, pauses and loudness")
            t = time.time()
            try:
                acoustics = client.call(s, "/analyze", {"path": client.rel(s, cleaned), "segments": seg})
                if s.voice_auto_style_detection and p.get("style", True):
                    style = expressive.styles_of(acoustics)
            except ProviderError as e:
                acoustics = {"error": str(e)}
            done("analyze", t)
        client.unload(s)
    ctx.check()
    # 13-14. preset (the Voice Library profile) + VoxCPM2 preview in the detected language
    delivery = p.get("delivery") or ("preserve" if s.voice_preserve_emotion and s.voice_preserve_style else "auto")
    custom = (p.get("custom_delivery") or "").strip()
    control = expressive.control_for(delivery, emotion.get("emotion", ""), style.get("styles"), custom)
    vstat = voxcpm.status(s)
    rinfo = media_info(ref)
    profile = {
        "kind": "auto-clone", "version": 1, "source_asset_id": asset["id"], "cleaning_id": row["id"],  # type: ignore[index]
        "original_name": asset.get("original_name") or asset["filename"],
        "reference": {"asset_id": res.get("ref_asset_id"), "seconds": round(rinfo.duration or 0, 2), "segments": res.get("selected"),
                      "sample_rate": res.get("model_sample_rate"), "check": res.get("reference_check")},
        "cleaning": {"steps": [{k: x.get(k) for k in ("step", "done", "detail")} for x in res.get("steps", [])],
                     "speakers": res.get("speakers"), "speaker_method": res.get("speaker_method"), "speaker": p.get("speaker"),
                     "snr_before": res["before"].get("snr_db"), "snr_after": res["after"].get("snr_db")},
        "language": lang, "language_detected": detected, "language_notes": lang_notes,
        "transcript": transcript, "transcript_model": tr_model, "transcript_notes": tr_notes,
        "emotion": emotion, "style": style, "acoustics": acoustics,
        "delivery": {"mode": delivery, "custom": custom, "control_text": control},
        "authorization": {"statement": p["consent"], "at": time.time()},
        "model": {"engine": "VoxCPM2", "model_id": voxcpm.MODEL_ID, "versions": {k: vstat.get(k) for k in ("voxcpm", "torch") if vstat.get(k)},
                  "device": vstat.get("device"), "emotion_model": (emotion.get("model_info") or {}).get("name") or emotion.get("model")},
        "generation": {"cfg": s.voxcpm_cfg, "steps": s.voxcpm_steps, "seed": None,
                       "mode": "reference + transcript continuation" if (not control and transcript) else
                               ("reference + control text" if control else "reference only")},
    }
    name = (p.get("name") or f"{Path(profile['original_name']).stem} (auto clone)")[:60]
    preset = VoicePresetRepo(s).add({"name": name, "engine": "voxcpm", "lang": lang, "ref_asset_id": res.get("ref_asset_id") or None,
                                     "ref_text": transcript, "consent": p["consent"], "consent_at": time.time(), "design": "",
                                     "emotion": custom if delivery == "custom" else "", "profile": profile, "delivery": delivery})
    pipeline._save(s, row["id"], preset_id=preset["id"])  # type: ignore[index]
    ctx.progress(72, "Generating a preview with VoxCPM2")
    t = time.time()
    prev = wd / "autoclone-preview.wav"
    preview_text = (p.get("preview_text") or PREVIEW_TEXT[lang]).strip()
    validation: dict = {"ok": False, "problems": ["VoxCPM2 is not configured"], "speaker_similarity": None}
    if s.voxcpm_url:
        try:
            out = voxcpm.synthesize(s, preview_text, lang, prev, emotion=control, ref=ref, ref_text="" if control else transcript,
                                    check=ctx.check)
            done("preview", t, duration=round(out.duration, 2))
            m = measure.inspect(prev)
            sim = None
            ctx.progress(90, "Checking the preview against the reference voice")
            t = time.time()
            with heavy(s, "Voice similarity check", check=ctx.check, uses="voiceclean"):
                voxcpm.unload(s)
                try:
                    sim = client.call(s, "/similarity", {"a": client.rel(s, ref), "b": client.rel(s, prev)})["cosine"]
                except ProviderError as e:
                    log.append({"step": "similarity", "error": str(e)})
                client.unload(s)
            done("similarity", t, cosine=sim)
            validation = validate({"duration": out.duration, "speech_seconds": m["speech_seconds"], "peak_db": m["peak_db"]}, sim)
        except ProviderError as e:
            validation = {"ok": False, "problems": [f"preview failed: {e}"], "speaker_similarity": None}
    profile |= {"preview": {"text": preview_text, "lang": lang, "file": prev.name if prev.is_file() else None},
                "quality": validation, "timings": timings, "created_at": time.time()}
    if prev.is_file():
        from ..assets import ingest_file

        copy = wd / "autoclone-preview-library.wav"
        copy.write_bytes(prev.read_bytes())
        a = ingest_file(copy, s, original_name=f"{name} (preview).wav", source="voxcpm2", license=voxcpm.LICENSE,
                        origin=f"voice-preset:{preset['id']}", tags="voice-preview,ai-generated", expect={"audio"})
        profile["preview"]["asset_id"] = a["id"]
    VoicePresetRepo(s).update(preset["id"], {"profile": profile})
    result = base | {"status": "done", "preset_id": preset["id"], "language": lang, "emotion": emotion.get("emotion"),
                     "styles": style.get("styles"), "delivery": delivery, "validation": validation,
                     "seconds": round(time.time() - t0, 1)}
    (wd / "autoclone.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return [], result
