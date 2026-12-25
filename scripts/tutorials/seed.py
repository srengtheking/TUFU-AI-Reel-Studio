"""Put the sample film of the tutorials into an empty studio: a scene of Sintel (open film) with Khmer lines.

    .venv\\Scripts\\python.exe scripts/tutorials/seed.py http://127.0.0.1:8199

Never run it against the real studio. Sintel (c) Blender Foundation, www.sintel.org, CC BY 3.0.
"""

import json
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "tests" / "sintel-review"
CREDIT = "© Blender Foundation | www.sintel.org | CC BY 3.0"
# The two speakers of the scene; the voices are the online sample voices, chosen for the tutorial only.
CAST = {
    "elder": ("លោកតា", "km-KH-PisethNeural", "An old man, calm and wise"),
    "hunter": ("ស៊ីនតេល", "km-KH-SreymomNeural", "A young woman, tired but brave"),
}
TIMES = [(1.167, 2.667), (3.067, 7.467), (8.667, 11.167), (11.667, 16.407), (17.067, 18.667), (22.517, 25.417), (26.617, 29.537)]


def main() -> None:
    base = sys.argv[1].rstrip("/")
    if ":8090" in base:
        raise SystemExit("This is the real studio. Use a separate empty one.")
    c = httpx.Client(base_url=base, headers={"Origin": base}, timeout=120)
    if c.get("/api/assistant/dubbing-projects").json():
        raise SystemExit("This studio already has projects. Use an empty one.")

    def send(path: Path, name: str, mime: str) -> str:
        r = c.post("/api/assets", files={"file": (name, path.read_bytes(), mime)}, data={"license": "CC BY 3.0", "attribution": CREDIT})
        r.raise_for_status()
        return r.json()["id"]

    with tempfile.TemporaryDirectory() as tmp:
        film = Path(tmp) / "Sintel.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", SAMPLE / "Sintel-30s.mp4", "-map", "0:v", "-map", "0:a", "-c", "copy", film], check=True)
        video = send(film, "Sintel.mp4", "video/mp4")
        bed = send(SAMPLE / "background.flac", "background.flac", "audio/flac")
    people = {k: {"id": uuid.uuid4().hex, "name": n, "voice": v.split("-")[-1].removesuffix("Neural"), "identity": d} for k, (n, v, d) in CAST.items()}
    lines = []
    for x, (start, end) in zip(json.loads((SAMPLE / "dialogue.json").read_text(encoding="utf-8"))["lines"], TIMES, strict=True):
        lines.append({"id": uuid.uuid4().hex, "character": people[x["who"]]["id"], "start": start, "end": end, "text": x["km"], "source": x["en"].replace("\n", " ")})
    r = c.post("/api/assistant/dubbing-projects", json={"title": "Sintel", "asset_id": video, "bed": bed, "characters": list(people.values()),
                                                        "lines": lines, "scenes": [{"id": uuid.uuid4().hex, "start": 0, "summary": ""}]})
    if r.is_error:
        raise SystemExit(r.text)
    print("project", r.json()["id"], "film", video)


if __name__ == "__main__":
    main()
