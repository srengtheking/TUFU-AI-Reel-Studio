"""Audio quality control for a mixed scene, and the automatic repairs (at most MAX_ATTEMPTS rounds).

Checks (measured on the stems and the mix): missing dialogue, background too loud under speech, clipping, distorted
voice (clipped samples / very low crest factor in a line), unexpected silence, sound effects outside the scene or on top
of a voice, dialogue timing (overlap, past the picture), voice identity (ECAPA similarity to the saved voice's reference,
when the voice cleaner service runs) and audio/picture length.
"""

from __future__ import annotations

import copy

import numpy as np

from . import mixer

MAX_ATTEMPTS = 3
MIN_DIALOGUE_DB = -45.0  # a line quieter than this in its own window is missing
MIN_VOICE_OVER_BED_DB = 10.0  # speech must stay ≥10 dB above everything else while it plays
MAX_SILENCE_S = 2.0
SILENCE_DB = -60.0
MIN_CREST_DB = 6.0
MIN_SIMILARITY = 0.25  # SpeechBrain's default ECAPA verification threshold (reference point)
SYNC_TOLERANCE_S = 0.05


def check(plan: dict, stems: dict[str, np.ndarray], mix: np.ndarray, timeline_seconds: float | None,
          similarity: dict[int, float | None] | None = None) -> list[dict]:
    issues: list[dict] = []
    sr = mixer.SR
    dur = len(mix) / sr
    voice = stems["dialogue"] + stems["narration"]
    tr = plan["tracks"]
    beds = np.zeros_like(mix)
    act = mixer.voice_activity(voice)
    for t in ("music", "ambience", "sfx", "foley"):
        v = tr.get(t) or {}
        if v.get("mute"):
            continue
        d = float((plan.get("duck_db") or {}).get(t, 0.0))
        beds += stems[t] * mixer.gain(float(v.get("gain_db", 0))) * (10 ** (d * act / 20))[:, None]
    for d in plan["dialogue"]:
        a, b = d["start"], d["end"]
        if tr.get(d["track"], {}).get("mute"):
            continue
        lvl = mixer.rms_db(voice, a, b)
        if lvl < MIN_DIALOGUE_DB:
            issues.append({"type": "missing_dialogue", "line": d["i"], "detail": f"line {d['i'] + 1} is only {lvl} dB"})
            continue
        vg = mixer.gain(float(tr.get(d["track"], {}).get("gain_db", 0)))
        ratio = round(lvl + mixer.db(vg) - mixer.rms_db(beds, a, b), 1)
        if ratio < MIN_VOICE_OVER_BED_DB:
            issues.append({"type": "background_too_loud", "line": d["i"], "ratio": ratio, "detail": f"line {d['i'] + 1}: voice only {ratio} dB above the background"})
        seg = voice[int(a * sr): int(b * sr)].mean(axis=1)
        if seg.size:
            peak, rms = float(np.abs(seg).max()), float(np.sqrt(np.mean(seg**2)) + 1e-12)
            crest = mixer.db(peak / rms)
            if int(np.sum(np.abs(seg) >= 0.99)) > 20 or crest < MIN_CREST_DB:
                issues.append({"type": "distorted_voice", "line": d["i"], "detail": f"line {d['i'] + 1}: crest {crest:.1f} dB, possible distortion"})
        if similarity and similarity.get(d["i"]) is not None and similarity[d["i"]] < MIN_SIMILARITY:  # type: ignore[operator]
            issues.append({"type": "voice_identity", "line": d["i"], "detail": f"line {d['i'] + 1}: similarity {similarity[d['i']]} to the saved voice"})
    for x, y in zip(plan["dialogue"], plan["dialogue"][1:]):
        if y["start"] < x["end"] - 0.01:
            issues.append({"type": "timing", "line": y["i"], "detail": f"line {y['i'] + 1} overlaps line {x['i'] + 1}"})
    if plan["dialogue"] and plan["dialogue"][-1]["end"] > dur + 0.01:
        issues.append({"type": "timing", "line": plan["dialogue"][-1]["i"], "detail": "dialogue runs past the end of the scene"})
    m = mixer.measure(mix)
    if m["clipped"] > 0 or m["peak_db"] > mixer.CEILING_DB + 0.05:
        issues.append({"type": "clipping", "detail": f"peak {m['peak_db']} dBFS, {m['clipped']} clipped samples"})
    hop = sr // 10
    mono = mix.mean(axis=1)
    frames = len(mono) // hop
    if frames:
        lv = 20 * np.log10(np.sqrt(np.mean(mono[: frames * hop].reshape(frames, hop) ** 2, axis=1)) + 1e-9)
        run = best = 0
        for v in lv:
            run = run + 1 if v < SILENCE_DB else 0
            best = max(best, run)
        if best * 0.1 > MAX_SILENCE_S:
            issues.append({"type": "silence", "detail": f"{best * 0.1:.1f} s of silence"})
    windows = [(d["start"], d["end"]) for d in plan["dialogue"]]
    for e in plan.get("events") or []:
        if e.get("mute"):
            continue
        if e["start"] >= dur:
            issues.append({"type": "sfx_outside", "event": e["id"], "detail": f"{e['kind']} starts after the scene ends"})
        elif e["kind"] in ("thunder", "explosion", "sting", "dog", "sword", "impact") and any(a - 0.1 < e["start"] < b for a, b in windows):
            issues.append({"type": "sfx_on_voice", "event": e["id"], "detail": f"loud {e['kind']} at {e['start']} s covers a line"})
    if timeline_seconds is not None and timeline_seconds - dur > SYNC_TOLERANCE_S:  # dur = the picture, which may go on after the last line
        issues.append({"type": "av_sync", "detail": f"dialogue timeline {timeline_seconds:.2f} s vs picture {dur:.2f} s: re-render the scene"})
    return issues


def repair(plan: dict, issues: list[dict]) -> tuple[dict, list[str], set[int]]:
    """A new plan with fixes for supported problems; returns (plan, actions, lines to synthesise again)."""
    p = copy.deepcopy(plan)
    actions: list[str] = []
    regen: set[int] = set()
    kinds = {i["type"] for i in issues}
    if "background_too_loud" in kinds:
        worst = min(float(i.get("ratio", MIN_VOICE_OVER_BED_DB - 2)) for i in issues if i["type"] == "background_too_loud")
        need = min(18.0, max(4.0, MIN_VOICE_OVER_BED_DB - worst + 2))  # enough to clear the target in one step
        for t in ("music", "ambience"):
            p["tracks"][t]["gain_db"] = round(p["tracks"][t]["gain_db"] - need, 1)
            p["duck_db"][t] = round(p["duck_db"].get(t, 0.0) - 3.0, 1)
        for t in ("sfx", "foley"):
            p["tracks"][t]["gain_db"] = round(p["tracks"][t]["gain_db"] - need / 2, 1)
            p["duck_db"][t] = round(p["duck_db"].get(t, 0.0) - 3.0, 1)
        actions.append(f"music/ambience lowered {need:.1f} dB, effects {need / 2:.1f} dB, ducking deepened 3 dB")
    if "clipping" in kinds:
        for t in p["tracks"]:
            p["tracks"][t]["gain_db"] = round(p["tracks"][t]["gain_db"] - 3.0, 1)
        actions.append("all tracks lowered 3 dB (limiter kept)")
    if "silence" in kinds:
        p["tracks"]["ambience"]["gain_db"] = round(p["tracks"]["ambience"]["gain_db"] + 6.0, 1)
        if p["tracks"]["ambience"].get("mute"):
            p["tracks"]["ambience"]["mute"] = False
        actions.append("ambience raised 6 dB to fill silence")
    windows = [(d["start"], d["end"]) for d in p["dialogue"]]
    for i in issues:
        if i["type"] in ("sfx_on_voice", "sfx_outside"):
            e = next(x for x in p["events"] if x["id"] == i["event"])
            gaps = [(b, a2) for (_, b), (a2, _) in zip(windows, windows[1:]) if a2 - b > 0.3] or [(windows[-1][1] if windows else 0.0, p["duration"])]
            start = next((g[0] + 0.05 for g in gaps if g[0] + 0.05 < p["duration"] - 0.2), None)
            if start is None or i["type"] == "sfx_outside" and start >= p["duration"]:
                e["mute"] = True
                actions.append(f"{e['kind']} muted (no free moment)")
            else:
                e["start"] = round(start, 3)
                actions.append(f"{e['kind']} moved to {e['start']} s (a pause)")
        if i["type"] in ("distorted_voice", "voice_identity", "missing_dialogue"):
            regen.add(int(i["line"]))
    for k in regen:
        d = p["dialogue"][k]
        d["seed"] = int(d.get("seed") or 0) + 1
    if regen:
        actions.append(f"lines {sorted(x + 1 for x in regen)} synthesised again with a new seed")
    return p, actions, regen
