"""Benchmark Khmer storyboard generation across Ollama models.

Run inside the studio container (Ollama reachable there):
    docker compose exec studio python scripts/testing/bench_khmer_script.py qwen2.5:3b gemma3:4b

Writes data/bench/khmer-script-<timestamp>.json with every narration so a Khmer reader can judge
coherence. Numbers printed here (time, Khmer-script ratio, repetition) are only rough signals.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.config import get_settings  # noqa: E402
from app.providers import ProviderError  # noqa: E402
from app.providers.script import foreign_letters, from_ollama, repetition  # noqa: E402
from app.providers.transcribe import khmer_ratio  # noqa: E402

TOPICS = [
    "វិធីសន្សំលុយសម្រាប់និស្សិត",  # how students can save money
    "អត្ថប្រយោជន៍នៃការផឹកទឹកឱ្យបានច្រើន",  # benefits of drinking enough water
    "ទេសចរណ៍នៅខេត្តសៀមរាប",  # travel in Siem Reap province
]


def main(models: list[str]) -> None:
    base = get_settings()
    out: list[dict] = []
    runs = []
    for m in models:  # "gemma3:4b" (default settings) or "gemma3:4b@free" (no Khmer-only constraint)
        name, _, mode = m.partition("@")
        runs.append((m, replace(base, ollama_model=name, ollama_timeout=max(base.ollama_timeout, 600),
                                ollama_km_constrained=mode != "free")))
    for model, s in runs:
        for topic in TOPICS:
            t0 = time.time()
            row: dict = {"model": model, "topic": topic}
            try:
                sb = from_ollama(s, topic, "km", 30, [])
                texts = [sc.narration for sc in sb.scenes]
                joined = " ".join(texts)
                row.update(
                    ok=True,
                    title=sb.title,
                    scenes=[
                        {"narration": sc.narration, "visual_prompt": sc.visual_prompt}
                        for sc in sb.scenes
                    ],
                    khmer_ratio=round(khmer_ratio(joined), 3),
                    repetition=round(repetition(texts), 3),
                    chars=len(joined),
                    warnings=sb.warnings,
                    foreign=sum(1 for t in texts if foreign_letters(t)),
                )
            except ProviderError as e:
                row.update(ok=False, error=str(e))
            row["seconds"] = round(time.time() - t0, 1)
            out.append(row)
            print(
                f"{model:14} {row['seconds']:6.1f}s ok={row['ok']} "
                f"km={row.get('khmer_ratio')} rep={row.get('repetition')} foreign_scenes={row.get('foreign')} | {topic}",
                flush=True,
            )
    dest = base.data_dir / "bench"
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"khmer-script-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", path)


if __name__ == "__main__":
    main(sys.argv[1:] or ["qwen2.5:3b"])
