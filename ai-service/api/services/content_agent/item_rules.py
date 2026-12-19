"""Item-writing rules checked in code; the prompt is only a request.

The machine-checkable part of Haladyna, Downing and Rodriguez (2002) plus the
app's own widget rules. Blocking problems send an item back to be rewritten;
warnings are for the reviewer. Pure functions over one exercise dict.
"""

from __future__ import annotations

import re

from api.services.cefr_lexicon import lookup
from api.services.content_agent.policies import PRODUCTION_UI_TYPES
from api.services.content_agent.word_sheet import _above_level, _tokens, _uses

RULES_VERSION = "item-rules-v3"

# Types where the learner picks an option; the fill types show buttons when given any.
CHOICE_UI_TYPES = frozenset(
    {
        "multiple_choice",
        "collocation_choice",
        "translation_choice",
        "listen_and_choose",
        "reading_comprehension",
        "vocabulary_flashcard",
        "fill_in_the_blank",
        "dialogue_completion",
        "grammar_correction",
    }
)

# These may also be typed from memory, with no options at all.
TYPED_GAP_UI_TYPES = frozenset({"fill_in_the_blank", "dialogue_completion", "grammar_correction"})
# What the publish gate judges. Pair, arrange, speaking and true/false items are built from
# instructions and dictionary text, which the level rule reads as too hard.
LINT_UI_TYPES = CHOICE_UI_TYPES | {"short_writing_answer"}

# Words of the question itself (passage included) the learner has to read.
MAX_STEM_WORDS = {"A1": 20, "A2": 30, "B1": 40, "B2": 50}
MAX_PASSAGE_WORDS = {"A1": 60, "A2": 80, "B1": 120, "B2": 160}
_LONGEST_STEM, _LONGEST_PASSAGE = 60, 200
# A dialogue carries two turns and often a line of setting.
DIALOGUE_EXTRA_WORDS = 20
# Words above the lesson level, outside the lesson's own words.
MAX_HARD_WORDS = 2
MAX_HARD_WORDS_IN_PASSAGE = 4
# Words the list does not hold. Reviewers tick every warning, so only a pile of them counts.
MAX_UNLISTED_WORDS = 3
KEY_LENGTH_RATIO, KEY_LENGTH_GAP = 1.5, 12

_ABSOLUTE_OPTION = re.compile(
    r"\b(all|none) of (the )?(above|these)\b|\b(both|neither) [A-D] (and|nor) [A-D]\b", re.I
)
_NEGATIVE_STEM = re.compile(r"\b(NOT|EXCEPT)\b|(?i:\b(which|what|who)\b[^.?!]*\b(not|except)\b)")
_ABSOLUTE_WORD = re.compile(r"\b(always|never)\b", re.I)
_ARTICLE_GAP = re.compile(r"\b(a|an)\s+\{blank\}", re.I)
# "{blank}" is the one placeholder the app draws; a model also writes "{doc}" around a word.
_LEFT_PLACEHOLDER = re.compile(r"\{(?!blank\})[^{}]*\}")
_FIRST_LETTERS_HINT = re.compile(r"\bstarts with\b", re.I)
# A typed correction has one answer only when the instruction says what to change:
# "Change 'has' to the right form", "Remove one word", "Use the present simple".
_CORRECTION_SCOPE = re.compile(
    r"\b(change|replace|add|remove|delete|move|swap|use the|correct the (verb|word|form|tense|preposition|spelling)|one word|two words)\b",
    re.I,
)
_IN_ENGLISH = re.compile(r"\bin english\b", re.IGNORECASE)
_QUOTED_TEXT = re.compile(r"(?<![A-Za-z])'.*?'(?![A-Za-z])|\".*?\"|[\u2018\u201c].*?[\u2019\u201d]")
_CONTRACTION = re.compile(r"(n't|'(s|re|ve|ll|d|m))$")
# What the instruction says is not what the item tests.
_INSTRUCTION_WORDS = frozenset(
    "choose select complete translate identify correct incorrect mistake sentence phrase word "
    "option following passage match blank exchange dialogue interviewer".split()
)
# Irregular forms the list holds only as base forms; they are not "unlisted" words.
_IRREGULAR = frozenset(
    "went gone going goes using used children people men women made built shown seen took taken "
    "bought sold felt began fell risen found got told said came saw knew gave left kept paid "
    "cannot gonna its".split()
)


def _normalized(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", str(text).lower()))


def _content_tokens(text: str, targets: list[str]) -> list[str]:
    """Words a level rule may judge: no gap marker, no proper noun, no contraction tail."""
    text = text.replace("{blank}", " ")
    # A capital inside a sentence is a name; one that opens a sentence is not.
    names = set(re.findall(r"(?<![.?!:'\"]\s)(?<!^)(?<!['\"])\b([A-Z][a-z]+)\b", text))
    # Vietnamese text stays whole here and is skipped, not cut into fragments.
    words = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text.lower())
    own = {part for target in targets for part in _tokens(target)}
    tokens = []
    for token in words:
        token = _CONTRACTION.sub("", token) if token.isascii() else ""
        if token and token.capitalize() not in names and token not in own | _INSTRUCTION_WORDS:
            tokens.append(token)
    return tokens


def item_problems(
    item: dict, *, level: str, targets: list[str], typed_ok: bool = False
) -> tuple[list[str], list[str]]:
    """(blocking, warnings) for one exercise. `typed_ok` accepts a gap with no options."""
    ui_type = str(item.get("ui_type") or "")
    question = str(item.get("question") or "")
    answer = str(item.get("correct_answer") or "").strip()
    options = [
        str(option.get("text") if isinstance(option, dict) else option).strip()
        for option in item.get("options") or []
    ]
    passage = ui_type == "reading_comprehension"
    blocking: list[str] = []
    warnings: list[str] = []

    if ui_type in CHOICE_UI_TYPES and (options or not (typed_ok and ui_type in TYPED_GAP_UI_TYPES)):
        if not 3 <= len(options) <= 4:
            blocking.append("needs 3 or 4 options")
        # "teamwork" and "team work" are one answer written twice.
        if len({_normalized(option).replace(" ", "") for option in options}) != len(options):
            blocking.append("two options are the same")
        if options and sum(_normalized(o) == _normalized(answer) for o in options) != 1:
            blocking.append("exactly one option must be the correct_answer")
        if any(_ABSOLUTE_OPTION.search(option) for option in options):
            blocking.append('no "all/none of the above" or "both A and B"')
        if _ARTICLE_GAP.search(question) and len({o[:1].lower() in "aeiou" for o in options if o}) > 1:
            blocking.append('"a/an {blank}" rules options out by their first letter; make every option fit')
        wrong = [o for o in options if _normalized(o) != _normalized(answer)]
        if wrong:
            longest = max(len(o) for o in wrong)
            if len(answer) > longest * KEY_LENGTH_RATIO and len(answer) - longest > KEY_LENGTH_GAP:
                warnings.append("the correct option is much longer than the others")
            if any(_ABSOLUTE_WORD.search(o) for o in wrong):
                warnings.append('"always"/"never" marks a wrong option')

    # Typed from memory and matched exactly: without a hint many words would be right.
    if typed_ok and not options and ui_type in ("fill_in_the_blank", "dialogue_completion"):
        if not _FIRST_LETTERS_HINT.search(question):
            blocking.append("a typed gap needs options or the answer's first letters")

    if typed_ok and not options and ui_type == "grammar_correction":
        if not _CORRECTION_SCOPE.search(_QUOTED_TEXT.sub(" ", question)):
            blocking.append("a typed correction must say which word or tense to change")

    if any(_LEFT_PLACEHOLDER.search(text) for text in (question, *options)):
        blocking.append("only {blank} may stand in braces")

    stem = f" {_normalized(question)} "
    key = _normalized(answer)
    # Short keys ("to", "the") occur in any sentence; a passage is meant to hold its answer.
    if not passage and len(key) > 3 and key not in ("true", "false") and f" {key} " in stem:
        blocking.append("the answer is already written in the question")

    if ui_type == "short_writing_answer" and "{blank}" in question:
        blocking.append("a writing task has no {blank}")
    if ui_type == "short_writing_answer" and not _IN_ENGLISH.search(question):
        blocking.append('a writing task must say "in English"')

    tokens = _tokens(question)
    limit = (
        MAX_PASSAGE_WORDS.get(level, _LONGEST_PASSAGE)
        if passage
        else MAX_STEM_WORDS.get(level, _LONGEST_STEM)
    )
    if ui_type == "dialogue_completion":
        limit += DIALOGUE_EXTRA_WORDS
    if len(tokens) > limit:
        blocking.append(f"the question has {len(tokens)} words; {level} allows {limit}")

    text = " . ".join([question, answer, *options])
    if targets and not any(_uses(_tokens(text), target) for target in targets):
        blocking.append("uses none of the lesson's words")

    # grammar_correction shows wrong forms on purpose, so its options are not judged.
    shown = question if ui_type == "grammar_correction" else " . ".join([question, *options])
    judged = _content_tokens(shown, targets)
    # A translation item mixes in Vietnamese, which reads as unknown English.
    hard = [] if ui_type == "translation_choice" else sorted(set(_above_level(judged, level, "")))
    allowed = MAX_HARD_WORDS_IN_PASSAGE if passage else MAX_HARD_WORDS
    if len(hard) > allowed:
        blocking.append(f"{len(hard)} words above {level}: {', '.join(hard)}")
    unlisted = {t for t in judged if len(t) > 2 and t not in _IRREGULAR and not lookup(t)}
    if len(unlisted) > MAX_UNLISTED_WORDS:
        warnings.append(f"{len(unlisted)} words are not in the CEFR list")

    if _NEGATIVE_STEM.search(question):
        warnings.append("negative question (NOT/EXCEPT)")
    return blocking, warnings


def stem_key(item: dict) -> str:
    """Two items with this key are the same question to a learner."""
    return _normalized(str(item.get("question") or ""))


MIN_WORD_COVERAGE = 0.7
MIN_UI_TYPES = 3


def lesson_problems(exercises: list, targets: list[str]) -> list[str]:
    """What the lesson as a whole lacks. Messages carry counts only."""
    text = " . ".join(
        " . ".join([e.question, e.correct_answer, *map(str, e.options or [])]) for e in exercises
    )
    tokens = _tokens(text)
    used = sum(_uses(tokens, target) for target in targets)
    problems = []
    if targets and used < len(targets) * MIN_WORD_COVERAGE:
        problems.append(f"only {used} of {len(targets)} lesson words are practised")
    if len({e.ui_type for e in exercises}) < MIN_UI_TYPES:
        problems.append(f"fewer than {MIN_UI_TYPES} exercise types")
    if not any(e.ui_type in PRODUCTION_UI_TYPES for e in exercises):
        problems.append("no exercise asks the learner to produce language")
    return problems


def public_reason(problem: str) -> str:
    """The reason without the words: no word-to-level pair leaves this service."""
    return re.sub(r"(\d+ words above \w+):[^;]*", r"\1", problem)


def lint_item(
    item: dict, *, level: str, targets: list[str] | None = None
) -> tuple[list[str], list[str]]:
    """(blocking, warnings) for an exercise of any writer, safe to send outside this service."""
    if item.get("ui_type") not in LINT_UI_TYPES:
        return [], []
    blocking, warnings = item_problems(
        item, level=level, targets=list(targets or []), typed_ok=True
    )
    return [public_reason(problem) for problem in blocking], warnings
