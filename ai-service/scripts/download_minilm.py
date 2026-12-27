#!/usr/bin/env python3
"""Download the pinned all-MiniLM-L6-v2 ONNX model and verify it. Standard library only.

    python scripts/download_minilm.py              # into ai-service/models/all-MiniLM-L6-v2
    python scripts/download_minilm.py --dest DIR   # Dockerfile builder stage
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
BASE_URL = f"https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/{REVISION}"
# (sha256, path in the repository, local name)
FILES = (
    ("6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452", "onnx/model.onnx", "model.onnx"),
    ("be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037", "tokenizer.json", "tokenizer.json"),
)
DEFAULT_DEST = Path(__file__).resolve().parents[1] / "models" / "all-MiniLM-L6-v2"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download(dest: Path) -> None:
    """Raise unless every file is present with its pinned hash."""
    dest.mkdir(parents=True, exist_ok=True)
    for expected, remote, name in FILES:
        target = dest / name
        if target.is_file() and _sha256(target) == expected:
            continue
        partial = target.with_name(f"{name}.partial")
        with urllib.request.urlopen(f"{BASE_URL}/{remote}", timeout=120) as response, partial.open("wb") as handle:
            for block in iter(lambda: response.read(1 << 20), b""):
                handle.write(block)
        actual = _sha256(partial)
        if actual != expected:
            partial.unlink()
            raise RuntimeError(f"{name}: sha256 {actual} does not match the pinned {expected}")
        partial.replace(target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    dest = parser.parse_args(argv).dest
    download(dest)
    print(f"MiniLM ready in {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
