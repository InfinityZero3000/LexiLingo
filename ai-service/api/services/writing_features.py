from __future__ import annotations

import functools
import json
import math
import re
from pathlib import Path

from api.services.cefr_lexicon import LEVELS, lexicon_available, lookup

MODEL_PATH = Path(__file__).with_name("writing_features_v1.json")
FEATURE_NAMES = (
    "log_words",
    "root_ttr",
    "words_per_sentence",
    "listed_share",
    "mean_listed_level",
    "share_b2_plus",
    "share_c1_plus",
    "unlisted_content_share",
    "mean_word_length",
)
MIN_ENGLISH_WORDS = 8
MIN_ENGLISH_SHARE = 0.4

_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_SENTENCE_END = re.compile(r"[.!?]+")
_RANK = {level: index for index, level in enumerate(LEVELS)}
_FUNCTION_WORDS = frozenset(
    "a an the i you he she it we they me him her us them my your his its our their this that "
    "these those is am are was were be been being have has had do does did will would can could "
    "should may might must not no and or but so because if when while to of in on at for with "
    "from by as about into than then there here what which who how why also very just more "
    "most some any all".split()
)


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def english_share(text: str) -> float | None:
    """Share of words that are listed English or function words; None when the list is absent."""
    tokens = words(text)
    if not tokens or not lexicon_available():
        return None
    known = sum(1 for word in tokens if word in _FUNCTION_WORDS or lookup(word))
    return known / len(tokens)


def looks_like_english(text: str) -> bool:
    tokens = words(text)
    if len(tokens) < MIN_ENGLISH_WORDS:
        return True
    share = english_share(text)
    return share is None or share >= MIN_ENGLISH_SHARE


def extract(text: str) -> list[float] | None:
    tokens = words(text)
    if len(tokens) < 20 or not lexicon_available():
        return None
    count = len(tokens)
    levels = [_RANK[level] for word in tokens if (level := lookup(word))]
    sentences = max(1, len(_SENTENCE_END.findall(text)))
    unlisted_content = sum(
        1 for word in tokens if word not in _FUNCTION_WORDS and not lookup(word)
    )
    return [
        math.log(count),
        len(set(tokens)) / math.sqrt(count),
        count / sentences,
        len(levels) / count,
        sum(levels) / len(levels) if levels else 0.0,
        sum(rank >= _RANK["B2"] for rank in levels) / count,
        sum(rank >= _RANK["C1"] for rank in levels) / count,
        unlisted_content / count,
        sum(len(word) for word in tokens) / count,
    ]


@functools.lru_cache(maxsize=1)
def load_model() -> dict[str, object] | None:
    if not MODEL_PATH.exists():
        return None
    model = json.loads(MODEL_PATH.read_text(encoding="utf-8"))
    return model if tuple(model.get("features", ())) == FEATURE_NAMES else None


def predict(text: str, target: str = "vocabulary") -> float | None:
    """Predicted human score (ELLIPSE 1-5 scale) from lexicon features, or None."""
    model = load_model()
    values = extract(text)
    if model is None or values is None or target not in model["targets"]:
        return None
    spec = model["targets"][target]
    z = [(v - m) / s for v, m, s in zip(values, model["means"], model["scales"])]
    raw = spec["intercept"] + sum(c * x for c, x in zip(spec["coefficients"], z))
    return min(5.0, max(1.0, raw))
