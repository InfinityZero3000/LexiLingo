"""Learning effectiveness evaluation metrics, isomorphic Pre/Post-test bank, and cohort reporting.

Measures real learning outcomes across the LexiLingo + TRACE-CAG + delta-FSRS closed loop:
1. Hake's Normalized Learning Gain: g = (Post% - Pre%) / (100% - Pre%)
2. Effect size (Cohen's d) and non-parametric 95% Bootstrap confidence intervals
3. Error Recurrence Rate (ERR_k) at attempt k = 1, 2, 3... per (user_id, concept_id)
4. delta-FSRS-v3 retention calibration (Brier score between predicted R(t) and observed recall)
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

from app.services.learner_state import (
    SCHEDULE_ONLY_FORMATS,
    LearnerStateSnapshot,
    _retrievability,
    algorithm_for,
    evolve_state,
)

PRE_TEST_TITLE = "LexiLingo Learning Evaluation — Pre-test v1"
POST_TEST_TITLE = "LexiLingo Learning Evaluation — Post-test v1"


@dataclass(frozen=True, slots=True)
class IsomorphicConceptPair:
    concept_id: str
    cefr_level: str
    skill: str
    pre_prompt: str
    pre_options: tuple[str, str, str, str]
    pre_answer: str
    post_prompt: str
    post_options: tuple[str, str, str, str]
    post_answer: str
    explanation: str


ISOMORPHIC_CONCEPT_PAIRS: tuple[IsomorphicConceptPair, ...] = (
    IsomorphicConceptPair(
        concept_id="grammar.articles",
        cefr_level="A1",
        skill="grammar",
        pre_prompt="Choose the correct article: 'She waited for ___ hour at the station.'",
        pre_options=("a", "an", "the", "—"),
        pre_answer="an",
        post_prompt="Choose the correct article: 'It is ___ honor to meet your professor.'",
        post_options=("a", "an", "the", "—"),
        post_answer="an",
        explanation="Use 'an' before words starting with a silent 'h' and vowel sound.",
    ),
    IsomorphicConceptPair(
        concept_id="grammar.present_simple_3sg",
        cefr_level="A1",
        skill="grammar",
        pre_prompt="Choose the correct verb form: 'My brother ___ to work by bus every morning.'",
        pre_options=("go", "goes", "going", "gone"),
        pre_answer="goes",
        post_prompt="Choose the correct verb form: 'Anna ___ English vocabulary every evening.'",
        post_options=("study", "studies", "studying", "studied"),
        post_answer="studies",
        explanation="Third-person singular subjects in simple present require -s/-es/-ies.",
    ),
    IsomorphicConceptPair(
        concept_id="grammar.past_simple_irregular",
        cefr_level="A2",
        skill="grammar",
        pre_prompt="Choose the correct past form: 'Yesterday, they ___ a train to Da Nang.'",
        pre_options=("take", "took", "taken", "taking"),
        pre_answer="took",
        post_prompt="Choose the correct past form: 'Last week, she ___ a clear report for the team.'",
        post_options=("write", "wrote", "written", "writing"),
        post_answer="wrote",
        explanation="Completed past actions with definite time markers use simple past.",
    ),
    IsomorphicConceptPair(
        concept_id="grammar.present_perfect_vs_past",
        cefr_level="B1",
        skill="grammar",
        pre_prompt="Choose the correct form: 'I ___ in Ho Chi Minh City since 2022.'",
        pre_options=("lived", "have lived", "am living", "live"),
        pre_answer="have lived",
        post_prompt="Choose the correct form: 'She ___ three courses on LexiLingo so far.'",
        post_options=("completed", "has completed", "completes", "is completing"),
        post_answer="has completed",
        explanation="Actions continuing up to the present ('since', 'so far') take present perfect.",
    ),
    IsomorphicConceptPair(
        concept_id="grammar.modals_obligation",
        cefr_level="A2",
        skill="grammar",
        pre_prompt="Choose the correct modal: 'Passengers ___ fasten their seatbelts during takeoff.'",
        pre_options=("must", "might", "could", "would"),
        pre_answer="must",
        post_prompt="Choose the correct modal: 'Applicants ___ submit the form before Friday.'",
        post_options=("must", "may", "might", "could"),
        post_answer="must",
        explanation="'Must' expresses strong obligation or mandatory rules.",
    ),
    IsomorphicConceptPair(
        concept_id="grammar.comparatives",
        cefr_level="A2",
        skill="grammar",
        pre_prompt="Choose the correct comparative: 'This exercise is ___ than the previous one.'",
        pre_options=("more easier", "easier", "easiest", "as easy"),
        pre_answer="easier",
        post_prompt="Choose the correct comparative: 'Today's reading passage is ___ than yesterday's.'",
        post_options=("more shorter", "shorter", "shortest", "as short"),
        post_answer="shorter",
        explanation="Two-syllable adjectives ending in -y or one-syllable adjectives take -er, never double comparatives.",
    ),
    IsomorphicConceptPair(
        concept_id="grammar.conditionals_first",
        cefr_level="B1",
        skill="grammar",
        pre_prompt="Choose the correct verb form: 'If it ___ tomorrow, we will study online.'",
        pre_options=("rains", "will rain", "rained", "raining"),
        pre_answer="rains",
        post_prompt="Choose the correct verb form: 'If you ___ daily, your speaking score will improve.'",
        post_options=("practice", "will practice", "practiced", "practicing"),
        post_answer="practice",
        explanation="In first conditional sentences, the 'if' clause takes simple present.",
    ),
    IsomorphicConceptPair(
        concept_id="grammar.passive_voice",
        cefr_level="B1",
        skill="grammar",
        pre_prompt="Choose the correct passive form: 'The final draft ___ by the content reviewer yesterday.'",
        pre_options=("approved", "was approved", "is approving", "has approving"),
        pre_answer="was approved",
        post_prompt="Choose the correct passive form: 'All answers ___ on the server before scoring.'",
        post_options=("verify", "are verified", "verifying", "have verifying"),
        post_answer="are verified",
        explanation="Passive voice uses 'be + past participle' matching tense and subject number.",
    ),
    IsomorphicConceptPair(
        concept_id="vocab.collocation_make_do",
        cefr_level="A2",
        skill="vocabulary",
        pre_prompt="Choose the correct collocation: 'Don't worry if you ___ a mistake while speaking.'",
        pre_options=("do", "make", "take", "get"),
        pre_answer="make",
        post_prompt="Choose the correct collocation: 'She needs to ___ a decision before Monday.'",
        post_options=("do", "make", "have", "keep"),
        post_answer="make",
        explanation="Standard English collocations: 'make a mistake', 'make a decision'.",
    ),
    IsomorphicConceptPair(
        concept_id="vocab.travel_accommodation",
        cefr_level="A2",
        skill="vocabulary",
        pre_prompt="Choose the word that fits best: 'We booked our hotel ___ two weeks before the trip.'",
        pre_options=("reservation", "prescription", "subscription", "instruction"),
        pre_answer="reservation",
        post_prompt="Choose the word that fits best: 'Please confirm your flight ___ at the check-in desk.'",
        post_options=("reservation", "decoration", "celebration", "publication"),
        post_answer="reservation",
        explanation="'Reservation' refers to an arrangement to have a room or seat held for you.",
    ),
    IsomorphicConceptPair(
        concept_id="vocab.work_deadline",
        cefr_level="B1",
        skill="vocabulary",
        pre_prompt="Choose the correct word: 'The engineering team worked late to meet the project ___.'",
        pre_options=("deadline", "headline", "guideline", "coastline"),
        pre_answer="deadline",
        post_prompt="Choose the correct word: 'All thesis reports must be uploaded before the submission ___.'",
        post_options=("deadline", "sideline", "outline", "borderline"),
        post_answer="deadline",
        explanation="'Meet/before a deadline' means finishing before the final time limit.",
    ),
    IsomorphicConceptPair(
        concept_id="vocab.education_curriculum",
        cefr_level="B1",
        skill="vocabulary",
        pre_prompt="Choose the best word: 'The course ___ covers six CEFR levels from A1 to C2.'",
        pre_options=("curriculum", "aquarium", "stadium", "auditorium"),
        pre_answer="curriculum",
        post_prompt="Choose the best word: 'Speaking practice is now integrated into the school ___.'",
        post_options=("curriculum", "museum", "podium", "symposium"),
        post_answer="curriculum",
        explanation="'Curriculum' denotes the subjects and structured content comprising a course of study.",
    ),
    IsomorphicConceptPair(
        concept_id="vocab.environment_sustainable",
        cefr_level="B2",
        skill="vocabulary",
        pre_prompt="Choose the best word: 'Solar and wind power are examples of ___ energy sources.'",
        pre_options=("sustainable", "temporary", "artificial", "fragile"),
        pre_answer="sustainable",
        post_prompt="Choose the best word: 'The city adopted a ___ transport plan to reduce emissions.'",
        post_options=("sustainable", "hesitant", "redundant", "negligible"),
        post_answer="sustainable",
        explanation="'Sustainable' means able to be maintained long-term without depleting resources.",
    ),
    IsomorphicConceptPair(
        concept_id="vocab.technology_innovation",
        cefr_level="B2",
        skill="vocabulary",
        pre_prompt="Choose the best word: 'Continuous ___ in speech recognition helps language learners.'",
        pre_options=("innovation", "imitation", "isolation", "hesitation"),
        pre_answer="innovation",
        post_prompt="Choose the best word: 'The lab received an award for technological ___ in education.'",
        post_options=("innovation", "limitation", "obligation", "confusion"),
        post_answer="innovation",
        explanation="'Innovation' refers to introducing new methods, ideas, or technology.",
    ),
    IsomorphicConceptPair(
        concept_id="vocab.health_symptom",
        cefr_level="B2",
        skill="vocabulary",
        pre_prompt="Choose the best word: 'A high fever is a common ___ of the seasonal flu.'",
        pre_options=("symptom", "custom", "phantom", "ransom"),
        pre_answer="symptom",
        post_prompt="Choose the best word: 'Fatigue and headache can be an early ___ of dehydration.'",
        post_options=("symptom", "symbol", "system", "synonym"),
        post_answer="symptom",
        explanation="'Symptom' is a physical or mental feature indicating a condition or illness.",
    ),
)


# ── Typed (production) items: one per concept per form ───────────────────────
# Four-option MCQ alone lets a guesser score 25%, which caps how reliable a
# 15-item paper can be and so attenuates any effect it measures. A typed item
# cannot be guessed. Vocabulary items show the first letters (``prefix``) so
# exactly one word fits: "d___" also admitted "date", "s___" admitted "sign".


@dataclass(frozen=True, slots=True)
class ProductionItem:
    prompt: str
    accepted: tuple[str, ...]
    prefix: str = ""


PRODUCTION_ITEMS: dict[str, tuple[ProductionItem, ProductionItem]] = {
    "grammar.articles": (
        ProductionItem("Type the missing article: 'It takes ___ hour to get there by bus.'", ("an",)),
        ProductionItem("Type the missing article: 'Please wait here for ___ hour or two.'", ("an",)),
    ),
    "grammar.present_simple_3sg": (
        ProductionItem("Type the correct form of the verb: 'My sister ___ (watch) the news every evening.'", ("watches",)),
        ProductionItem("Type the correct form of the verb: 'Our teacher ___ (fix) the projector before every class.'", ("fixes",)),
    ),
    "grammar.past_simple_irregular": (
        ProductionItem("Type the correct form of the verb: 'Last summer we ___ (fly) to Singapore.'", ("flew",)),
        ProductionItem("Type the correct form of the verb: 'Yesterday he ___ (buy) a new laptop.'", ("bought",)),
    ),
    "grammar.present_perfect_vs_past": (
        ProductionItem(
            "Type the correct form of the verb: 'We ___ (know) each other since primary school.'",
            ("have known", "'ve known"),
        ),
        ProductionItem(
            "Type the correct form of the verb: 'She ___ (work) at this company since 2021.'",
            ("has worked", "'s worked", "has been working", "'s been working"),
        ),
    ),
    "grammar.modals_obligation": (
        ProductionItem(
            "Type one modal verb: 'You ___ wear a helmet on a motorbike. It is the law.'",
            ("must",),
        ),
        ProductionItem(
            "Type one modal verb: 'Students ___ show their ID card to enter the exam room. It is required.'",
            ("must",),
        ),
    ),
    "grammar.comparatives": (
        ProductionItem("Type the correct form of the adjective: 'This bag is ___ (heavy) than mine.'", ("heavier",)),
        ProductionItem("Type the correct form of the adjective: 'Saturday is usually ___ (busy) than Monday at the café.'", ("busier",)),
    ),
    "grammar.conditionals_first": (
        ProductionItem("Type the correct form of the verb: 'If it ___ (snow) tonight, the roads will be dangerous.'", ("snows",)),
        ProductionItem("Type the correct form of the verb: 'If he ___ (miss) the bus, he will be late for work.'", ("misses",)),
    ),
    "grammar.passive_voice": (
        ProductionItem("Type the correct form of the verb: 'The contract ___ (sign) by both companies last week.'", ("was signed",)),
        ProductionItem("Type the correct form of the verb: 'These cars ___ (make) in Japan every year.'", ("are made",)),
    ),
    "vocab.collocation_make_do": (
        ProductionItem("Type the missing verb: 'Could you ___ me a favour and close the window?'", ("do",)),
        ProductionItem("Type the missing verb: 'I usually ___ the housework on Sunday mornings.'", ("do",)),
    ),
    "vocab.travel_accommodation": (
        ProductionItem("Complete the word: 'I'd like to make a res___ for two nights, please.'", ("reservation",), "res"),
        ProductionItem("Complete the word: 'Your table res___ is confirmed for 7 p.m.'", ("reservation",), "res"),
    ),
    "vocab.work_deadline": (
        ProductionItem("Complete the word: 'The dead___ for the sales report is Friday at noon.'", ("deadline",), "dead"),
        ProductionItem("Complete the word: 'We missed the dead___, so the client was unhappy.'", ("deadline",), "dead"),
    ),
    "vocab.education_curriculum": (
        ProductionItem("Complete the word: 'History is a compulsory subject in the national curri___.'", ("curriculum",), "curri"),
        ProductionItem("Complete the word: 'The university updated its curri___ to include AI ethics.'", ("curriculum",), "curri"),
    ),
    "vocab.environment_sustainable": (
        ProductionItem("Complete the word: 'Cycling to work is a more sustain___ way to travel than driving.'", ("sustainable",), "sustain"),
        ProductionItem("Complete the word: 'The company wants a sustain___ supply chain with less waste.'", ("sustainable",), "sustain"),
    ),
    "vocab.technology_innovation": (
        ProductionItem("Complete the word: 'The startup won a prize for inno___ in online education.'", ("innovation",), "inno"),
        ProductionItem("Complete the word: 'Constant inno___ keeps the company ahead of its rivals.'", ("innovation",), "inno"),
    ),
    "vocab.health_symptom": (
        ProductionItem("Complete the word: 'A sore throat is often the first sym___ of a cold.'", ("symptom",), "sym"),
        ProductionItem("Complete the word: 'Tell the doctor about every sym___ you have noticed.'", ("symptom",), "sym"),
    ),
}


def _normalize_typed(text: str) -> str:
    cleaned = text.strip().lower().replace("\u2019", "'").replace("\u2018", "'")
    cleaned = cleaned.strip(" .!?,;:\"")
    return " ".join(cleaned.split())


def grade_production(item: ProductionItem, response: str | None) -> bool:
    """Exact match after normalisation; a learner may type the whole word or only its ending."""
    if not response:
        return False
    answer = _normalize_typed(response)
    accepted = {_normalize_typed(a) for a in item.accepted}
    return answer in accepted or (bool(item.prefix) and item.prefix + answer in accepted)


@dataclass(frozen=True, slots=True)
class LearnerEvalRecord:
    user_id: str
    cohort: str  # "treatment" or "control"
    pre_score_pct: float
    post_score_pct: float
    delayed_post_score_pct: float | None = None


@dataclass(frozen=True, slots=True)
class ObservationTrace:
    user_id: str
    concept_id: str
    outcome: str  # "correct" or "incorrect"
    confidence: float
    observed_at: datetime
    question_format: str | None = None
    source: str | None = None


@dataclass(frozen=True, slots=True)
class GroupStats:
    cohort: str
    n_learners: int
    pre_mean: float
    post_mean: float
    gain_pct_mean: float
    hake_g_mean: float
    hake_g_ci95_low: float
    hake_g_ci95_high: float


def normalized_learning_gain(
    pre_score_pct: float,
    post_score_pct: float,
    max_score_pct: float = 100.0,
) -> float:
    """Compute Hake's (1998) individual normalized learning gain g.

    For learners below ceiling (pre < max), g = (post - pre) / (max - pre).
    When post < pre, uses the symmetric negative normalized change (Marx & Cummings, 2007):
    (post - pre) / pre, keeping values bounded in [-1.0, 1.0].
    """
    if not (0.0 <= pre_score_pct <= max_score_pct and 0.0 <= post_score_pct <= max_score_pct):
        raise ValueError("Scores must lie within [0, max_score_pct]")
    diff = post_score_pct - pre_score_pct
    if abs(diff) < 1e-9:
        return 0.0
    if diff > 0:
        denom = max_score_pct - pre_score_pct
        return 1.0 if denom <= 1e-9 else max(-1.0, min(1.0, diff / denom))
    return -1.0 if pre_score_pct <= 1e-9 else max(-1.0, min(1.0, diff / pre_score_pct))


def cohens_d(treatment: Sequence[float], control: Sequence[float]) -> float:
    """Compute pooled-SD Cohen's d between treatment and control samples."""
    n1, n2 = len(treatment), len(control)
    if n1 < 2 or n2 < 2:
        raise ValueError("Each group must contain at least 2 observations for Cohen's d")
    m1 = sum(treatment) / n1
    m2 = sum(control) / n2
    v1 = sum((x - m1) ** 2 for x in treatment) / (n1 - 1)
    v2 = sum((x - m2) ** 2 for x in control) / (n2 - 1)
    pooled_var = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2)
    if pooled_var <= 1e-12:
        return 0.0
    return (m1 - m2) / math.sqrt(pooled_var)


def bootstrap_mean_ci(
    values: Sequence[float],
    n_boot: int = 5000,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Return (mean, ci95_low, ci95_high) using percentile bootstrap."""
    if not values:
        raise ValueError("values must be non-empty")
    n = len(values)
    mean_val = sum(values) / n
    if n == 1:
        return mean_val, mean_val, mean_val
    rng = random.Random(seed)
    means = sorted(
        sum(values[rng.randrange(n)] for _ in range(n)) / n
        for _ in range(n_boot)
    )
    low_idx = max(0, int(0.025 * n_boot))
    high_idx = min(n_boot - 1, int(0.975 * n_boot))
    return mean_val, means[low_idx], means[high_idx]


def bootstrap_diff_ci(
    treatment: Sequence[float],
    control: Sequence[float],
    n_boot: int = 5000,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Return (mean_diff, ci95_low, ci95_high) for mean(treatment) - mean(control)."""
    if not treatment or not control:
        raise ValueError("Both groups must be non-empty")
    n1, n2 = len(treatment), len(control)
    obs_diff = (sum(treatment) / n1) - (sum(control) / n2)
    rng = random.Random(seed)
    diffs = sorted(
        (sum(treatment[rng.randrange(n1)] for _ in range(n1)) / n1)
        - (sum(control[rng.randrange(n2)] for _ in range(n2)) / n2)
        for _ in range(n_boot)
    )
    return obs_diff, diffs[int(0.025 * n_boot)], diffs[int(0.975 * n_boot)]


@dataclass(frozen=True, slots=True)
class AncovaResult:
    adjusted_diff: float
    ci95_low: float
    ci95_high: float
    pre_slope: float
    cohens_d_adjusted: float


def _ols_treatment_effect(rows: Sequence[tuple[float, float, float]]) -> tuple[float, float]:
    """OLS post = b0 + b1*treat + b2*pre; returns (b1, b2). Solved from the 3x3 normal equations."""
    xs = [(1.0, t, pre) for t, pre, _ in rows]
    ys = [post for *_, post in rows]
    a = [[sum(x[i] * x[j] for x in xs) for j in range(3)] for i in range(3)]
    b = [sum(x[i] * y for x, y in zip(xs, ys, strict=True)) for i in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            raise ValueError("Design matrix is singular (no pre-test variance or one group only)")
        a[col], a[piv], b[col], b[piv] = a[piv], a[col], b[piv], b[col]
        for r in range(3):
            if r != col:
                f = a[r][col] / a[col][col]
                a[r] = [v - f * w for v, w in zip(a[r], a[col], strict=True)]
                b[r] -= f * b[col]
    coef = [b[i] / a[i][i] for i in range(3)]
    return coef[1], coef[2]


def ancova_treatment_effect(
    records: Sequence[LearnerEvalRecord], n_boot: int = 2000, seed: int = 42
) -> AncovaResult:
    """Post-test difference between arms adjusted for the pre-test (ANCOVA).

    Comparing raw gains lets chance pre-test imbalance leak into the effect;
    regressing the post-test on the pre-test removes it and, because the pre-test
    explains part of the post-test variance, gives a tighter interval than the
    gain-score comparison with the same learners. The CI resamples learners
    within each arm.
    """
    rows = [(1.0 if r.cohort == "treatment" else 0.0, r.pre_score_pct, r.post_score_pct) for r in records]
    t_rows = [r for r in rows if r[0] == 1.0]
    c_rows = [r for r in rows if r[0] == 0.0]
    if len(t_rows) < 2 or len(c_rows) < 2:
        raise ValueError("ANCOVA needs at least 2 learners per arm")
    diff, slope = _ols_treatment_effect(rows)
    rng = random.Random(seed)
    boots = []
    for _ in range(n_boot):
        sample = [rng.choice(t_rows) for _ in t_rows] + [rng.choice(c_rows) for _ in c_rows]
        try:
            boots.append(_ols_treatment_effect(sample)[0])
        except ValueError:
            continue
    boots.sort()
    low = boots[int(0.025 * len(boots))] if boots else diff
    high = boots[min(len(boots) - 1, int(0.975 * len(boots)))] if boots else diff
    posts_t = [p for *_, p in t_rows]
    posts_c = [p for *_, p in c_rows]
    m_t, m_c = sum(posts_t) / len(posts_t), sum(posts_c) / len(posts_c)
    pooled = (
        (sum((x - m_t) ** 2 for x in posts_t) + sum((x - m_c) ** 2 for x in posts_c))
        / (len(posts_t) + len(posts_c) - 2)
    )
    d_adj = diff / math.sqrt(pooled) if pooled > 1e-12 else 0.0
    return AncovaResult(round(diff, 3), round(low, 3), round(high, 3), round(slope, 4), round(d_adj, 3))



def error_recurrence_by_attempt(
    traces: Sequence[ObservationTrace],
    max_k: int = 4,
) -> dict[int, float]:
    """Compute Error Recurrence Rate ERR_k at exposure k = 1..max_k per (user, concept)."""
    grouped: dict[tuple[str, str], list[ObservationTrace]] = defaultdict(list)
    for t in traces:
        grouped[(t.user_id, t.concept_id)].append(t)

    errors_at_k: dict[int, list[int]] = defaultdict(list)
    for seq in grouped.values():
        ordered = sorted(seq, key=lambda x: x.observed_at)
        for idx, item in enumerate(ordered[:max_k], start=1):
            errors_at_k[idx].append(1 if item.outcome == "incorrect" else 0)

    return {
        k: round(sum(vals) / len(vals), 4)
        for k, vals in sorted(errors_at_k.items())
        if vals
    }


# "exercise" is client-reported and, on a learning concept, miss-only (pronunciation); games write only "game_lapse".
OBJECTIVE_SOURCES = frozenset({"lesson_answer"})
NON_LEARNING_PREFIXES = ("eval:", "skill:")


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


@dataclass(frozen=True, slots=True)
class DelayedRetention:
    n: int
    correct: int
    rate: float | None
    ci_low: float | None
    ci_high: float | None
    unknown: int
    learners: int


def _delayed_items(
    traces: Sequence[ObservationTrace], min_gap_days: float, since: datetime | None
) -> Iterator[tuple[datetime, str, bool | None]]:
    """Yield (observed_at, user_id, correct) per counted review; correct is None when the source is unknown."""
    gap = timedelta(days=min_gap_days)
    grouped: dict[tuple[str, str], list[ObservationTrace]] = defaultdict(list)
    for t in traces:
        if not t.concept_id.startswith(NON_LEARNING_PREFIXES):
            grouped[(t.user_id, t.concept_id)].append(t)
    for seq in grouped.values():
        ordered = sorted(seq, key=lambda x: x.observed_at)
        for prev, cur in zip(ordered, ordered[1:], strict=False):
            if cur.observed_at - prev.observed_at < gap or (since and cur.observed_at < since):
                continue
            if cur.source is None:
                yield cur.observed_at, cur.user_id, None
            elif cur.question_format != "self_grade" and cur.source in OBJECTIVE_SOURCES:
                yield cur.observed_at, cur.user_id, cur.outcome == "correct"


def _summarise(items: Sequence[tuple[str, bool | None]]) -> DelayedRetention:
    counted = [(u, c) for u, c in items if c is not None]
    n, correct = len(counted), sum(c for _, c in counted)
    learners = len({u for u, _ in counted})
    if n == 0:
        return DelayedRetention(0, 0, None, None, None, len(items), 0)
    low, high = wilson_interval(correct, n)
    return DelayedRetention(n, correct, correct / n, low, high, len(items) - n, learners)


def delayed_retention(
    traces: Sequence[ObservationTrace], min_gap_days: float = 7.0, since: datetime | None = None
) -> DelayedRetention:
    """Share of concepts still answered correctly on an objectively graded review >= min_gap_days after the previous observation.

    ``since`` limits which reviews count, not which earlier observations set the gap.
    """
    return _summarise([(u, ok) for _, u, ok in _delayed_items(traces, min_gap_days, since)])


def awaiting_delayed_review(
    traces: Sequence[ObservationTrace], now: datetime, min_gap_days: float = 7.0
) -> int:
    """Concepts seen less than min_gap_days ago: a review now would not count, so they are not missing data."""
    last: dict[tuple[str, str], datetime] = {}
    for t in traces:
        if not t.concept_id.startswith(NON_LEARNING_PREFIXES):
            key = (t.user_id, t.concept_id)
            last[key] = max(last.get(key, t.observed_at), t.observed_at)
    return sum(1 for at in last.values() if now - at < timedelta(days=min_gap_days))


def weekly_delayed_retention(
    traces: Sequence[ObservationTrace], min_gap_days: float = 7.0, since: datetime | None = None
) -> list[tuple[date, DelayedRetention]]:
    weeks: dict[date, list[tuple[str, bool | None]]] = defaultdict(list)
    for at, user, ok in _delayed_items(traces, min_gap_days, since):
        day = at.date()
        weeks[day - timedelta(days=day.weekday())].append((user, ok))
    return [(week, _summarise(items)) for week, items in sorted(weeks.items())]


def error_recurrence_after_first_error(
    traces: Sequence[ObservationTrace],
    max_k: int = 4,
) -> dict[int, float]:
    """P(error at exposure k | error at exposure 1), k = 2..max_k.

    The unconditional ERR_k mixes concepts the learner already knew with ones
    they got wrong; only the conditional rate asks whether a mistake, once
    made, keeps coming back.
    """
    grouped: dict[tuple[str, str], list[ObservationTrace]] = defaultdict(list)
    for t in traces:
        grouped[(t.user_id, t.concept_id)].append(t)

    errors_at_k: dict[int, list[int]] = defaultdict(list)
    for seq in grouped.values():
        ordered = sorted(seq, key=lambda x: x.observed_at)
        if ordered[0].outcome != "incorrect":
            continue
        for idx, item in enumerate(ordered[1:max_k], start=2):
            errors_at_k[idx].append(1 if item.outcome == "incorrect" else 0)
    return {k: round(sum(v) / len(v), 4) for k, v in sorted(errors_at_k.items()) if v}


PREDICTORS = ("fsrs_retrievability", "mastery_decayed", "running_accuracy")
_LOG_EPS = 1e-6


@dataclass(frozen=True, slots=True)
class ReliabilityBin:
    lower: float
    upper: float
    n: int
    mean_predicted: float
    observed_rate: float


@dataclass(frozen=True, slots=True)
class PredictorScore:
    name: str
    brier: float
    brier_skill: float
    log_loss: float
    ece: float
    bins: tuple[ReliabilityBin, ...]


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    n_predictions: int
    n_series: int
    base_rate: float
    brier_reference: float
    predictors: tuple[PredictorScore, ...]

    def score(self, name: str) -> PredictorScore:
        return next(p for p in self.predictors if p.name == name)


def _replay_predictions(traces: Sequence[ObservationTrace]) -> tuple[dict[str, list[float]], list[float], int]:
    """Predict each review from history only, before ``evolve_state`` sees its outcome."""
    grouped: dict[tuple[str, str], list[ObservationTrace]] = defaultdict(list)
    for t in traces:
        grouped[(t.user_id, t.concept_id)].append(t)

    preds: dict[str, list[float]] = {name: [] for name in PREDICTORS}
    ys: list[float] = []
    for seq in grouped.values():
        snap = LearnerStateSnapshot()
        for item in sorted(seq, key=lambda x: x.observed_at):
            if snap.attempt_count > 0 and snap.last_interacted_at is not None:
                elapsed = max(0.0, (item.observed_at - snap.last_interacted_at).total_seconds() / 86_400.0)
                r = _retrievability(elapsed, snap.stability_days)
                preds["fsrs_retrievability"].append(r)
                preds["mastery_decayed"].append(max(0.0, min(1.0, snap.mastery_probability * r)))
                preds["running_accuracy"].append((snap.correct_count + 1) / (snap.attempt_count + 2))
                ys.append(1.0 if item.outcome == "correct" else 0.0)
            snap = evolve_state(
                snap, item.outcome, item.confidence, item.observed_at,
                algorithm=algorithm_for(item.concept_id),
                schedule_only=item.question_format in SCHEDULE_ONLY_FORMATS,
            )
    return preds, ys, len(grouped)


def _reliability_bins(p: Sequence[float], y: Sequence[float], n_bins: int) -> tuple[ReliabilityBin, ...]:
    buckets: list[list[tuple[float, float]]] = [[] for _ in range(n_bins)]
    for pi, yi in zip(p, y, strict=True):
        buckets[min(n_bins - 1, int(pi * n_bins))].append((pi, yi))
    return tuple(
        ReliabilityBin(
            lower=round(i / n_bins, 3),
            upper=round((i + 1) / n_bins, 3),
            n=len(b),
            mean_predicted=round(sum(x for x, _ in b) / len(b), 4),
            observed_rate=round(sum(v for _, v in b) / len(b), 4),
        )
        for i, b in enumerate(buckets)
        if b
    )


def evaluate_calibration(traces: Sequence[ObservationTrace], n_bins: int = 10) -> CalibrationReport:
    """Score the scheduler's recall predictions against reviews it had not yet seen.

    A Brier score alone cannot say whether a model is good: 0.20 is excellent
    when the outcome is a coin flip and poor when 90% of answers are correct.
    So every predictor is also scored against the climatology reference
    (always predict the observed base rate) as a Brier skill score, and the
    model must beat ``running_accuracy`` — the learner's own past hit rate on
    that concept — to show it knows anything a tally does not.
    """
    preds, ys, n_series = _replay_predictions(traces)
    n = len(ys)
    if n == 0:
        return CalibrationReport(0, n_series, 0.0, 0.0, ())
    base = sum(ys) / n
    ref = sum((base - y) ** 2 for y in ys) / n
    scores = []
    for name in PREDICTORS:
        p = preds[name]
        brier = sum((pi - yi) ** 2 for pi, yi in zip(p, ys, strict=True)) / n
        ll = -sum(
            yi * math.log(min(1 - _LOG_EPS, max(_LOG_EPS, pi)))
            + (1 - yi) * math.log(min(1 - _LOG_EPS, max(_LOG_EPS, 1 - pi)))
            for pi, yi in zip(p, ys, strict=True)
        ) / n
        bins = _reliability_bins(p, ys, n_bins)
        ece = sum(b.n * abs(b.mean_predicted - b.observed_rate) for b in bins) / n
        scores.append(
            PredictorScore(
                name=name,
                brier=round(brier, 4),
                brier_skill=round(1.0 - brier / ref, 4) if ref > 1e-12 else 0.0,
                log_loss=round(ll, 4),
                ece=round(ece, 4),
                bins=bins,
            )
        )
    return CalibrationReport(n, n_series, round(base, 4), round(ref, 4), tuple(scores))


def evaluate_fsrs_calibration(traces: Sequence[ObservationTrace]) -> float:
    """Brier score of the raw FSRS retrievability; kept for existing callers."""
    report = evaluate_calibration(traces)
    return report.score("fsrs_retrievability").brier if report.n_predictions else 0.0


@dataclass(frozen=True, slots=True)
class CohortComparisonReport:
    treatment: GroupStats
    control: GroupStats
    delta_hake_g: float
    delta_hake_g_ci95_low: float
    delta_hake_g_ci95_high: float
    cohens_d_hake_g: float
    cohens_d_post: float
    err_by_attempt_treatment: dict[int, float]
    err_by_attempt_control: dict[int, float]
    fsrs_brier_score: float
    # "simulated" or "observed": a report must say which, because a simulated
    # result only shows what its assumptions imply.
    data_source: str = "observed"
    treatment_label: str = "Treatment"
    control_label: str = "Control"
    err_after_error_treatment: dict[int, float] = field(default_factory=dict)
    err_after_error_control: dict[int, float] = field(default_factory=dict)
    calibration: CalibrationReport | None = None
    ancova: AncovaResult | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def build_group_stats(cohort: str, records: Sequence[LearnerEvalRecord], seed: int = 42) -> GroupStats:
    if not records:
        raise ValueError(f"No records for cohort {cohort}")
    n = len(records)
    pre_mean = sum(r.pre_score_pct for r in records) / n
    post_mean = sum(r.post_score_pct for r in records) / n
    gain_mean = post_mean - pre_mean
    g_vals = [normalized_learning_gain(r.pre_score_pct, r.post_score_pct) for r in records]
    g_mean, ci_low, ci_high = bootstrap_mean_ci(g_vals, seed=seed)
    return GroupStats(
        cohort=cohort,
        n_learners=n,
        pre_mean=round(pre_mean, 2),
        post_mean=round(post_mean, 2),
        gain_pct_mean=round(gain_mean, 2),
        hake_g_mean=round(g_mean, 4),
        hake_g_ci95_low=round(ci_low, 4),
        hake_g_ci95_high=round(ci_high, 4),
    )


def evaluate_cohort_comparison(
    records: Sequence[LearnerEvalRecord],
    treatment_traces: Sequence[ObservationTrace],
    control_traces: Sequence[ObservationTrace],
    seed: int = 42,
    *,
    data_source: str = "observed",
    treatment_label: str = "Treatment",
    control_label: str = "Control",
) -> CohortComparisonReport:
    if data_source not in {"observed", "simulated"}:
        raise ValueError("data_source must be 'observed' or 'simulated'")
    t_recs = [r for r in records if r.cohort == "treatment"]
    c_recs = [r for r in records if r.cohort == "control"]
    t_stats = build_group_stats("treatment", t_recs, seed=seed)
    c_stats = build_group_stats("control", c_recs, seed=seed)

    t_g = [normalized_learning_gain(r.pre_score_pct, r.post_score_pct) for r in t_recs]
    c_g = [normalized_learning_gain(r.pre_score_pct, r.post_score_pct) for r in c_recs]
    diff_g, diff_low, diff_high = bootstrap_diff_ci(t_g, c_g, seed=seed)

    d_g = cohens_d(t_g, c_g)
    d_post = cohens_d([r.post_score_pct for r in t_recs], [r.post_score_pct for r in c_recs])

    all_traces = list(treatment_traces) + list(control_traces)
    calibration = evaluate_calibration(all_traces)
    brier = calibration.score("fsrs_retrievability").brier if calibration.n_predictions else 0.0

    return CohortComparisonReport(
        treatment=t_stats,
        control=c_stats,
        delta_hake_g=round(diff_g, 4),
        delta_hake_g_ci95_low=round(diff_low, 4),
        delta_hake_g_ci95_high=round(diff_high, 4),
        cohens_d_hake_g=round(d_g, 3),
        cohens_d_post=round(d_post, 3),
        err_by_attempt_treatment=error_recurrence_by_attempt(treatment_traces),
        err_by_attempt_control=error_recurrence_by_attempt(control_traces),
        fsrs_brier_score=brier,
        data_source=data_source,
        treatment_label=treatment_label,
        control_label=control_label,
        err_after_error_treatment=error_recurrence_after_first_error(treatment_traces),
        err_after_error_control=error_recurrence_after_first_error(control_traces),
        calibration=calibration,
        ancova=_ancova_or_none(records, seed),
    )


def _ancova_or_none(records: Sequence[LearnerEvalRecord], seed: int) -> AncovaResult | None:
    try:
        return ancova_treatment_effect(records, seed=seed)
    except ValueError:
        return None


_SOURCE_BANNER = {
    "simulated": (
        "> **Dữ liệu MÔ PHỎNG.** Người học là mô hình trí nhớ giả lập, giống hệt nhau ở hai nhóm; "
        "hai nhóm chỉ khác chính sách chọn bài ôn với cùng số lượt ôn. Kết quả cho biết bộ lập lịch "
        "*có thể* giúp gì dưới các giả định của mô hình đó — không phải bằng chứng thực nghiệm."
    ),
    "observed": "> Dữ liệu quan sát từ người học thật.",
}

_PREDICTOR_LABEL = {
    "fsrs_retrievability": "FSRS R(t) (chỉ đường quên)",
    "mastery_decayed": "delta-fsrs: mastery × R(t)",
    "running_accuracy": "Baseline: tỉ lệ đúng trước đó (Laplace)",
}


def format_calibration_markdown(cal: CalibrationReport) -> str:
    if cal.n_predictions == 0:
        return "- Hiệu chuẩn: không có lượt ôn lặp lại nào để dự báo."
    lines = [
        f"**Hiệu chuẩn dự báo nhớ** — {cal.n_predictions} lượt dự báo trên {cal.n_series} cặp (người học, khái niệm); "
        f"tỉ lệ đúng thực tế {cal.base_rate * 100:.1f}%, Brier tham chiếu (luôn đoán tỉ lệ nền) {cal.brier_reference:.4f}.",
        "",
        "| Bộ dự báo | Brier ↓ | Brier skill ↑ | Log loss ↓ | ECE ↓ |",
        "|---|---:|---:|---:|---:|",
    ]
    for p in cal.predictors:
        lines.append(
            f"| {_PREDICTOR_LABEL.get(p.name, p.name)} | {p.brier:.4f} | {p.brier_skill:+.3f} | {p.log_loss:.4f} | {p.ece:.4f} |"
        )
    lines.append("")
    lines.append("Brier skill > 0 nghĩa là tốt hơn việc luôn đoán tỉ lệ nền; < 0 là tệ hơn.")
    return "\n".join(lines)


def format_report_markdown(report: CohortComparisonReport) -> str:
    t = report.treatment
    c = report.control

    def err(d: dict[int, float], k: int) -> str:
        return f"{d[k] * 100:.1f}%" if k in d else "—"

    def row(label: str, g: GroupStats, e: dict[int, float], ea: dict[int, float]) -> str:
        return (
            f"| {label} | {g.n_learners} | {g.pre_mean:.1f}% | {g.post_mean:.1f}% | {g.gain_pct_mean:+.1f}% | "
            f"{g.hake_g_mean:.3f} [{g.hake_g_ci95_low:.3f}; {g.hake_g_ci95_high:.3f}] | "
            f"{err(e, 1)} → {err(e, 3)} | {err(ea, 2)} → {err(ea, 3)} |"
        )

    ci_has_zero = report.delta_hake_g_ci95_low <= 0.0 <= report.delta_hake_g_ci95_high
    lines = [
        "### Kết quả Đánh giá Hiệu quả Học tập (Pre-test vs Post-test)",
        "",
        _SOURCE_BANNER[report.data_source],
        "",
        "| Nhóm | n | Pre-test | Post-test | Δ điểm | Hake's g (KTC 95%) | ERR₁ → ERR₃ | Lỗi lặp lại sau lỗi đầu (k=2 → 3) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        row(report.control_label, c, report.err_by_attempt_control, report.err_after_error_control),
        row(report.treatment_label, t, report.err_by_attempt_treatment, report.err_after_error_treatment),
        "",
        f"- **Chênh lệch Hake's g ({report.treatment_label} − {report.control_label})**: "
        f"`{report.delta_hake_g:+.3f}` (KTC 95%: `[{report.delta_hake_g_ci95_low:+.3f}; {report.delta_hake_g_ci95_high:+.3f}]`)"
        + (" — KTC chứa 0: **chưa có khác biệt có ý nghĩa**." if ci_has_zero else ""),
        f"- **Cohen's d**: `{report.cohens_d_hake_g:.2f}` (theo Hake's g) · `{report.cohens_d_post:.2f}` (theo Post-test)",
    ]
    if report.ancova is not None:
        a = report.ancova
        lines.append(
            f"- **ANCOVA (Post-test hiệu chỉnh theo Pre-test)**: chênh `{a.adjusted_diff:+.2f}` điểm % "
            f"(KTC 95%: `[{a.ci95_low:+.2f}; {a.ci95_high:+.2f}]`), d hiệu chỉnh `{a.cohens_d_adjusted:.2f}`, "
            f"hệ số Pre-test `{a.pre_slope:.2f}`"
            + (" — KTC chứa 0." if a.ci95_low <= 0.0 <= a.ci95_high else "")
        )
    if report.calibration is not None:
        lines += ["", format_calibration_markdown(report.calibration)]
    return "\n".join(lines)


# ── Stability scale: is the forgetting curve too fast or too slow? ───────────
# Only spaced reviews say anything about forgetting: a repeat minutes later has
# R ~ 1 whatever the curve. Fitting the full parameter set on a few dozen such
# reviews would overfit, so one interpretable knob is profiled instead:
# k multiplies stability at prediction time (k > 1: learners forget more
# slowly than the app assumes, so its intervals are too short).


@dataclass(frozen=True, slots=True)
class ScaleFit:
    scale: float
    n: int
    observed_correct: int
    expected_correct: float
    log_loss: float


@dataclass(frozen=True, slots=True)
class StabilityScaleReport:
    min_gap_days: float
    n_reviews: int
    n_learners: int
    observed_correct: int
    expected_correct_k1: float
    p_at_least_observed_k1: float
    best_scale: float
    best_at_grid_edge: bool
    scale_ci95: tuple[float, float]
    profile: tuple[ScaleFit, ...]


def _spaced_review_states(
    traces: Sequence[ObservationTrace], min_gap_days: float
) -> list[tuple[str, float, float, float]]:
    """(user, elapsed_days, stability, y) for each review at least ``min_gap_days`` after the last."""
    grouped: dict[tuple[str, str], list[ObservationTrace]] = defaultdict(list)
    for t in traces:
        grouped[(t.user_id, t.concept_id)].append(t)
    out = []
    for (user, _), seq in grouped.items():
        snap = LearnerStateSnapshot()
        for item in sorted(seq, key=lambda x: x.observed_at):
            if snap.attempt_count > 0 and snap.last_interacted_at is not None:
                elapsed = (item.observed_at - snap.last_interacted_at).total_seconds() / 86_400.0
                if elapsed >= min_gap_days:
                    out.append((user, elapsed, snap.stability_days, 1.0 if item.outcome == "correct" else 0.0))
            snap = evolve_state(
                snap, item.outcome, item.confidence, item.observed_at,
                algorithm=algorithm_for(item.concept_id),
                schedule_only=item.question_format in SCHEDULE_ONLY_FORMATS,
            )
    return out


def poisson_binomial_upper_tail(probs: Sequence[float], at_least: int) -> float:
    """P(at least ``at_least`` successes) for independent Bernoulli(p_i)."""
    dist = [1.0]
    for p in probs:
        nxt = [0.0] * (len(dist) + 1)
        for k, mass in enumerate(dist):
            nxt[k] += mass * (1 - p)
            nxt[k + 1] += mass * p
        dist = nxt
    return min(1.0, sum(dist[at_least:]))


def profile_stability_scale(
    traces: Sequence[ObservationTrace],
    min_gap_days: float = 0.5,
    scales: Sequence[float] = tuple(round(0.25 * 1.25**i, 4) for i in range(25)),
) -> StabilityScaleReport:
    reviews = _spaced_review_states(traces, min_gap_days)
    ys = [y for *_, y in reviews]
    observed = int(sum(ys))

    def fit(k: float) -> ScaleFit:
        ps = [_retrievability(e, s * k) for _, e, s, _ in reviews]
        ll = -sum(
            y * math.log(max(_LOG_EPS, p)) + (1 - y) * math.log(max(_LOG_EPS, 1 - p))
            for p, y in zip(ps, ys, strict=True)
        )
        return ScaleFit(k, len(ps), observed, round(sum(ps), 3), round(ll / max(1, len(ps)), 4))

    profile = tuple(fit(k) for k in scales)
    if not reviews:
        return StabilityScaleReport(min_gap_days, 0, 0, 0, 0.0, 1.0, 1.0, False, (1.0, 1.0), profile)
    best = min(profile, key=lambda f: f.log_loss)
    # Likelihood-ratio interval: 2 * n * (LL_k - LL_best) <= chi2(1, 0.95)
    inside = [f.scale for f in profile if 2 * f.n * (f.log_loss - best.log_loss) <= 3.841]
    k1 = [_retrievability(e, s) for _, e, s, _ in reviews]
    return StabilityScaleReport(
        min_gap_days=min_gap_days,
        n_reviews=len(reviews),
        n_learners=len({u for u, *_ in reviews}),
        observed_correct=observed,
        expected_correct_k1=round(sum(k1), 2),
        p_at_least_observed_k1=round(poisson_binomial_upper_tail(k1, observed), 6),
        best_scale=best.scale,
        best_at_grid_edge=best.scale in (scales[0], scales[-1]),
        scale_ci95=(min(inside), max(inside)),
        profile=profile,
    )
