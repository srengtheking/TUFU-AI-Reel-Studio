"""Compare Whisper models on Khmer speech with a known reference text (character error rate).

    python scripts/testing/bench_khmer_asr.py <dir with NAME.wav + NAME.txt pairs> MODEL [MODEL ...]

MODEL is a faster-whisper size name (base, small), a local CTranslate2 folder, or a folder name
under data/models. WAV files must be 16 kHz mono 16-bit. Run where faster-whisper is installed
(the INSTALL_ML=true Docker image). CER ignores spaces and punctuation, because Khmer is written
without spaces between words and models differ in where they put them.
"""

from __future__ import annotations

import sys
import time
import unicodedata
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.config import get_settings  # noqa: E402
from app.providers.transcribe import _load, _read_wav16k, khmer_ratio  # noqa: E402


def norm(text: str) -> str:
    return "".join(
        c
        for c in unicodedata.normalize("NFC", text)
        if not c.isspace()
        and not unicodedata.category(c).startswith("P")
        and c not in "។៕?!,."
    )


def cer(ref: str, hyp: str) -> float:
    r, h = norm(ref), norm(hyp)
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i] + [0] * len(h)
        for j, hc in enumerate(h, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc))
        prev = cur
    return prev[-1] / max(1, len(r))


def main(folder: Path, models: list[str]) -> None:
    base = get_settings()
    pairs = sorted(p for p in folder.glob("*.wav") if p.with_suffix(".txt").exists())
    for name in models:
        cand = base.models_dir / name
        model_ref = str(cand) if cand.is_dir() else name
        s = replace(
            base,
            whisper_model=name if not cand.is_dir() else base.whisper_model or "base",
        )
        t0 = time.time()
        model = _load(s, model_ref)
        load_s = time.time() - t0
        for wav in pairs:
            ref = wav.with_suffix(".txt").read_text(encoding="utf-8").strip()
            t1 = time.time()
            segs, info = model.transcribe(_read_wav16k(wav), language="km", vad_filter=True)  # type: ignore[attr-defined]
            hyp = " ".join(x.text.strip() for x in segs)
            took = time.time() - t1
            print(
                f"{name:32} {wav.name:8} load={load_s:5.1f}s run={took:5.1f}s "
                f"CER={cer(ref, hyp):.3f} khmer={khmer_ratio(hyp):.2f}\n    {hyp[:300]}",
                flush=True,
            )


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
