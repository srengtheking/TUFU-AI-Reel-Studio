"""Reconnect Hugging Face model files whose links were lost when ``data/models`` was copied to another PC.

Hugging Face stores weights once under ``blobs/`` and links to them from each model's ``snapshots/`` folder. Copying with tar or
Explorer can lose those links: the weights are still there, but the model looks incomplete ("model.bin is missing").
This script checks the SHA-256 of every unlinked weight file and adds a hard link where the model expects it (no extra disk space).
Nothing is deleted, moved or downloaded. File names come from the model's saved file list; with ``--online`` a missing list is
read from huggingface.co (only the public model id is sent).

    python scripts/repair_model_links.py            # show what would be done
    python scripts/repair_model_links.py --apply --online
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def weight_names(model: Path, revision: str, online: bool) -> dict[str, str]:
    """SHA-256 -> file name, for the large files of one model revision."""
    tree = model / "trees" / f"{revision}.json"
    if tree.is_file():
        files = json.loads(tree.read_text(encoding="utf-8")).get("files") or {}
        return {str(f["lfs_sha256"]): name for name, f in files.items() if f.get("lfs_sha256")}
    if not online:
        return {}
    import httpx

    repo = model.name.removeprefix("models--").replace("--", "/")
    r = httpx.get(f"https://huggingface.co/api/models/{repo}/revision/{revision}", params={"blobs": "true"}, timeout=20, follow_redirects=True)
    r.raise_for_status()
    return {f["lfs"]["sha256"]: f["rfilename"] for f in r.json().get("siblings") or [] if f.get("lfs")}


def repair(cache: Path, apply: bool = False, online: bool = False) -> list[dict]:
    """Check one cache folder (the one that holds ``blobs/`` and ``models--*``)."""
    out: list[dict] = []
    for refs in sorted((cache / "blobs").glob("*/*.refs")):
        blob = refs.with_suffix("")
        for line in refs.read_text(encoding="utf-8").split():
            parts = line.split("/")  # models--<owner>--<name>/blobs/<sha256>
            if len(parts) != 3 or not parts[0].startswith("models--") or parts[1] != "blobs" or len(parts[2]) != 64:
                continue
            model, digest = cache / parts[0], parts[2]
            row = {"model": parts[0].removeprefix("models--").replace("--", "/"), "file": "", "gb": 0.0, "state": ""}
            out.append(row)
            if not blob.is_file():
                row["state"] = "weights are missing: download the model again"
                continue
            row["gb"] = round(blob.stat().st_size / 1024**3, 2)
            ref = model / "refs" / "main"
            revision = ref.read_text(encoding="utf-8").strip() if ref.is_file() else ""
            if not revision.isalnum():
                row["state"] = "unknown model version"
                continue
            try:
                name = weight_names(model, revision, online).get(digest)
            except Exception as e:  # noqa: BLE001 - offline, or the model was removed
                row["state"] = f"file list not readable ({type(e).__name__})"
                continue
            snap = (model / "snapshots" / revision).resolve()
            if not name or not (snap / name).resolve().is_relative_to(snap):
                row["state"] = "file name unknown" + ("" if online else ": try --online")
                continue
            row["file"] = name
            target = snap / name
            if target.is_file():
                row["state"] = "ok"
            elif sha256(blob) != digest:
                row["state"] = "weights are damaged: download the model again"
            elif not apply:
                row["state"] = "can be linked"
            else:
                for dest in (model / "blobs" / digest, target):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.exists():
                        os.link(blob, dest)
                row["state"] = "linked"
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", type=Path, default=Path(os.getenv("DATA_DIR", "data")) / "models")
    ap.add_argument("--apply", action="store_true", help="create the missing links")
    ap.add_argument("--online", action="store_true", help="look up missing file names on huggingface.co")
    a = ap.parse_args()
    rows = [r for c in (a.models, a.models / "hf-cache" / "hub") for r in repair(c, a.apply, a.online)]
    for r in rows:
        print(f"{r['model']:<52} {r['file'] or '?':<28} {r['gb']:>6} GB  {r['state']}")
    if not rows:
        print("No shared Hugging Face weights found")
    if any(r["state"] == "can be linked" for r in rows):
        print("Run again with --apply to create the links.")
    return 0 if all(r["state"] in ("ok", "linked", "can be linked") for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
