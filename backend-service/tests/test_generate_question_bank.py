"""The question-bank generator: every check that drops a draft, and what is written.

No model is called: `GroqChat.complete_json`, `content_lint` and `kg_concepts` are
patched with autospec, and the "model" answers from an oracle of the intended keys.
"""

import json
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import func, select

from app.clients import ai_service_client
from app.models.content import GrammarItem, QuestionItem
from app.services import question_bank_builder as builder
from app.services import question_review
from app.services.passage_source import GroqChat
from scripts import generate_question_bank as gen

GOOD = (
    "Had the committee ___ the consequences, it would have acted sooner.",
    ["foreseen", "foresee", "foreseeing", "to foresee"], "foreseen",
)
BLIND_WRONG = (
    "Not until the figures were published ___ the full scale of the problem.",
    ["did the public grasp", "the public grasped", "had the public grasp", "grasped the public"], "did the public grasp",
)
SHUFFLE_WRONG = (
    "The minister's remarks were deliberately ___, leaving every interpretation open.",
    ["equivocal", "categorical", "explicit", "emphatic"], "equivocal",
)
TWO_FIT = (
    "She spoke with a ___ of regret that nobody could quite place.",
    ["tinge", "hint", "pang", "tone"], "tinge",
)
EXISTING = (
    "seldom ___ such a thorough investigation been conducted",
    ["has", "have", "is", "does"], "has",
)
PLACEMENT = ("She ___ a student.", ["is", "are", "am", "be"], "is")
THREE_OPTIONS = (
    "The treaty was signed ___ the objections of several delegations.",
    ["notwithstanding", "despite of", "although"], "notwithstanding",
)
KG_REAL = (
    "It is imperative that every member ___ the new protocol.",
    ["follow", "follows", "followed", "following"], "follow",
)
KG_FAKE = (
    "The CEO's ___ approach to reform alienated several long-serving directors.",
    ["heavy-handed", "heavy-footed", "heavy-headed", "heavy-hearted"], "heavy-handed",
)
CUE = (
    "___ the committee reviewed the data, the advice would have been sounder.",
    ["Should the committee", "Had the committee", "Were the committee to", "Could the committee have"],
    "Had the committee",
)
ORACLE = {p: key for p, _, key in (CUE, GOOD, BLIND_WRONG, SHUFFLE_WRONG, TWO_FIT, EXISTING, PLACEMENT, THREE_OPTIONS, KG_REAL, KG_FAKE)}


def _raw(item, **extra):
    prompt, options, answer = item
    return {"prompt": prompt, "options": options, "answer": answer,
            "explanation": "The rule that makes the other options fail.", "grammar_point": None,
            "concept_id": None, **extra}


class FakeModel:
    """Answers the three kinds of prompt the generator sends."""

    def __init__(self, drafts):
        self.drafts = drafts
        self.blind_calls = 0
        self.prompts: list[str] = []

    @staticmethod
    def _lines(user: str):
        return [json.loads(line) for line in user.splitlines() if line.startswith("{") and '"question"' in line]

    async def respond(self, chat, *, system, user, label):
        self.prompts.append(user)
        if user.startswith("TASK: write"):
            return {"questions": self.drafts}
        items = self._lines(user)
        if user.startswith("You are checking quiz questions"):
            self.blind_calls += 1
            answers = []
            for n, item in enumerate(items):
                options, key = item["options"], ORACLE[item["question"]]
                index = options.index(key)
                wrong = BLIND_WRONG[0] if self.blind_calls == 1 else SHUFFLE_WRONG[0]
                if item["question"] == wrong:
                    index = (index + 1) % len(options)
                answers.append({"n": n, "index": index})
            return {"answers": answers}
        assert user.startswith("You are a careful editor")
        return {"answers": [
            {"n": n, "accepted": sorted({item["options"].index(ORACLE[item["question"]]),
                                         *([item["options"].index("hint")] if item["question"] == TWO_FIT[0] else [])})}
            for n, item in enumerate(items)
        ]}


def _clean_lint(level, exercises):
    return [{"blocking": [], "warnings": []} for _ in exercises]


def _kg(ids=None, q=None, limit=20):
    return [{"id": i, "title": "t", "level": "C2"} for i in ids or [] if i == "grammar:real"]


def _chat():
    return GroqChat(httpx.AsyncClient(), [], "test-model")


@pytest.fixture
def lint():
    with patch.object(ai_service_client, "content_lint", autospec=True, side_effect=_clean_lint) as mock:
        yield mock


@pytest.fixture
def kg():
    with patch.object(ai_service_client, "kg_concepts", autospec=True, side_effect=_kg) as mock:
        yield mock


async def _rows(db):
    return (await db.execute(select(QuestionItem))).scalars().all()


async def _process(db, drafts, *, model=None):
    model = model or FakeModel(drafts)
    stems = await gen.known_stems(db)
    report = gen.Report()

    async def ask(system, user, label):
        report.calls += 1
        return await chat.complete_json(system=system, user=user, label=label)

    chat = _chat()
    import random

    with patch.object(GroqChat, "complete_json", autospec=True, side_effect=model.respond):
        rows = await gen.process_batch(
            builder.Batch("C2", "grammar", "inversion", len(drafts)), ask=ask, stems=stems,
            grammar_ids=await gen.grammar_id_map(db), rng=random.Random(1), report=report,
        )
    return rows, report, model


@pytest.mark.asyncio
async def test_every_check_drops_its_own_kind_of_draft(db_session, lint, kg):
    db_session.add(QuestionItem(prompt="Seldom ___ such a thorough investigation been conducted.", difficulty_level="B2",
                                tags=["learning_eval"], is_active=False))
    db_session.add(GrammarItem(title="Subjunctive mood", level="C1", content="x"))
    await db_session.commit()
    drafts = [
        _raw(GOOD),
        _raw(BLIND_WRONG),
        _raw(SHUFFLE_WRONG),
        _raw(TWO_FIT),
        _raw(EXISTING),
        _raw(PLACEMENT),
        _raw(THREE_OPTIONS),
        _raw(CUE),
        _raw(KG_REAL, concept_id="grammar:real", grammar_point="subjunctive mood"),
        _raw(KG_FAKE, concept_id="grammar:invented", grammar_point="A point nobody wrote"),
    ]

    rows, report, _ = await _process(db_session, drafts)

    assert sorted(r.prompt for r in rows) == sorted([GOOD[0], KG_REAL[0], KG_FAKE[0]])
    assert dict(report.dropped["C2"]) == {
        "shape": 1, "cue": 1, "duplicate": 2, "blind_disagree": 1, "shuffled_disagree": 1, "two_acceptable": 1,
    }
    assert report.drafted["C2"] == 10 and report.kept["C2"] == 3


@pytest.mark.asyncio
async def test_what_is_kept_is_inactive_unreviewed_and_explains_itself(db_session, lint, kg):
    db_session.add(GrammarItem(title="Subjunctive mood", level="C1", content="x"))
    await db_session.commit()
    rows, _, model = await _process(db_session, [_raw(GOOD), _raw(KG_REAL, concept_id="grammar:real", grammar_point="Subjunctive Mood"),
                                                 _raw(KG_FAKE, concept_id="grammar:invented", grammar_point="A point nobody wrote")])

    by_prompt = {r.prompt: r for r in rows}
    good = by_prompt[GOOD[0]]
    assert (good.is_active, good.review_state, good.difficulty_level) == (False, "needs_review", "C2")
    assert good.answer == {"correct": "foreseen"} and sorted(good.options) == sorted(GOOD[1])
    assert not question_review.is_servable(good)
    prov = good.provenance
    assert prov["origin"] == "ai" and prov["prompt_version"] == "qbank-gen-v1" and prov["model"]
    assert prov["verification"]["original_pick"] == "foreseen" == prov["verification"]["shuffled_pick"]
    assert prov["verification"]["original_order"] == good.options
    assert prov["verification"]["shuffled_order"] != good.options
    assert prov["verification"]["accepted_options"] == ["foreseen"]
    # the verification passes were really blind: the key never appears in what the model was shown
    blind = [p for p in model.prompts if p.startswith("You are checking")]
    assert len(blind) == 2 and all("correct_answer" not in p and '"answer"' not in p for p in blind)

    # concept ids only when the KG returns that exact id; a grammar id only for a real GrammarItem
    real, fake = by_prompt[KG_REAL[0]], by_prompt[KG_FAKE[0]]
    assert real.tags.count("concept_id:grammar:real") == 1 and real.provenance["concept_ids"] == ["grammar:real"]
    assert real.grammar_id is not None
    assert not any(t.startswith("concept_id:") for t in fake.tags) and fake.provenance["concept_ids"] == []
    assert fake.grammar_id is None


def _args(*argv):
    return gen.parse_args(["--level", "C2", "--count", "8", "--delay", "0", *argv])


@pytest.mark.asyncio
async def test_a_dry_run_writes_nothing(db_session, lint, kg):
    model = FakeModel([_raw(GOOD)])
    with patch.object(GroqChat, "complete_json", autospec=True, side_effect=model.respond):
        report = await gen.run(_args(), db_session, _chat())
    assert report.kept["C2"] >= 1 and report.written["C2"] >= 1
    assert await _rows(db_session) == []
    assert "would write" in "\n".join(report.lines(write=False))


@pytest.mark.asyncio
async def test_write_saves_survivors_as_needs_review(db_session, lint, kg):
    with patch.object(GroqChat, "complete_json", autospec=True, side_effect=_PerKind().respond):
        report = await gen.run(_args("--write"), db_session, _chat())
    rows = await _rows(db_session)
    assert len(rows) == report.written["C2"] > 0
    assert all(r.review_state == "needs_review" and r.is_active is False for r in rows)
    assert {r.provenance["blueprint"]["kind"] for r in rows} == {"grammar", "vocabulary", "cloze"}


class _PerKind(FakeModel):
    """A different sentence per batch kind, so three batches do not collide as duplicates."""

    def __init__(self):
        super().__init__([])

    async def respond(self, chat, *, system, user, label):
        if user.startswith("TASK: write"):
            kind = "grammar" if "tests the focus grammar point" in user else "vocabulary" if "word choice" in user else "cloze"
            self.drafts = [_raw({"grammar": GOOD, "vocabulary": KG_FAKE, "cloze": KG_REAL}[kind])]
        return await super().respond(chat, system=system, user=user, label=label)


@pytest.mark.asyncio
async def test_when_the_item_rules_cannot_answer_nothing_is_asked_or_written(db_session):
    with patch.object(ai_service_client, "content_lint", autospec=True, return_value=None), \
         patch.object(GroqChat, "complete_json", autospec=True) as chat_mock:
        with pytest.raises(gen.Unavailable):
            await gen.run(_args("--write"), db_session, _chat())
    chat_mock.assert_not_called()
    assert await _rows(db_session) == []


@pytest.mark.asyncio
async def test_lint_failing_mid_run_writes_nothing_from_that_batch(db_session, kg):
    answers = [[{"blocking": [], "warnings": []}], None]  # probe passes, the batch's own lint fails
    with patch.object(ai_service_client, "content_lint", autospec=True, side_effect=answers), \
         patch.object(GroqChat, "complete_json", autospec=True, side_effect=FakeModel([_raw(GOOD)]).respond):
        with pytest.raises(gen.Unavailable):
            await gen.run(_args("--write"), db_session, _chat())
    assert await _rows(db_session) == []


@pytest.mark.asyncio
async def test_max_calls_stops_before_a_batch_that_could_exceed_it(db_session, lint, kg):
    model = FakeModel([_raw(GOOD)])
    with patch.object(GroqChat, "complete_json", autospec=True, side_effect=model.respond):
        report = await gen.run(_args("--max-calls", "3"), db_session, _chat())
    assert report.calls == 0
    with patch.object(GroqChat, "complete_json", autospec=True, side_effect=_PerKind().respond):
        report = await gen.run(_args("--max-calls", "4"), db_session, _chat())
    assert 0 < report.calls <= 4


@pytest.mark.asyncio
async def test_reruns_do_not_draft_what_was_already_written(db_session, lint, kg):
    with patch.object(GroqChat, "complete_json", autospec=True, side_effect=_PerKind().respond):
        await gen.run(_args("--write"), db_session, _chat())
    first = (await db_session.execute(select(func.count()).select_from(QuestionItem))).scalar()
    with patch.object(GroqChat, "complete_json", autospec=True, side_effect=_PerKind().respond):
        again = await gen.run(_args("--write"), db_session, _chat())
    assert (await db_session.execute(select(func.count()).select_from(QuestionItem))).scalar() == first
    assert again.dropped["C2"]["duplicate"] >= 1
