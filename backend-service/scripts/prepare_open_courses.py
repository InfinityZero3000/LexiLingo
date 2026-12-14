"""Rebuild bundled practice selections from two local, pinned checkouts."""

import json
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app/services/open_courses"
BOOK = "714b2212b9ab1d95eb220eca0033d681ca7c9212"
VERBS = "72a04398e3ae45d88398aaec033a2a5c334ecf53"

# Zero-based indexes among single-gap recognition cards, fixed at BOOK.
SELECTION = [
    ("08", "Adjective combinations", [0, 1, 3, 4, 6, 7, 9, 12, 15, 18, 19]),
    ("08", "Time expressions", [43, 44, 45, 46, 47, 48, 49, 50, 53, 57]),
    (
        "08",
        "Verb combinations",
        [58, 60, 61, 62, 66, 67, 69, 70, 71, 72, 73, 80, 81, 82],
    ),
    ("07", "Conditionals", [0, 1, 3, 5, 6, 8, 9]),
    ("22", "Passive voice", [6, 7, 8, 11, 12]),
]


def read(repo, revision, path):
    return subprocess.check_output(
        ["git", "-C", repo, "show", f"{revision}:{path}"]
    ).decode()


def prepare(book, verbs):
    rows = []
    for chapter, topic, indexes in SELECTION:
        (path,) = Path(book, "book").glob(f"9-{chapter}-*.mdx")
        lines = read(book, BOOK, f"book/{path.name}").splitlines()
        cards = [s for s in lines if " · Completa:" in s and s.count("\u200b") == 1]
        for i in indexes:
            _, cue, answer, _ = cards[i].split("|")
            question = cue.split(" · Completa:")[0].strip().replace("\u200b", "{blank}")
            rows.append("\t".join([chapter, topic, question, answer.strip()]))
    (OUT / "practice.tsv").write_text("\n".join(rows) + "\n", encoding="utf8")
    data = json.loads(read(verbs, VERBS, "verbs-es.json"))
    forms = [
        "\t".join(row[k] for k in ("infinitive", "past", "participle")) for row in data
    ]
    (OUT / "verbs.tsv").write_text("\n".join(forms) + "\n", encoding="utf8")
    for repo, revision, name in [(book, BOOK, "grammar"), (verbs, VERBS, "verbs")]:
        (OUT / f"LICENSE-{name}").write_text(
            read(repo, revision, "LICENSE"), encoding="utf8"
        )


if __name__ == "__main__":
    prepare(*sys.argv[1:])
