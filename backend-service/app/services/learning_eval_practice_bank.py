"""Practice items for the learning-effectiveness study, kept apart from the test papers.

Only concepts randomised to the *practice* arm are served from here. The bank
lives in code, not in ``question_bank``: a row there can be re-activated from
the admin panel, and a practice item reaching the promotion exam or another
learner would be exposure nobody measured. ``test_learning_eval_study`` checks
that no practice prompt is a test prompt.

Vocabulary practice necessarily drills the same target word the Post-test asks
for (that word *is* the concept); grammar items use different verbs and nouns
from the papers so the Post-test measures the rule rather than a memorised item.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.learning_effectiveness_eval import (
    ProductionItem,
    _normalize_typed,
    grade_production,
)

PRACTICE_BANK_VERSION = "practice-v1"


@dataclass(frozen=True, slots=True)
class PracticeItem:
    prompt: str
    accepted: tuple[str, ...]
    options: tuple[str, ...] = ()
    prefix: str = ""

    @property
    def question_format(self) -> str:
        return "multiple_choice" if self.options else "fill_blank"


def _mcq(prompt: str, options: tuple[str, str, str, str], answer: str) -> PracticeItem:
    return PracticeItem(prompt, (answer,), options)


def _typed(prompt: str, *accepted: str, prefix: str = "") -> PracticeItem:
    return PracticeItem(prompt, accepted, (), prefix)


PRACTICE_ITEMS: dict[str, tuple[PracticeItem, ...]] = {
    "grammar.articles": (
        _mcq("Choose the correct article: 'He gave me ___ useful tip for the interview.'", ("a", "an", "the", "—"), "a"),
        _mcq("Choose the correct article: 'She is ___ MBA student at the university.'", ("a", "an", "the", "—"), "an"),
        _typed("Type the missing article: 'He is ___ honest and kind teacher.'", "an"),
        _typed("Type the missing article: 'She eats ___ apple every morning.'", "an"),
    ),
    "grammar.present_simple_3sg": (
        _mcq("Choose the correct verb form: 'The shop ___ at nine o'clock every day.'", ("open", "opens", "opening", "opened"), "opens"),
        _mcq("Choose the correct verb form: 'My father ___ the dishes every night.'", ("wash", "washes", "washing", "washed"), "washes"),
        _typed("Type the correct form of the verb: 'Tom ___ (carry) his laptop to class every day.'", "carries"),
        _typed("Type the correct form of the verb: 'The bus ___ (leave) at 7:15 every morning.'", "leaves"),
    ),
    "grammar.past_simple_irregular": (
        _mcq("Choose the correct past form: 'Last night I ___ a strange dream.'", ("have", "had", "having", "has"), "had"),
        _mcq("Choose the correct past form: 'Two days ago, our team ___ the final match.'", ("win", "won", "winned", "winning"), "won"),
        _typed("Type the correct form of the verb: 'Last Monday she ___ (teach) her first class.'", "taught"),
        _typed("Type the correct form of the verb: 'We ___ (drink) coffee together yesterday morning.'", "drank"),
    ),
    "grammar.present_perfect_vs_past": (
        _mcq("Choose the correct form: 'They ___ married for ten years now.'", ("were", "have been", "are being", "be"), "have been"),
        _mcq("Choose the correct form: 'I ___ this film three times so far.'", ("saw", "have seen", "see", "am seeing"), "have seen"),
        _typed(
            "Type the correct form of the verb: 'He ___ (live) in Hanoi since 2019.'",
            "has lived", "'s lived", "has been living", "'s been living",
        ),
        _typed(
            "Type the correct form of the verb: 'We ___ (not finish) the project yet.'",
            "have not finished", "haven't finished", "'ve not finished",
        ),
    ),
    "grammar.modals_obligation": (
        _mcq("Choose the correct modal: 'Drivers ___ stop at a red light.'", ("must", "might", "could", "would"), "must"),
        _mcq(
            "Choose the correct modal: 'You ___ smoke inside the hospital. It is forbidden.'",
            ("mustn't", "don't have to", "might", "could"),
            "mustn't",
        ),
        _typed("Type one modal verb: 'Visitors ___ sign in at reception. It is a rule.'", "must"),
        _typed(
            "Type a modal verb in the negative: 'You ___ park here. It is not allowed.'",
            "mustn't", "must not", "can't", "cannot",
        ),
    ),
    "grammar.comparatives": (
        _mcq(
            "Choose the correct comparative: 'My new phone is ___ than my old one.'",
            ("more cheaper", "cheaper", "cheapest", "as cheap"),
            "cheaper",
        ),
        _mcq(
            "Choose the correct comparative: 'This chair is ___ than that sofa.'",
            ("more comfortable", "comfortabler", "most comfortable", "comfortable"),
            "more comfortable",
        ),
        _typed("Type the correct form of the adjective: 'The weather today is ___ (hot) than yesterday.'", "hotter"),
        _typed("Type the correct form of the adjective: 'This film is ___ (funny) than the first one.'", "funnier"),
    ),
    "grammar.conditionals_first": (
        _mcq("Choose the correct verb form: 'If you ___ me tonight, I will help you.'", ("call", "will call", "called", "calling"), "call"),
        _mcq("Choose the correct verb form: 'We will cancel the trip if it ___ too cold.'", ("is", "will be", "was", "be"), "is"),
        _typed("Type the correct form of the verb: 'If she ___ (arrive) early, we will start the meeting.'", "arrives"),
        _typed("Type the correct form of the verb: 'If they ___ (win) this game, they will be champions.'", "win"),
    ),
    "grammar.passive_voice": (
        _mcq("Choose the correct passive form: 'English ___ in many countries.'", ("speaks", "is spoken", "spoke", "is speaking"), "is spoken"),
        _mcq("Choose the correct passive form: 'The bridge ___ in 1998.'", ("built", "was built", "is building", "has build"), "was built"),
        _typed("Type the correct form of the verb: 'The letters ___ (deliver) every morning.'", "are delivered"),
        _typed("Type the correct form of the verb: 'The thief ___ (catch) by the police last night.'", "was caught"),
    ),
    "vocab.collocation_make_do": (
        _mcq("Choose the correct verb: 'Please ___ an effort to arrive on time.'", ("make", "do", "take", "have"), "make"),
        _mcq("Choose the correct verb: 'I need to ___ some research for my essay.'", ("do", "make", "take", "get"), "do"),
        _typed("Type the missing verb: 'Please don't ___ noise; the baby is sleeping.'", "make"),
        _typed("Type the missing verb: 'Regular exercise will ___ you good.'", "do"),
    ),
    "vocab.travel_accommodation": (
        _mcq(
            "Choose the best word: 'Do you have a ___ for tonight, sir?' asked the receptionist.",
            ("reservation", "reception", "recipe", "reaction"),
            "reservation",
        ),
        _mcq(
            "Choose the best word: 'I cancelled my hotel ___ because the trip was postponed.'",
            ("reservation", "resolution", "revision", "relation"),
            "reservation",
        ),
        _typed("Complete the word: 'We need to change the res___ to three people.'", "reservation", prefix="res"),
        _typed("Complete the word: 'Is a res___ necessary for this restaurant?'", "reservation", prefix="res"),
    ),
    "vocab.work_deadline": (
        _mcq(
            "Choose the best word: 'The ___ for applications is 30 June.'",
            ("deadline", "headline", "guideline", "timeline"),
            "deadline",
        ),
        _mcq(
            "Choose the best word: 'Can we extend the ___ by two days?'",
            ("deadline", "dead end", "lifetime", "overtime"),
            "deadline",
        ),
        _typed("Complete the word: 'She always finishes her work before the dead___.'", "deadline", prefix="dead"),
        _typed("Complete the word: 'The dead___ has been moved to next Tuesday.'", "deadline", prefix="dead"),
    ),
    "vocab.education_curriculum": (
        _mcq(
            "Choose the best word: 'Music is no longer part of the ___ at our school.'",
            ("curriculum", "cafeteria", "certificate", "campus"),
            "curriculum",
        ),
        _mcq(
            "Choose the best word: 'Teachers helped design the new ___ for grade 10.'",
            ("curriculum", "classroom", "calendar", "culture"),
            "curriculum",
        ),
        _typed("Complete the word: 'Coding has been added to the primary school curri___.'", "curriculum", prefix="curri"),
        _typed("Complete the word: 'A good curri___ balances theory and practice.'", "curriculum", prefix="curri"),
    ),
    "vocab.environment_sustainable": (
        _mcq(
            "Choose the best word: 'Using reusable bags is a ___ habit.'",
            ("sustainable", "disposable", "wasteful", "polluting"),
            "sustainable",
        ),
        _mcq(
            "Choose the best word: 'Farmers are switching to more ___ methods to protect the soil.'",
            ("sustainable", "disposable", "wasteful", "polluting"),
            "sustainable",
        ),
        _typed("Complete the word: 'We need sustain___ growth that does not harm nature.'", "sustainable", prefix="sustain"),
        _typed("Complete the word: 'Bamboo is a sustain___ material for building.'", "sustainable", prefix="sustain"),
    ),
    "vocab.technology_innovation": (
        _mcq(
            "Choose the best word: 'The company is famous for its ___ in electric cars.'",
            ("innovation", "imitation", "inspection", "invasion"),
            "innovation",
        ),
        _mcq(
            "Choose the best word: 'Schools should encourage ___ and creativity.'",
            ("innovation", "isolation", "inflation", "irritation"),
            "innovation",
        ),
        _typed("Complete the word: 'Government funding supports inno___ in small businesses.'", "innovation", prefix="inno"),
        _typed("Complete the word: 'This app is a real inno___ in language learning.'", "innovation", prefix="inno"),
    ),
    "vocab.health_symptom": (
        _mcq(
            "Choose the best word: 'Coughing is a typical ___ of a cold.'",
            ("symptom", "system", "syllabus", "sympathy"),
            "symptom",
        ),
        _mcq(
            "Choose the best word: 'If the ___ gets worse, see a doctor.'",
            ("symptom", "symbol", "signal", "sample"),
            "symptom",
        ),
        _typed("Complete the word: 'Dizziness can be a sym___ of low blood sugar.'", "symptom", prefix="sym"),
        _typed("Complete the word: 'The doctor asked when the first sym___ appeared.'", "symptom", prefix="sym"),
    ),
}


def grade_practice(item: PracticeItem, response: str | None) -> bool:
    if item.options:
        return bool(response) and _normalize_typed(response) in {_normalize_typed(a) for a in item.accepted}
    return grade_production(ProductionItem(item.prompt, item.accepted, item.prefix), response)
