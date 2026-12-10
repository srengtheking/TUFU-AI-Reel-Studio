"""Transcribe Khmer clips through the app's own path (transcribe.transcribe, incl. dictionary corrections) and report CER.

    python scripts/testing/bench_khmer_app_asr.py <dir with NAME.wav + NAME.txt> <out.json> [dictionary.json]

Run where faster-whisper is installed (the INSTALL_ML Docker image) with DATA_DIR pointing at a scratch folder whose
``models`` holds the Khmer model and WHISPER_MODEL_KM set, so the test dictionary never touches your real database:

    docker run --rm --network none -e DATA_DIR=/work/d -e WHISPER_MODEL=base -e WHISPER_MODEL_KM=whisper-small-khmer-v2-ct2 \
      -v ./app:/src/app:ro -v ./scripts:/src/scripts:ro -v <scratch>:/work -v ./data/models:/work/d/models:ro \
      -v ./data/bench/asr-real16:/bench:ro -w /src tufu-reel-studio:local python scripts/testing/bench_khmer_app_asr.py /bench /work/out.json

dictionary.json: a list of {"lang", "term", "spoken", "variants", "kind"} entries added before transcribing.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app import lexicon  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import migrate  # noqa: E402
from app.providers import transcribe  # noqa: E402
from scripts.bench_khmer_asr import cer  # noqa: E402


def main(folder: Path, out: Path, dictionary: Path | None) -> None:
    s = get_settings()
    migrate(s)
    if dictionary:
        for e in json.loads(dictionary.read_text(encoding="utf-8")):
            lexicon.add(s, lexicon.EntryIn(**e))
    res = []
    for wav in sorted(folder.glob("*.wav")):
        ref = wav.with_suffix(".txt").read_text(encoding="utf-8").strip()
        t0 = time.time()
        r = transcribe.transcribe(s, wav, "km")
        hyp = "".join(x["text"] for x in r["segments"])
        res.append({"clip": wav.stem, "secs": round(time.time() - t0, 1), "cer": round(cer(ref, hyp), 3), "ref": ref, "hyp": hyp,
                    "notes": r["notes"], "segments": r["segments"]})
        print(f"{wav.stem[:12]} run={res[-1]['secs']}s CER={res[-1]['cer']}", flush=True)
    print("mean CER", round(sum(x["cer"] for x in res) / max(1, len(res)), 3))
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else None)
