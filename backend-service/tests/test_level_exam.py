"""The CEFR promotion exam: eligibility, paper, server-side grading, cooldown."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.content import GrammarItem, QuestionItem, TestExam
from app.models.learner_state import LearnerStateProfile
from app.models.proficiency import (
    LevelAssessmentTest,
    ExamItemExposure,
    LevelExamAttempt,
    UserLevelHistory,
    UserProficiencyProfile,
    UserSkillScore,
)
from app.models.progress import Streak
from app.models.user import User
from app.routes import level_exam as routes
from app.services import level_exam_service as exam
from app.services import question_review

POOL = exam.MIN_SECTION_POOL


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        User.__table__,
        UserProficiencyProfile.__table__,
        UserSkillScore.__table__,
        UserLevelHistory.__table__,
        LevelAssessmentTest.__table__,
        LevelExamAttempt.__table__,
        ExamItemExposure.__table__,
        LearnerStateProfile.__table__,
        GrammarItem.__table__,
        QuestionItem.__table__,
        TestExam.__table__,
        Streak.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture
async def user(db):
    row = User(
        email=f"exam_{uuid4().hex[:6]}@example.com",
        username=f"exam_{uuid4().hex[:6]}",
        hashed_password="x",
        level="A1",
        certified_level="A1",
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _bank(db, per_level: dict[str, int]) -> None:
    for level, count in per_level.items():
        for i in range(count):
            db.add(
                QuestionItem(
                    prompt=f"{level} question {i}",
                    question_type="mcq",
                    options=["right", "wrong one", "wrong two", "wrong three"],
                    answer={"correct": "right"},
                    explanation=f"why {level}-{i}",
                    difficulty_level=level,
                    is_active=True,
                )
            )
    await db.commit()


def _answers(paper, right_levels: set[str]) -> dict[str, str]:
    return {
        q["id"]: ("right" if section["level"] in right_levels else "wrong one")
        for section in paper["sections"]
        for q in section["questions"]
    }


async def _submit(db, user, paper, right_levels):
    return await routes.submit_exam(
        uuid_of(paper), routes.ExamSubmission(answers=_answers(paper, right_levels)), db, user
    )


def uuid_of(paper):
    from uuid import UUID

    return UUID(paper["attempt_id"])


# --- grading primitives -------------------------------------------------------


@pytest.mark.parametrize(
    "answer,expected",
    [
        ({"correct": "B"}, "B"),
        ({"answer": "c"}, "C"),
        (1, "B"),
        ("b", "B"),
        (["B"], "B"),
        ("Z", None),
        (9, None),
        ({"other": "B"}, None),
        (True, None),
    ],
)
def test_correct_option_reads_every_stored_shape(answer, expected):
    question = QuestionItem(question_type="mcq", options=["A", "B", "C"], answer=answer)
    assert exam.correct_option(question) == expected


def test_an_answer_matching_two_options_is_not_gradable():
    question = QuestionItem(question_type="mcq", options=["Yes", "yes ", "No"], answer="yes")
    assert not exam.is_gradable(question)


def test_free_text_questions_are_left_out():
    question = QuestionItem(question_type="essay", options=["A", "B"], answer="A")
    assert not exam.is_gradable(question)


# --- eligibility ---------------------------------------------------------------


async def test_a_fresh_learner_with_no_skill_scores_is_ready(db, user):
    await _bank(db, {"A2": POOL})
    gate = await routes.get_eligibility(db, user)
    assert gate["available"] is True
    assert gate["reason"] == "ready"
    assert gate["target_level"] == "A2"
    assert "progress" not in gate and "blockers" not in gate


async def test_nothing_above_c2(db, user):
    user.certified_level = "C2"
    await db.commit()
    gate = await routes.get_eligibility(db, user)
    assert gate["reason"] == "max_level"


async def test_a_bank_that_cannot_fill_the_next_level_says_so(db, user):
    await _bank(db, {"A2": POOL - 1})
    gate = await routes.get_eligibility(db, user)
    assert gate["reason"] == "no_questions"
    with pytest.raises(HTTPException) as raised:
        await routes.start_exam(db, user)
    assert raised.value.status_code == 403


async def test_ungradable_questions_do_not_count_toward_a_section(db, user):
    await _bank(db, {"A2": POOL - 1})
    db.add(QuestionItem(prompt="?", question_type="mcq", options=["a", "b"], answer="z", difficulty_level="A2"))
    await db.commit()
    assert (await routes.get_eligibility(db, user))["reason"] == "no_questions"


# --- sitting -------------------------------------------------------------------


async def test_the_paper_runs_from_the_next_level_up_and_hides_answers(db, user):
    await _bank(db, {"A1": 5, "A2": POOL, "B1": POOL, "B2": 3})
    paper = await routes.start_exam(db, user)

    assert [s["level"] for s in paper["sections"]] == ["A2", "B1"]
    assert all(len(s["questions"]) == exam.SECTION_SIZE for s in paper["sections"])
    for section in paper["sections"]:
        for question in section["questions"]:
            assert set(question) == {"id", "level", "question_type", "prompt", "options"}
    started = datetime.fromisoformat(paper["started_at"])
    expires = datetime.fromisoformat(paper["expires_at"])
    assert expires - started == timedelta(seconds=exam.SECONDS_PER_QUESTION * 10)


async def test_starting_again_resumes_the_same_paper(db, user):
    await _bank(db, {"A2": POOL})
    first = await routes.start_exam(db, user)
    second = await routes.start_exam(db, user)
    assert first["attempt_id"] == second["attempt_id"]
    assert first["sections"] == second["sections"]
    assert (await routes.get_eligibility(db, user))["reason"] == "in_progress"


async def test_passing_certifies_the_highest_unbroken_level(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL, "B2": POOL})
    paper = await routes.start_exam(db, user)
    result = await _submit(db, user, paper, {"A2", "B1"})

    assert result["passed"] is True
    assert result["result_level"] == "B1"
    assert result["certified_level"] == "B1"
    assert result["level"] == "B1"
    assert result["level_verified"] is True
    assert [s["passed"] for s in result["sections"]] == [True, True]

    history = (await db.execute(select(UserLevelHistory))).scalars().all()
    assert [(h.previous_level, h.new_level, h.change_type) for h in history] == [("A1", "B1", "promotion")]
    record = (await db.execute(select(LevelAssessmentTest))).scalar_one()
    assert (record.test_type, record.assessed_level, record.level_changed) == ("promotion", "B1", True)
    epoch = (await db.execute(select(LearnerStateProfile.state_epoch))).scalar_one()
    assert epoch == 1


async def test_a_gap_stops_the_jump(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    result = await _submit(db, user, paper, {"B1"})  # B1 perfect, but A2 failed below it
    assert result["result_level"] is None
    assert user.certified_level == "A1"


async def test_a_paper_reaches_at_most_two_levels_up(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL, "B2": POOL, "C1": POOL})
    paper = await routes.start_exam(db, user)
    assert [s["level"] for s in paper["sections"]] == ["A2", "B1"]
    assert paper["engine"] == exam.ENGINE


async def test_a_chosen_working_level_above_the_result_is_kept(db, user):
    user.level = "C1"
    await db.commit()
    await _bank(db, {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    result = await _submit(db, user, paper, {"A2", "B1"})
    assert (result["level"], result["certified_level"], result["level_verified"]) == ("C1", "B1", False)


async def test_failing_changes_nothing_and_starts_the_cooldown(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    result = await _submit(db, user, paper, set())

    assert result["passed"] is False
    assert result["retry_at"] is not None
    assert (user.level, user.certified_level) == ("A1", "A1")
    assert (await db.execute(select(UserLevelHistory))).scalars().all() == []

    gate = await routes.get_eligibility(db, user)
    assert gate["reason"] == "cooldown"
    with pytest.raises(HTTPException) as raised:
        await routes.start_exam(db, user)
    assert raised.value.status_code == 403
    assert raised.value.details["reason"] == "cooldown"
    assert raised.value.details["retry_at"]

    later = datetime.now(UTC) + exam.COOLDOWNS[0] + timedelta(minutes=1)
    assert (await exam.eligibility(db, user, now=later))["reason"] == "ready"


async def test_a_late_submission_closes_the_sitting_as_expired(db, user):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    attempt = await db.get(LevelExamAttempt, uuid_of(paper))
    attempt.expires_at = datetime.now(UTC) - exam.SUBMIT_GRACE - timedelta(seconds=5)
    await db.commit()

    with pytest.raises(HTTPException) as raised:
        await _submit(db, user, paper, {"A2"})
    assert raised.value.status_code == 410
    assert raised.value.details["reason"] == "expired"
    assert attempt.status == "expired"
    assert user.certified_level == "A1"
    assert (await routes.get_eligibility(db, user))["reason"] == "cooldown"


async def test_a_lapsed_sitting_never_submitted_still_counts(db, user):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    attempt = await db.get(LevelExamAttempt, uuid_of(paper))
    attempt.expires_at = datetime.now(UTC) - exam.SUBMIT_GRACE - timedelta(seconds=5)
    await db.commit()
    assert (await routes.get_eligibility(db, user))["reason"] == "cooldown"


async def test_a_sitting_is_graded_once_and_only_by_its_owner(db, user):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    stranger = User(email="s@example.com", username="stranger", hashed_password="x", level="A1")
    db.add(stranger)
    await db.commit()

    with pytest.raises(HTTPException) as raised:
        await _submit(db, stranger, paper, {"A2"})
    assert raised.value.status_code == 404

    await _submit(db, user, paper, {"A2"})
    with pytest.raises(HTTPException) as raised:
        await _submit(db, user, paper, {"A2"})
    assert raised.value.status_code == 409


async def test_the_review_shows_answers_only_after_closing(db, user):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    with pytest.raises(HTTPException) as raised:
        await routes.get_exam_result(uuid_of(paper), db, user)
    assert raised.value.status_code == 409

    await _submit(db, user, paper, {"A2"})
    review = await routes.get_exam_result(uuid_of(paper), db, user)
    assert len(review["questions"]) == 5
    assert all(q["correct_answer"] == "right" and q["is_correct"] for q in review["questions"])
    assert all(q["explanation"].startswith("why A2") for q in review["questions"])


async def test_an_index_answer_is_graded_like_the_option_text(db, user):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    answers = {q["id"]: 0 for s in paper["sections"] for q in s["questions"]}
    result = await routes.submit_exam(uuid_of(paper), routes.ExamSubmission(answers=answers), db, user)
    assert result["result_level"] == "A2"


async def test_a_curated_exam_narrows_the_pool_and_sets_the_pass_mark(db, user):
    await _bank(db, {"A2": POOL + 4})
    ids = [str(q.id) for q in (await db.execute(select(QuestionItem))).scalars()][:POOL]
    db.add(TestExam(title="A2 exam", level="A2", passing_score=100, question_ids=ids, is_published=True))
    await db.commit()

    paper = await routes.start_exam(db, user)
    drawn = [q["id"] for q in paper["sections"][0]["questions"]]
    assert len(drawn) == exam.SECTION_SIZE and set(drawn) <= set(ids)
    assert paper["sections"][0]["pass_percent"] == 100

    answers = _answers(paper, {"A2"})
    answers[drawn[0]] = "wrong one"  # 4/5 = 80% < 100%
    result = await routes.submit_exam(uuid_of(paper), routes.ExamSubmission(answers=answers), db, user)
    assert result["passed"] is False


# --- questions deleted after the paper was drawn --------------------------------


async def _delete_questions(db, paper, level: str, keep: int) -> None:
    section = next(s for s in paper["sections"] if s["level"] == level)
    for question in section["questions"][keep:]:
        await db.delete(await db.get(QuestionItem, UUID(question["id"])))
    await db.commit()


async def test_a_deleted_question_is_not_held_against_the_learner(db, user):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    answers = _answers(paper, {"A2"})
    await _delete_questions(db, paper, "A2", keep=4)

    result = await routes.submit_exam(uuid_of(paper), routes.ExamSubmission(answers=answers), db, user)

    assert result["sections"] == [
        {"level": "A2", "correct": 4, "total": 4, "passed": True, "graded": True, "hidden": False}
    ]
    assert result["result_level"] == "A2"


async def test_a_section_left_too_thin_is_ungraded_not_failed(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    answers = _answers(paper, {"A2", "B1"})
    await _delete_questions(db, paper, "B1", keep=2)

    result = await routes.submit_exam(uuid_of(paper), routes.ExamSubmission(answers=answers), db, user)

    b1 = next(s for s in result["sections"] if s["level"] == "B1")
    assert (b1["graded"], b1["passed"]) == (False, False)
    assert result["result_level"] == "A2"
    assert result["passed"] is True


async def test_a_void_paper_starts_no_cooldown_and_certifies_nothing(db, user):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    answers = _answers(paper, {"A2"})
    await _delete_questions(db, paper, "A2", keep=1)

    result = await routes.submit_exam(uuid_of(paper), routes.ExamSubmission(answers=answers), db, user)

    assert (result["passed"], result["void"], result["retry_at"]) == (False, True, None)
    assert (user.level, user.certified_level) == ("A1", "A1")
    assert (await db.execute(select(LevelAssessmentTest))).scalars().all() == []
    assert (await routes.get_eligibility(db, user))["reason"] != "cooldown"


async def test_an_ungraded_first_section_is_void_even_when_later_ones_are_perfect(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    answers = _answers(paper, {"A2", "B1"})
    await _delete_questions(db, paper, "A2", keep=1)

    result = await routes.submit_exam(uuid_of(paper), routes.ExamSubmission(answers=answers), db, user)

    assert (result["passed"], result["void"], result["retry_at"]) == (False, True, None)
    assert user.certified_level == "A1"
    assert (await routes.get_eligibility(db, user))["reason"] != "cooldown"


async def test_learning_eval_items_never_reach_a_promotion_paper(db, user):
    """Pre/Post-test items are held out; a learner must not meet them here first."""
    await _bank(db, {"A2": POOL})
    for i in range(5):
        db.add(
            QuestionItem(
                prompt=f"eval A2 {i}",
                question_type="mcq",
                options=["right", "wrong one", "wrong two", "wrong three"],
                answer={"correct": "right"},
                difficulty_level="A2",
                tags=["learning_eval", "eval_form:post"],
                is_active=True,
            )
        )
    await db.commit()
    eval_ids = {
        str(q.id)
        for q in (await db.execute(select(QuestionItem))).scalars()
        if "learning_eval" in (q.tags or [])
    }
    db.add(TestExam(title="eval paper", level="A2", question_ids=sorted(eval_ids), is_published=True))
    await db.commit()

    paper = await routes.start_exam(db, user)
    served = {q["id"] for s in paper["sections"] for q in s["questions"]}
    assert served and served.isdisjoint(eval_ids)


async def test_a_new_sitting_leaves_out_questions_already_seen(db, user):
    await _bank(db, {"A2": POOL})
    first = await exam.build_paper(db, "A1")
    seen = set(first[0]["question_ids"])
    second = await exam.build_paper(db, "A1", seen=seen)
    assert not seen & set(second[0]["question_ids"])


async def test_a_seen_question_is_never_drawn_again(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL})
    ids = {
        level: sorted(str(q.id) for q in (await db.execute(select(QuestionItem))).scalars() if q.difficulty_level == level)
        for level in ("A2", "B1")
    }
    # 4 fresh A2 questions cannot fill a section, and no repeat makes up the fifth.
    assert await exam.build_paper(db, "A1", seen=set(ids["A2"][:-4])) == []
    # A level that runs dry ends the paper there, like an unfillable bank.
    paper = await exam.build_paper(db, "A1", seen=set(ids["B1"][:-4]))
    assert [s["level"] for s in paper] == ["A2"]
    exactly = await exam.build_paper(db, "A1", seen=set(ids["A2"][:-5]))
    assert set(exactly[0]["question_ids"]) == set(ids["A2"][-5:])


async def _past_sitting(db, user, question_ids, *, days_ago: float, status="expired", result=None, scores=None):
    started = datetime.now(UTC) - timedelta(days=days_ago)
    row = LevelExamAttempt(
        user_id=user.id,
        from_level="A1",
        sections=[{"level": "A2", "question_ids": list(question_ids), "pass_percent": 70}],
        answers={},
        status=status,
        started_at=started,
        expires_at=started + timedelta(minutes=10),
        submitted_at=started + timedelta(minutes=5) if status == "submitted" else None,
        result_level=result,
        section_scores=scores,
    )
    db.add(row)
    await db.commit()
    return row


async def test_a_pool_the_learner_has_met_refuses_with_pool_exhausted(db, user):
    await _bank(db, {"A2": POOL})
    ids = sorted(str(q.id) for q in (await db.execute(select(QuestionItem))).scalars())
    oldest = await _past_sitting(db, user, ids[0:5], days_ago=20)
    await _past_sitting(db, user, ids[5:10], days_ago=15)
    await _past_sitting(db, user, ids[10:12], days_ago=10)  # 3 fresh left

    gate = await routes.get_eligibility(db, user)
    assert gate["reason"] == "pool_exhausted" and gate["available"] is False
    # Two more are needed: the second-oldest seen question leaves the window first.
    assert datetime.fromisoformat(gate["retry_at"]) == exam.as_utc(oldest.started_at) + exam.REUSE_WINDOW
    with pytest.raises(HTTPException) as raised:
        await routes.start_exam(db, user)
    assert raised.value.status_code == 403
    assert raised.value.details["reason"] == "pool_exhausted"

    # At exactly retry_at the gate opens, not a second later.
    reopens = datetime.fromisoformat(gate["retry_at"])
    assert (await exam.eligibility(db, user, now=reopens))["reason"] == "ready"


async def test_questions_seen_over_30_days_ago_are_fresh_again(db, user):
    await _bank(db, {"A2": POOL})
    ids = sorted(str(q.id) for q in (await db.execute(select(QuestionItem))).scalars())
    await _past_sitting(db, user, ids, days_ago=31)
    assert (await routes.get_eligibility(db, user))["reason"] == "ready"
    assert await exam.seen_question_ids(db, user.id) == set()


# --- the cooldown grows with failures in a row ------------------------------------


async def test_the_cooldown_grows_24h_72h_then_7_days(db, user):
    expected = [timedelta(hours=24), timedelta(hours=72), timedelta(days=7), timedelta(days=7)]
    for failures, cooldown in enumerate(expected, start=1):
        row = await _past_sitting(db, user, [], days_ago=50 - failures, status="submitted",
                                  scores=[{"level": "A2", "correct": 0, "total": 5, "passed": False, "graded": True}])
        # Counting stops at the cap: a fourth failure waits as long as the third.
        assert await exam.consecutive_failures(db, row, datetime.now(UTC)) == min(failures, len(exam.COOLDOWNS))
        assert await exam.retry_at(db, row) == exam.as_utc(row.submitted_at) + cooldown


async def test_a_sitting_left_open_past_its_deadline_escalates_like_a_failure(db, user):
    await _past_sitting(db, user, [], days_ago=10, status="expired")
    open_row = await _past_sitting(db, user, [], days_ago=5, status="in_progress")
    assert await exam.retry_at(db, open_row) == exam.as_utc(open_row.expires_at) + timedelta(hours=72)
    gate = await exam.eligibility(db, user, now=exam.as_utc(open_row.expires_at) + timedelta(hours=25))
    assert gate["reason"] == "cooldown"


async def test_failures_older_than_60_days_do_not_count(db, user):
    await _past_sitting(db, user, [], days_ago=90, status="expired")
    await _past_sitting(db, user, [], days_ago=70, status="expired")
    recent = await _past_sitting(db, user, [], days_ago=5, status="expired")
    assert await exam.consecutive_failures(db, recent, datetime.now(UTC)) == 1
    assert await exam.retry_at(db, recent) == exam.as_utc(recent.expires_at) + exam.COOLDOWNS[0]


async def test_an_excused_sitting_counts_toward_no_cooldown_and_stays_seen(db, user):
    await _bank(db, {"A2": POOL})
    ids = sorted(str(q.id) for q in (await db.execute(select(QuestionItem))).scalars())
    first = await _past_sitting(db, user, ids[:5], days_ago=3, status="expired")
    second = await _past_sitting(db, user, ids[5:10], days_ago=0.5, status="expired")
    assert (await routes.get_eligibility(db, user))["reason"] == "cooldown"

    await exam.excuse_sitting(db, user.id, second.id, datetime.now(UTC))
    await db.commit()
    assert second.status == "excused" and await exam.retry_at(db, second) is None
    assert (await routes.get_eligibility(db, user))["reason"] == "ready"
    assert set(ids[5:10]) <= await exam.seen_question_ids(db, user.id)
    # The next failure counts the earlier one, not the excused one.
    third = await _past_sitting(db, user, [], days_ago=0.1, status="expired")
    assert await exam.consecutive_failures(db, third, datetime.now(UTC)) == 2
    with pytest.raises(exam.SittingRefused) as refused:
        await exam.excuse_sitting(db, user.id, second.id, datetime.now(UTC))
    assert refused.value.details["reason"] == "not_a_failure"
    assert first.status == "expired"


async def test_a_pass_resets_the_cooldown_and_a_void_sitting_does_not_count(db, user):
    failed = [{"level": "A2", "correct": 0, "total": 5, "passed": False, "graded": True}]
    for days in (50, 49):
        await _past_sitting(db, user, [], days_ago=days, status="submitted", scores=failed)
    await _past_sitting(db, user, [], days_ago=48, status="submitted", result="A2",
                        scores=[{"level": "A2", "correct": 5, "total": 5, "passed": True, "graded": True}])
    lapsed = await _past_sitting(db, user, [], days_ago=47, status="expired")
    assert await exam.retry_at(db, lapsed) == exam.as_utc(lapsed.expires_at) + timedelta(hours=24)
    await _past_sitting(db, user, [], days_ago=46, status="submitted",
                        scores=[{"level": "A2", "correct": 0, "total": 1, "passed": False, "graded": False}])
    again = await _past_sitting(db, user, [], days_ago=45, status="submitted", scores=failed)
    assert await exam.retry_at(db, again) == exam.as_utc(again.submitted_at) + timedelta(hours=72)


async def test_a_second_failure_in_a_row_waits_72_hours_through_the_routes(db, user):
    await _bank(db, {"A2": POOL})
    await _past_sitting(db, user, [], days_ago=10, status="expired")
    paper = await routes.start_exam(db, user)
    result = await _submit(db, user, paper, set())
    submitted = (await db.get(LevelExamAttempt, uuid_of(paper))).submitted_at
    assert datetime.fromisoformat(result["retry_at"]) == exam.as_utc(submitted) + timedelta(hours=72)
    gate = await routes.get_eligibility(db, user)
    assert (gate["reason"], gate["retry_at"]) == ("cooldown", result["retry_at"])


# --- races: one grade per sitting, one open sitting per learner --------------------


async def test_a_submit_that_read_a_stale_open_sitting_is_refused(db, user):
    from sqlalchemy.orm.attributes import set_committed_value

    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    await _submit(db, user, paper, {"A2"})
    # What a second request that read the row before the first committed holds.
    attempt = await db.get(LevelExamAttempt, uuid_of(paper))
    set_committed_value(attempt, "status", "in_progress")

    with pytest.raises(HTTPException) as raised:
        await _submit(db, user, paper, set())
    assert raised.value.status_code == 409
    assert (attempt.status, attempt.result_level) == ("submitted", "A2")
    assert len((await db.execute(select(LevelAssessmentTest))).scalars().all()) == 1


async def test_a_second_start_resumes_the_open_sitting(db, user):
    await _bank(db, {"A2": POOL})
    first = await routes.start_exam(db, user)
    second = await routes.start_exam(db, user)
    assert first["attempt_id"] == second["attempt_id"]
    assert len((await db.execute(select(LevelExamAttempt))).scalars().all()) == 1


# --- AI-drafted questions and the size of a section's pool ----------------------


async def _ai_bank(db, level: str, count: int, *, approve: bool, active: bool | None = None) -> list[QuestionItem]:
    rows = []
    for i in range(count):
        row = QuestionItem(
            prompt=f"{level} drafted question {i}",
            question_type="mcq",
            options=["right", "wrong one", "wrong two", "wrong three"],
            answer={"correct": "right"},
            explanation=f"drafted why {level}-{i}",
            difficulty_level=level,
            is_active=False,
            review_state=question_review.NEEDS_REVIEW,
            provenance={"origin": "ai"},
        )
        if approve:
            question_review.apply_review(row, decision="approve", reviewer_id="r", reason=None, now=datetime.now(UTC))
        if active is not None:
            row.is_active = active
        db.add(row)
        rows.append(row)
    await db.commit()
    return rows


async def test_a_level_needs_a_full_pool_of_servable_questions_to_be_on_the_paper(db, user):
    await _bank(db, {"A2": exam.MIN_SECTION_POOL - 1})
    assert (await routes.get_eligibility(db, user))["reason"] == "no_questions"
    assert await exam.build_paper(db, "A1") == []

    await _bank(db, {"A2": 1})
    assert (await routes.get_eligibility(db, user))["reason"] == "ready"
    assert [s["level"] for s in await exam.build_paper(db, "A1")] == ["A2"]


async def test_a_drafted_question_is_never_drawn_before_it_is_approved(db, user):
    await _bank(db, {"A2": POOL - 1})
    # active=True is what a careless SQL update would leave behind; the exam still refuses it
    await _ai_bank(db, "A2", 5, approve=False, active=True)
    assert (await routes.get_eligibility(db, user))["reason"] == "no_questions"

    approved = await _ai_bank(db, "A2", 1, approve=True)
    assert (await routes.get_eligibility(db, user))["reason"] == "ready"
    pool, _ = await exam._section_pool(db, "A2")
    assert all(question_review.is_servable(q) for q in pool) and len(pool) == POOL

    approved[0].options = ["right", "wrong one", "wrong two", "changed afterwards"]
    await db.commit()
    assert (await routes.get_eligibility(db, user))["reason"] == "no_questions"


async def test_a_full_pool_of_approved_c2_questions_lets_a_c1_learner_reach_c2(db, user):
    user.certified_level = user.level = "C1"
    await db.commit()
    assert (await routes.get_eligibility(db, user))["reason"] == "no_questions"

    await _ai_bank(db, "C2", POOL, approve=True)
    assert (await routes.get_eligibility(db, user))["target_level"] == "C2"
    paper = await routes.start_exam(db, user)
    assert [s["level"] for s in paper["sections"]] == ["C2"]
    result = await _submit(db, user, paper, {"C2"})
    assert (result["result_level"], result["certified_level"]) == ("C2", "C2")


# --- the key is shown for passed sections only ------------------------------------


async def _result(db, user, right: set[str], bank=None):
    await _bank(db, bank or {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    submitted = await _submit(db, user, paper, right)
    return submitted, await routes.get_exam_result(uuid_of(paper), db, user)


def _by_level(review: dict) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for question in review["questions"]:
        grouped.setdefault(question["level"], []).append(question)
    return grouped


async def test_a_failed_section_does_not_show_its_key(db, user):
    submitted, review = await _result(db, user, {"A2"})  # B1 fails

    levels = _by_level(review)
    assert all(q["correct_answer"] == "right" and q["hidden"] is False for q in levels["A2"])
    assert all(q["explanation"] for q in levels["A2"])
    for question in levels["B1"]:
        assert question["hidden"] is True
        assert not {"correct_answer", "is_correct", "explanation"} & set(question)
    assert [(s["level"], s["hidden"]) for s in review["sections"]] == [("A2", False), ("B1", True)]
    assert [s["hidden"] for s in submitted["sections"]] == [False, True]


async def test_nothing_above_a_failed_first_section_shows_its_key(db, user):
    submitted, review = await _result(db, user, {"B1"})  # A2 fails, B1 is perfect but behind it
    assert all(q["hidden"] and "correct_answer" not in q for q in review["questions"])
    assert review["score"] is None and submitted["score"] is None
    assert review["sections"] == [
        {"level": "A2", "hidden": True, "passed": False, "graded": True},
        {"level": "B1", "hidden": True},
    ]


async def test_a_passed_sitting_shows_every_key(db, user):
    _, review = await _result(db, user, {"A2", "B1"})
    assert all(q["hidden"] is False and q["correct_answer"] == "right" for q in review["questions"])
    assert not any(s["hidden"] for s in review["sections"])


async def test_a_lapsed_sitting_shows_no_key(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    attempt = await db.get(LevelExamAttempt, uuid_of(paper))
    attempt.status = "expired"
    attempt.submitted_at = datetime.now(UTC)
    await db.commit()
    review = await routes.get_exam_result(uuid_of(paper), db, user)
    assert all(q["hidden"] and "correct_answer" not in q for q in review["questions"])
    assert review["retry_at"]


async def test_a_hidden_section_carries_no_scores_and_the_score_counts_what_is_shown(db, user):
    submitted, review = await _result(db, user, {"A2"})  # A2 5/5, B1 0/5

    for sections in (submitted["sections"], review["sections"]):
        # Where the run stopped says so, without a count.
        assert next(s for s in sections if s["level"] == "B1") == {
            "level": "B1", "hidden": True, "passed": False, "graded": True,
        }
        assert {"correct", "total", "passed", "graded"} <= set(next(s for s in sections if s["level"] == "A2"))
    # Only A2 is shown; counting B1 as well would read 50.0
    assert submitted["score"] == review["score"] == 100.0


async def test_a_curated_exam_still_lets_approved_ai_questions_into_the_draw(db, user):
    await _bank(db, {"A2": POOL})
    curated = [str(q.id) for q in (await db.execute(select(QuestionItem))).scalars()]
    db.add(TestExam(title="A2 exam", level="A2", question_ids=curated, is_published=True))
    approved = await _ai_bank(db, "A2", 3, approve=True)
    await _ai_bank(db, "A2", 2, approve=False)
    await db.commit()

    pool, _ = await exam._section_pool(db, "A2")
    assert {q.id for q in approved} <= {q.id for q in pool}
    assert len(pool) == POOL + 3 and all(question_review.is_servable(q) for q in pool)


# --- what a sitting leaves behind -------------------------------------------------


async def test_a_closed_sitting_keeps_the_retry_time_it_told_the_learner(db, user, monkeypatch):
    await _bank(db, {"A2": POOL})
    paper = await routes.start_exam(db, user)
    result = await _submit(db, user, paper, set())
    monkeypatch.setattr(exam, "COOLDOWNS", (timedelta(days=30),) * 3)
    assert (await routes.get_eligibility(db, user))["retry_at"] == result["retry_at"]

    await exam.excuse_sitting(db, user.id, uuid_of(paper), datetime.now(UTC))
    assert (await db.get(LevelExamAttempt, uuid_of(paper))).retry_at is None


async def test_every_question_shown_is_recorded_with_its_outcome(db, user):
    await _bank(db, {"A2": POOL, "B1": POOL})
    paper = await routes.start_exam(db, user)
    rows = (await db.execute(select(ExamItemExposure))).scalars().all()
    assert len(rows) == 2 * exam.SECTION_SIZE
    assert {(r.answered, r.correct) for r in rows} == {(None, None)}

    edited = await db.get(QuestionItem, rows[0].question_id)
    edited.explanation = "changed while the learner was sitting"
    await db.commit()
    await _submit(db, user, paper, {"A2"})
    rows = {r.question_id: r for r in (await db.execute(select(ExamItemExposure))).scalars()}
    assert rows.pop(edited.id).correct is None
    level = {q["id"]: s["level"] for s in paper["sections"] for q in s["questions"]}
    assert all(r.correct is (level[str(qid)] == "A2") for qid, r in rows.items())


async def test_a_lapsed_sitting_is_closed_by_the_next_start(db, user):
    await _bank(db, {"A2": POOL})
    lapsed = await _past_sitting(db, user, [], days_ago=5, status="in_progress")
    await routes.start_exam(db, user)
    assert lapsed.status == "expired" and lapsed.submitted_at is None
    assert exam.as_utc(lapsed.retry_at) == exam.as_utc(lapsed.expires_at) + exam.COOLDOWNS[0]
