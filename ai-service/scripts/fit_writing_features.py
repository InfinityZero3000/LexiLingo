"""Fit the lexicon-feature model on ELLIPSE train and report it on the held-out test split. No LLM calls.

    python scripts/fit_writing_features.py --train train.csv --test test.csv --write
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.services.grader_benchmark import bootstrap_ci, quadratic_weighted_kappa, spearman  # noqa: E402
from api.services.writing_features import FEATURE_NAMES, MODEL_PATH, extract  # noqa: E402

TARGETS = {"vocabulary": "Vocabulary", "overall": "Overall"}
RIDGE = 1.0


def load(path: Path) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    csv.field_size_limit(sys.maxsize)
    rows, ys = [], {name: [] for name in TARGETS}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            try:
                values = extract(row["full_text"])
                scores = {name: float(row[col]) for name, col in TARGETS.items()}
            except (KeyError, ValueError):
                continue
            if values is not None:
                rows.append(values)
                for name, score in scores.items():
                    ys[name].append(score)
    return np.array(rows), {name: np.array(v) for name, v in ys.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    x_train, y_train = load(args.train)
    x_test, y_test = load(args.test)
    means, scales = x_train.mean(0), x_train.std(0) + 1e-9
    design = lambda m: np.hstack([np.ones((len(m), 1)), (m - means) / scales])  # noqa: E731
    model: dict[str, Any] = {
        "version": "writing-features-v1",
        "features": list(FEATURE_NAMES),
        "means": means.tolist(),
        "scales": scales.tolist(),
        "ridge": RIDGE,
        "train_rows": len(x_train),
        "targets": {},
    }
    for name in TARGETS:
        a = design(x_train)
        w = np.linalg.solve(a.T @ a + RIDGE * np.eye(a.shape[1]), a.T @ y_train[name])
        pred = np.clip(design(x_test) @ w, 1, 5)
        pairs = list(zip(pred.tolist(), y_test[name].tolist()))
        interval = bootstrap_ci(pairs, spearman)
        report = {
            "test_rows": len(pred),
            "spearman": spearman(pred.tolist(), y_test[name].tolist()),
            "spearman_ci95": interval,
            "qwk": quadratic_weighted_kappa(
                [round(p) for p in pred], [round(v) for v in y_test[name]]
            ),
            "mae": float(np.abs(pred - y_test[name]).mean()),
        }
        model["targets"][name] = {
            "intercept": float(w[0]),
            "coefficients": w[1:].tolist(),
            "test": report,
        }
        print(name, json.dumps(report))
    if args.write:
        MODEL_PATH.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
        print("wrote", MODEL_PATH)


if __name__ == "__main__":
    main()
