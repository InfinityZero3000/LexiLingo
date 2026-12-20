"""Offline analysis of a `benchmark_writing_grader.py --dump` CSV: lexicon-feature comparison and blend,
prompt-split check of the blend weight, per-group abstain rate / agreement / bias, length confound.
No quota. Spearman here is on a band-stratified sample, so it reads higher than on the natural mix.

    python scripts/analyse_writing_benchmark.py dump.csv
"""

import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.services.grader_benchmark import spearman  # noqa: E402
import numpy as np

rows = list(csv.DictReader(open(sys.argv[1])))
g = [r for r in rows if r["ai_score"] != ""]


def f(r, k):
    return float(r[k])


def vocab_llm(r):
    return json.loads(r["subscores"])["vocabulary"]


hv = [f(r, "human_vocabulary") for r in g]
ho = [f(r, "human_overall") for r in g]
llm_v = [vocab_llm(r) for r in g]
feat_v = [f(r, "feature_vocab") for r in g]


def z(a):
    a = np.array(a, float)
    return (a - a.mean()) / (a.std() + 1e-9)


print("n graded", len(g))
print(
    "VOCAB spearman: LLM",
    round(spearman(llm_v, hv), 3),
    " features",
    round(spearman(feat_v, hv), 3),
)
for w in (0.3, 0.5, 0.7):
    b = w * z(llm_v) + (1 - w) * z(feat_v)
    print("  blend w_llm=%.1f" % w, round(spearman(b.tolist(), hv), 3))
ai = [f(r, "ai_score") for r in g]
fo = [f(r, "feature_overall") for r in g]
print(
    "OVERALL spearman: LLM",
    round(spearman(ai, ho), 3),
    " features",
    round(spearman(fo, ho), 3),
)
for w in (0.5, 0.7, 0.85):
    b = w * z(ai) + (1 - w) * z(fo)
    print("  blend w_llm=%.2f" % w, round(spearman(b.tolist(), ho), 3))
# CV over prompts for blend weight honesty: choose w on half the prompts, test on other
prompts = sorted({r["prompt"] for r in g})
random.Random(1).shuffle(prompts)
half = set(prompts[: len(prompts) // 2])


def best(sub):
    res = {}
    for w in (0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
        b = w * z([f(r, "ai_score") for r in sub]) + (1 - w) * z(
            [f(r, "feature_overall") for r in sub]
        )
        res[w] = spearman(b.tolist(), [f(r, "human_overall") for r in sub])
    return max(res, key=res.get), res


A = [r for r in g if r["prompt"] in half]
B = [r for r in g if r["prompt"] not in half]
wA, _ = best(A)
wB, _ = best(B)


def evalw(sub, w):
    b = w * z([f(r, "ai_score") for r in sub]) + (1 - w) * z(
        [f(r, "feature_overall") for r in sub]
    )
    return spearman(b.tolist(), [f(r, "human_overall") for r in sub])


print(
    "prompt-split blend: w from A=%.1f -> test on B %.3f (LLM only %.3f); w from B=%.1f -> test on A %.3f (LLM only %.3f)"
    % (wA, evalw(B, wA), evalw(B, 1.0), wB, evalw(A, wB), evalw(A, 1.0))
)
# fairness
print("\nBY GROUP (n, abstain%, spearman LLM vs human overall, mean z-gap AI-human)")
zai = dict(zip(map(id, g), z(ai)))
zh = dict(zip(map(id, g), z(ho)))
for col in ("gender", "race_ethnicity", "ses", "grade"):
    print(col)
    for val in sorted({r[col] for r in rows}):
        allg = [r for r in rows if r[col] == val]
        gg = [r for r in g if r[col] == val]
        if len(allg) < 8:
            continue
        sp = (
            spearman(
                [f(r, "ai_score") for r in gg], [f(r, "human_overall") for r in gg]
            )
            if len(gg) >= 8
            else None
        )
        gap = np.mean([zai[id(r)] - zh[id(r)] for r in gg]) if gg else float("nan")
        print(
            "  %-28s n=%3d abst=%4.1f%% spearman=%s gap=%+.2f"
            % (
                val[:28],
                len(allg),
                100 * (1 - len(gg) / len(allg)),
                "%.2f" % sp if sp is not None else " n/a",
                gap,
            )
        )
# length confound
ln = [int(r["words"]) for r in g]
print(
    "\nspearman(AI score, word count)=%.2f ; spearman(human overall, word count)=%.2f"
    % (spearman(ai, ln), spearman(ho, ln))
)
