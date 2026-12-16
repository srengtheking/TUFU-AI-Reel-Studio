"""Repeatable Khmer text benchmark.

    .venv\\Scripts\\python.exe scripts\\bench_khmer_quality.py --writer ollama:gemma3:4b
    .venv\\Scripts\\python.exe scripts\\bench_khmer_quality.py --writer gemini:gemini-3.5-flash-lite
    .venv\\Scripts\\python.exe scripts\\bench_khmer_quality.py --compare

Measured apart, never mixed into one grade:
* rules      certain spelling/script/loop errors and the share of syllables in no dictionary (no AI)
* chrF       similarity with a HUMAN translation (FLEURS, CC BY 4.0); synonyms lower it, so compare models, do not read it as a percentage
* facts      the expected words are in the answer
* judge      faults found by another model; it must differ from the writer, and it can be wrong
* owner      an empty column in the review sheet: only a Khmer reader can fill it
Results go to data/bench/khmer-quality/results (not in git). Nothing is written to the studio's database; only the Gemini key is read."""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

from app import db, khmer_quality  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.providers import ProviderError, gemini, llm, ollama  # noqa: E402

DATA = ROOT / "data/bench"
OUT = DATA / "khmer-quality/results"
SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
_ONE = {"type": "object", "properties": {
    "n": {"type": "integer"}, "faults": {"type": "array", "items": {"type": "object", "properties": {
        "quote": {"type": "string"}, "why": {"type": "string"}, "severity": {"type": "string", "enum": ["error", "minor"]}}, "required": ["quote", "why", "severity"]}},
    "grammar": {"type": "integer"}, "natural": {"type": "integer"}, "task_done": {"type": "integer"}},
    "required": ["n", "faults", "grammar", "natural", "task_done"]}
JUDGE = {"type": "object", "properties": {"texts": {"type": "array", "items": _ONE}}, "required": ["texts"]}


def chrf(hyp: str, ref: str, n: int = 6, beta: float = 2.0) -> float:
    """chrF (Popovic 2015) on characters without spaces, 0 to 100."""
    h, r = "".join(hyp.split()).replace("​", ""), "".join(ref.split()).replace("​", "")
    ps, rs = [], []
    for k in range(1, n + 1):
        a, b = Counter(h[i:i + k] for i in range(len(h) - k + 1)), Counter(r[i:i + k] for i in range(len(r) - k + 1))
        if a and b:
            same = sum((a & b).values())
            ps.append(same / sum(a.values()))
            rs.append(same / sum(b.values()))
    p, q = (sum(ps) / len(ps), sum(rs) / len(rs)) if ps else (0.0, 0.0)
    return round(100 * (1 + beta**2) * p * q / (beta**2 * p + q), 1) if p + q else 0.0


def translations(n: int) -> list[dict]:
    def read(p: Path) -> dict[str, str]:
        return {x[0]: x[2] for x in (line.split("\t") for line in p.read_text(encoding="utf-8").splitlines()) if len(x) > 2}

    try:
        en, km = read(DATA / "khmer-quality/fleurs-en-dev.tsv"), read(DATA / "asr-real/dev.tsv")
    except OSError:
        print("No FLEURS files in data/bench: the translation part is skipped")
        return []
    ids = sorted((i for i in en if i in km and 40 < len(en[i]) < 220), key=int)
    pick = ids[:: max(1, len(ids) // (2 * n))][: 2 * n]
    return ([{"id": f"en-km-{i}", "category": "en_to_km", "task": f"Translate into Khmer: {en[i]}", "ref": km[i], "source": en[i], "names": []} for i in pick[::2]]
            + [{"id": f"km-en-{i}", "category": "km_to_en", "task": f"Translate into English: {km[i]}", "ref": en[i], "source": km[i], "names": []} for i in pick[1::2]])


def settings_for(tag: str):  # type: ignore[no-untyped-def]
    """Settings on an empty temporary database, so nothing real is changed and the choice is exactly ``tag``."""
    real = get_settings()
    name, _, model = tag.partition(":")
    tmp = Path(tempfile.mkdtemp(prefix="tufu-khmer-bench-"))
    s = dataclasses.replace(real, data_dir=tmp, gemini_api_key=gemini.api_key(real) if name == "gemini" else "", text_provider=name,
                            **({"gemini_model": model} if name == "gemini" else {"ollama_model": model}))
    db.migrate(s)
    return s


def ask(s, tag: str, prompt: str, schema: dict, temperature: float) -> dict:  # type: ignore[no-untyped-def]
    name, _, model = tag.partition(":")
    for i in range(6):
        try:
            if name == "gemini":  # exactly this model: the app's backup model must not answer in its place
                return gemini._ask(s, gemini.api_key(s), model, prompt, schema, "", temperature, [])
            return llm.generate_json(ollama.km_settings(s), prompt, schema, temperature=temperature)
        except ProviderError as e:
            if i == 5 or name != "gemini":
                raise
            print(f"   wait: {str(e)[:100]}", flush=True)
            time.sleep(20 * (i + 1))
    raise ProviderError("no answer")


def judge(s, tag: str, part: list[dict]) -> dict[int, dict]:  # type: ignore[no-untyped-def]
    """Several texts in one request: free models are often overloaded and count requests."""
    d = ask(s, tag, "You are a strict native Khmer and English editor. Check each numbered text on its own.\n"
            + "\n".join(f"### {i}\nTask: {r['task']}\nText:\n<<<\n{r['text']}\n>>>"
                        + (f"\nHuman translation for comparison (other correct wordings are fine): {r['ref']}" if r.get("ref") else "") for i, r in enumerate(part))
            + "\n\nReturn one entry per text, with its number n. List the real faults: words that do not exist, spelling, grammar, other languages mixed in, sentences without sense, wrong meaning, "
            "wrong facts. Copy 'quote' exactly from the text. Not style preferences. severity error = wrong or senseless, minor = awkward. "
            "Then rate 1 to 5: grammar, natural (does it read like a person wrote it), task_done (does it do what was asked).", JUDGE, 0.0)
    out = {}
    for e in d.get("texts") or []:
        if not 0 <= (n := int(e.get("n", -1))) < len(part):
            continue
        faults = [f for f in e.get("faults") or [] if f.get("quote") and f["quote"] in part[n]["text"]]
        out[n] = {"errors": sum(f["severity"] == "error" for f in faults), "minor": sum(f["severity"] != "error" for f in faults), "faults": faults,
                  **{k: min(5, max(1, int(e.get(k) or 1))) for k in ("grammar", "natural", "task_done")}}
    return out


def run(writer: str, judge_tag: str, only: str) -> None:
    if writer == judge_tag:
        sys.exit("The judge must be another model than the writer")
    save = lambda: dest.write_text(json.dumps({"writer": writer, "rows": list(rows.values())}, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: E731
    conf = json.loads((ROOT / "benchmarks/khmer_quality.json").read_text(encoding="utf-8"))
    items = [i for i in conf["items"] + translations(conf["translations"]) if not only or i["category"] == only]
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / (writer.replace(":", "_").replace("/", "_") + ".json")
    old = json.loads(dest.read_text(encoding="utf-8"))["rows"] if dest.exists() else []
    rows = {r["id"]: r for r in old}
    ws = settings_for(writer)
    for it in items:
        r = rows.get(it["id"]) or {"id": it["id"], "category": it["category"], "task": it["task"], "ref": it.get("ref", "")}
        km = it["category"] != "km_to_en"
        try:
            if "text" not in r:
                t0 = time.time()
                r["text"] = str(ask(ws, writer, it["task"] + ("\nAnswer in natural modern Khmer only." if km else ""), SCHEMA, 0.3).get("text") or "").strip()
                r["seconds"] = round(time.time() - t0, 1)
            if km:
                q = khmer_quality.rules(r["text"], tuple(it["names"]))
                r["rule_errors"], r["unknown_share"], r["unknown_words"] = len(q["issues"]), q["unknown_share"], q["unknown_words"]
            if it.get("ref"):
                r["chrf"] = chrf(r["text"], it["ref"])
            if it.get("expect"):
                r["facts_ok"] = all(any(w in r["text"] for w in g) for g in it["expect"])
            r["names_ok"] = all(n in r["text"] for n in it["names"])
        except ProviderError as e:
            r["error"] = str(e)[:200]
            print(f"{it['id']:14} FAILED {r['error']}", flush=True)
        else:
            r.pop("error", None)
            print(f"{it['id']:14} {r['seconds']:5}s rules={r.get('rule_errors', '-')} unknown={r.get('unknown_share', 0):.1%} chrF={r.get('chrf', '-')} "
                  f"facts={r.get('facts_ok', '-')}", flush=True)
        rows[it["id"]] = r
        save()
    if judge_tag == "none":
        return
    js = settings_for(judge_tag)
    todo = [r for r in rows.values() if "text" in r and r.get("judged_by") != judge_tag]
    for k in range(0, len(todo), 7):
        part = todo[k:k + 7]
        try:
            for n, j in judge(js, judge_tag, part).items():
                part[n]["judge"], part[n]["judged_by"] = j, judge_tag
                print(f"{part[n]['id']:14} judge: {j['errors']} errors, grammar {j['grammar']} natural {j['natural']} task {j['task_done']}", flush=True)
        except ProviderError as e:
            print(f"judge FAILED: {str(e)[:200]} (run the same command again to continue)", flush=True)
        save()


def compare() -> None:
    """One table per model, and a sheet for the owner."""
    sheet = []
    mean = lambda v: round(sum(v) / len(v), 2) if v else None  # noqa: E731
    for p in sorted(OUT.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        ok = [r for r in d["rows"] if "judge" in r]
        km = [r for r in ok if r["category"] != "km_to_en"]
        facts = [r for r in ok if "facts_ok" in r]
        print(f"\n{d['writer']}  ({len(ok)} answers, judge {', '.join(sorted({r['judged_by'] for r in ok}))})")
        print(f"  texts with a rule error {sum(r['rule_errors'] > 0 for r in km)}/{len(km)}   unknown syllables {mean([100 * r['unknown_share'] for r in km])}%")
        print(f"  chrF en->km {mean([r['chrf'] for r in ok if r['category'] == 'en_to_km'])}   km->en {mean([r['chrf'] for r in ok if r['category'] == 'km_to_en'])}")
        print(f"  facts {sum(r['facts_ok'] for r in facts)}/{len(facts)}   seconds {mean([r['seconds'] for r in ok])}")
        print(f"  Khmer texts where the judge found an error {sum(r['judge']['errors'] > 0 for r in km)}/{len(km)}")
        for c in dict.fromkeys(r["category"] for r in ok):
            x = [r["judge"] for r in ok if r["category"] == c]
            print(f"    {c:20} n={len(x):2} errors/text {mean([j['errors'] for j in x])}  grammar {mean([j['grammar'] for j in x])}  natural {mean([j['natural'] for j in x])}  task {mean([j['task_done'] for j in x])}")
        sheet += [{"id": r["id"], "model": d["writer"], "task": r["task"], "text": r["text"], "owner_score_1_to_5": "", "owner_note": ""} for r in ok]
    if sheet:
        f = OUT / "owner_review.csv"
        if f.exists():  # the owner's marks are never overwritten
            f = OUT / f"owner_review_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        with f.open("w", encoding="utf-8-sig", newline="") as h:
            w = csv.DictWriter(h, fieldnames=list(sheet[0]))
            w.writeheader()
            w.writerows(sorted(sheet, key=lambda x: x["id"]))
        print("\nOwner review sheet:", f)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--writer", default="")
    ap.add_argument("--judge", default="gemini:gemini-3.5-flash-lite", help="provider:model, or none (write only)")
    ap.add_argument("--only", default="", help="one category")
    ap.add_argument("--compare", action="store_true")
    a = ap.parse_args()
    if a.writer:
        run(a.writer, a.judge, a.only)
    if a.compare or not a.writer:
        compare()
