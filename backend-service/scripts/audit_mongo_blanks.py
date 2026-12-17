"""TEMPORARY — read-only scan of every Mongo database for gap/answer problems.

Run with the ai-service venv (it has pymongo):
    ai-service/venv/bin/python3 backend-service/scripts/audit_mongo_blanks.py [--uri mongodb://localhost:27017]

Never writes. Looks at every collection of every database (admin/config/local
skipped) for a question-shaped document (a question/prompt/sentence text next to
an answer) or any text carrying a gap, and applies the same rule as the app.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
from pathlib import Path

import pymongo

spec = importlib.util.spec_from_file_location(
    "blank_contract", Path(__file__).parent.parent / "app" / "core" / "blank_contract.py"
)
blank_contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blank_contract)

SKIP_DBS = {"admin", "config", "local"}
TEXT_KEYS = ("question", "prompt", "sentence", "content", "text")
ANSWER_KEYS = ("correct_answer", "answer", "correct_option")
GAP = re.compile(r"\{blank\}|_{2,}")


def walk(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from walk(v, f"{path}.{k}" if path else k)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from walk(v, f"{path}[{i}]")
    elif isinstance(value, str):
        yield path, value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--uri", default="mongodb://localhost:27017")
    args = parser.parse_args()
    client = pymongo.MongoClient(args.uri, serverSelectionTimeoutMS=4000)
    flagged = gaps = docs = 0
    for db_name in sorted(set(client.list_database_names()) - SKIP_DBS):
        for coll in sorted(client[db_name].list_collection_names()):
            n = c_gaps = c_flag = 0
            for doc in client[db_name][coll].find({}):
                n += 1
                for path, text in walk(doc):
                    if not GAP.search(text):
                        continue
                    c_gaps += 1
                    leaf = path.split(".")[-1].split("[")[0]
                    answer = next((str(doc[k]) for k in ANSWER_KEYS if isinstance(doc.get(k), str)), None)
                    problems = []
                    if blank_contract.count_gaps(text) > 1:
                        problems.append(f"{blank_contract.count_gaps(text)} gaps")
                    if leaf in TEXT_KEYS and answer is not None:
                        problems += blank_contract.blank_problems("fill_in_the_blank", text, answer, [])
                    if problems:
                        c_flag += 1
                        print(f"  ! {db_name}.{coll} {doc.get('_id')} {path}: {text[:80]!r} -> {problems}")
            docs += n
            gaps += c_gaps
            flagged += c_flag
            if n:
                print(f"{db_name}.{coll}: {n} docs, {c_gaps} gap strings, {c_flag} flagged")
    print(f"\n{docs} docs scanned, {gaps} gap strings, {flagged} flagged — read-only")
    return 1 if flagged else 0


if __name__ == "__main__":
    raise SystemExit(main())
