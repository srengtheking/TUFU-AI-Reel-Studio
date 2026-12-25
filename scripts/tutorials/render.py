"""Render recorded tutorials to MP4: screen frames (real timing, long waits sped up), Khmer narration, burned Khmer
subtitles (Noto Sans Khmer via libass) plus soft Khmer/English SRT tracks. Run in the studio container:

    docker compose cp scripts/tutorials/render.py studio:/tmp/render.py
    docker compose exec -T studio python /tmp/render.py /data/tutorials [id,id,... | join]

Output per tutorial: <id>.mp4 (1920x1080, H.264 yuv420p 30 fps, AAC, faststart), <id>.km.srt, <id>.en.srt, report.json.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

FPS = 30
FONT = "Noto Sans Khmer"


def ts(t: float, sep: str = ",") -> str:
    t = max(0.0, t)
    h, m = int(t // 3600), int(t % 3600 // 60)
    return f"{h:02d}:{m:02d}:{t % 60:06.3f}".replace(".", sep)


def out_time(t_ms: float, compress: list[dict]) -> float:
    """Recorded time (ms) → output time (s), with each long wait squeezed to its 'keep' seconds."""
    t = t_ms
    for c in compress:
        span = c["to"] - c["from"]
        keep = c["keep"] * 1000
        if t_ms >= c["to"]:
            t -= span - keep
        elif t_ms > c["from"]:
            t -= (t_ms - c["from"]) - keep * (t_ms - c["from"]) / span
    return t / 1000


def chunks(text: str, limit: int = 46) -> list[str]:
    """Subtitle pieces at spaces / Khmer sentence marks (never inside a word or grapheme cluster)."""
    words = re.split(r"(?<=[ ។៕!?,])", text.strip())
    out, cur = [], ""
    for w in words:
        if cur and len(cur) + len(w) > limit:
            out.append(cur.strip())
            cur = ""
        cur += w
    if cur.strip():
        out.append(cur.strip())
    return out


def subtitles(segs: list[dict], key: str) -> list[tuple[float, float, str]]:
    cues = []
    for s in segs:
        text = s[key]
        if not text:
            continue
        parts = chunks(text)
        total = sum(len(p) for p in parts) or 1
        a, dur = s["out_start"], s["seconds"]
        for p in parts:
            d = dur * len(p) / total
            cues.append((a, a + d, p))
            a += d
    return cues


def srt(cues: list[tuple[float, float, str]], path: Path) -> None:
    path.write_text("".join(f"{i}\n{ts(a)} --> {ts(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(cues, 1)), encoding="utf-8")


def ass(cues: list[tuple[float, float, str]], title: str, seconds: float, path: Path, credit: str = "") -> None:
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
            "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Sub,{FONT},56,&H00FFFFFF,&H00FFFFFF,&H00000000,&H99000000,0,0,0,0,100,100,0,0,3,2,0,2,120,120,40,1\n"
            f"Style: Title,{FONT},40,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0102030,1,0,0,0,100,100,0,0,3,2,0,8,60,60,24,1\n"
            f"Style: Credit,{FONT},24,&H00FFFFFF,&H00FFFFFF,&H00000000,&H60000000,0,0,0,0,100,100,0,0,3,1,0,9,20,20,8,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    ev = [f"Dialogue: 1,{ts(0, '.')[:-1]},{ts(min(seconds, 4.0), '.')[:-1]},Title,,0,0,0,,{title}"]
    ev += [f"Dialogue: 0,{ts(a, '.')[:-1]},{ts(b, '.')[:-1]},Sub,,0,0,0,,{t}" for a, b, t in cues]
    if credit:
        ev.append(f"Dialogue: 0,{ts(4, '.')[:-1]},{ts(seconds, '.')[:-1]},Credit,,0,0,0,,{credit}")
    path.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")


def render(d: Path) -> dict:
    tl = json.loads((d / "timeline.json").read_text(encoding="utf-8"))
    comp = tl["compress"]
    frames = tl["frames"]
    end = out_time(tl["end"], comp)
    # 1) frames → concat list with output durations
    # One picture per output frame at most, the newest one. Giving each of several quick pictures a full frame made the
    # picture run seconds behind the voice (2026-12-25).
    shown = {round(out_time(f["t"], comp) * FPS): f["file"] for f in frames}
    at = [*shown, max(round(end * FPS), max(shown) + 1)]
    lines = [f"file 'frames/{name}'\nduration {(b - a) / FPS:.5f}\n" for name, a, b in zip(shown.values(), at, at[1:], strict=False)]
    lines.append(f"file 'frames/{frames[-1]['file']}'\n")
    (d / "frames.txt").write_text("".join(lines), encoding="utf-8")
    first = out_time(frames[0]["t"], comp)
    # 2) narration placed at each step's output start
    segs = tl["segments"]
    for s in segs:
        s["out_start"] = out_time(s["start"], comp) - first
    end -= first
    cues_km = subtitles(segs, "say")
    cues_en = subtitles(segs, "en")
    srt(cues_km, d.parent / f"{tl['id']}.km.srt")
    srt(cues_en, d.parent / f"{tl['id']}.en.srt")
    ass(cues_km, tl["title_km"], end, d / "subs.ass", tl.get("credit", ""))
    inputs = ["-f", "concat", "-safe", "0", "-i", "frames.txt"]
    amix = []
    for k, s in enumerate(segs):
        inputs += ["-i", s["audio"]]
        amix.append(f"[{k + 1}:a]aresample=48000,adelay={int(s['out_start'] * 1000)}:all=1[a{k}]")
    fc = (f"[0:v]fps={FPS},scale=1920:1080:flags=lanczos,format=yuv420p,ass=subs.ass[v];" + ";".join(amix)
          + ";" + "".join(f"[a{k}]" for k in range(len(segs))) + f"amix=inputs={len(segs)}:normalize=0,apad,atrim=0:{end:.3f},"
          "loudnorm=I=-16:TP=-1.5:LRA=11[a]")
    out = d.parent / f"{tl['id']}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{end:.3f}",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                    "-movflags", "+faststart", str(out)], cwd=d, check=True, timeout=3600)
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,pix_fmt,r_frame_rate,channels"
                                      ":format=duration,size", "-of", "json", str(out)], capture_output=True, text=True, check=True).stdout)
    rep = {"id": tl["id"], "file": out.name, "title_km": tl["title_km"], "title_en": tl["title_en"], "steps": len(segs),
           "recorded_s": round(tl["end"] / 1000, 1), "video_s": round(float(info["format"]["duration"]), 2),
           "compressed_waits": len(comp), "streams": info["streams"], "bytes": int(info["format"]["size"]), "voice": tl["voice"],
           "recorded_at": tl["recorded_at"], "subtitle_cues": len(cues_km)}
    (d / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


def join(root: Path, ids: list[str], name: str = "00-full-walkthrough") -> dict:
    """All lessons in one file, with a chapter per lesson and both subtitle tracks moved to the right time."""
    meta, at = [";FFMETADATA1"], 0.0
    text: dict[str, list[str]] = {"km": [], "en": []}
    for i in ids:
        rep = json.loads((root / i / "report.json").read_text(encoding="utf-8"))
        meta.append(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(at * 1000)}\nEND={int((at + rep['video_s']) * 1000)}\ntitle={rep['title_km']}")
        for lang, out in text.items():
            for cue in (root / f"{i}.{lang}.srt").read_text(encoding="utf-8").strip().split("\n\n"):
                _, when, words = cue.split("\n", 2)
                a, b = ((int(h) * 3600 + int(m) * 60 + float(sec.replace(",", "."))) + at for h, m, sec in (x.split(":") for x in when.split(" --> ")))
                out.append(f"{len(out) + 1}\n{ts(a)} --> {ts(b)}\n{words}\n")
        at += rep["video_s"]
    for lang, out in text.items():
        (root / f"{name}.{lang}.srt").write_text("\n".join(out) + "\n", encoding="utf-8")
    (root / "chapters.txt").write_text("\n".join(meta) + "\n", encoding="utf-8")
    (root / "join.txt").write_text("".join(f"file '{i}.mp4'\n" for i in ids), encoding="utf-8")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", "join.txt", "-i", "chapters.txt", "-map", "0:v", "-map", "0:a",
                    "-map_metadata", "1", "-map_chapters", "1", "-c", "copy", "-movflags", "+faststart", f"{name}.mp4"], cwd=root, check=True, timeout=600)
    return {"id": name, "lessons": len(ids), "video_s": round(at, 2)}


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "/data/tutorials")
    ids = sys.argv[2].split(",") if len(sys.argv) > 2 else [p.name for p in sorted(root.iterdir()) if (p / "timeline.json").is_file()]
    if ids[0] == "join":
        print(json.dumps(join(root, [p.parent.name for p in sorted(root.glob("*/report.json"))]), ensure_ascii=False))
        return
    for i in ids:
        try:
            print(json.dumps(render(root / i), ensure_ascii=False))
        except (subprocess.SubprocessError, OSError, KeyError, ValueError) as e:
            print(json.dumps({"id": i, "error": str(e)[:400]}))


if __name__ == "__main__":
    main()
