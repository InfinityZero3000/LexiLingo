"""Learning-effectiveness study routes: consent, papers, assignment, practice, withdrawal."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select, update

from app.models.learner_state import LearnerConceptState
from app.models.learning_eval import LearningEvalAttempt, LearningEvalEnrollment
from app.models.proficiency import ExerciseAttempt
from app.services.learning_effectiveness_eval import ISOMORPHIC_CONCEPT_PAIRS
from app.services.learning_eval_study import CONSENT_VERSION, CONTROL, PRACTICE
from scripts.seed_learning_eval_exams import seed_learning_eval_exams

API = "/api/v1/learning-eval"
CONCEPTS = {p.concept_id for p in ISOMORPHIC_CONCEPT_PAIRS}


@pytest.fixture(autouse=True)
def no_ai_diagnosis():
    with patch("app.services.exercise_evidence.diagnose_error", autospec=True, return_value=None), patch(
        "app.services.exercise_evidence.invalidate_learner_card", autospec=True, return_value=None
    ):
        yield


@pytest.fixture
async def papers(db_session):
    await seed_learning_eval_exams(db_session)


async def _consent(client, headers):
    r = await client.post(f"{API}/consent", json={"consent_version": CONSENT_VERSION}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _answer_all(paper, right: bool):
    """Correct-looking answers are not knowable client-side; 'wrong' is anything not an option."""
    return {q["id"]: ("zzz" if not right else (q["options"][0] if q["options"] else "zzz")) for q in paper["questions"]}


async def _sit_pre(client, headers):
    paper = (await client.post(f"{API}/pre/start", headers=headers)).json()
    r = await client.post(f"{API}/attempts/{paper['attempt_id']}/submit", json={"answers": _answer_all(paper, True)}, headers=headers)
    assert r.status_code == 200, r.text
    return paper, r.json()


async def _shift_pre_back(db, user, days: float):
    await db.execute(
        update(LearningEvalAttempt)
        .where(LearningEvalAttempt.form == "pre")  # one learner per test
        .values(submitted_at=datetime.now(UTC) - timedelta(days=days))
    )
    await db.commit()


async def test_nothing_happens_without_consent(async_client, auth_headers, papers):
    status = (await async_client.get(f"{API}/status", headers=auth_headers)).json()
    assert status["phase"] == "consent" and status["consent_version"] == CONSENT_VERSION
    r = await async_client.post(f"{API}/pre/start", headers=auth_headers)
    assert r.status_code == 403
    assert r.json()["error"]["details"]["reason"] == "not_available"


async def test_stale_consent_text_is_refused(async_client, auth_headers, papers):
    r = await async_client.post(f"{API}/consent", json={"consent_version": "old"}, headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "stale_consent"


async def test_paper_hides_answers_and_resumes_on_reload(async_client, auth_headers, papers):
    await _consent(async_client, auth_headers)
    first = (await async_client.post(f"{API}/pre/start", headers=auth_headers)).json()
    again = (await async_client.post(f"{API}/pre/start", headers=auth_headers)).json()
    assert first["attempt_id"] == again["attempt_id"]
    assert len(first["questions"]) == 30
    assert Counter(q["type"] for q in first["questions"]) == {"multiple_choice": 15, "typed": 15}
    for q in first["questions"]:
        assert set(q) == {"id", "type", "prompt", "options"}
    typed = str([q for q in first["questions"] if q["type"] == "typed"]).lower()
    # typed items show only the prefix ("dead___"), never the word they accept
    for word in ("deadline", "curriculum", "symptom", "innovation", "reservation"):
        assert word not in typed


async def test_pre_submit_assigns_concepts_once_and_seeds_only_practice(
    async_client, auth_headers, papers, db_session, test_user
):
    await _consent(async_client, auth_headers)
    _, result = await _sit_pre(async_client, auth_headers)
    assert result["answers_revealed"] is False and "items" not in result
    assert result["status_after"]["phase"] == "practice"

    enrollment = (await db_session.execute(select(LearningEvalEnrollment))).scalar_one()
    await db_session.refresh(enrollment)
    arms = enrollment.assignment
    assert set(arms) == CONCEPTS
    counts = Counter(arms.values())
    assert abs(counts[PRACTICE] - counts[CONTROL]) <= 1
    assert set(enrollment.assignment_inputs) == CONCEPTS and enrollment.assigned_at is not None

    states = (await db_session.execute(select(LearnerConceptState.concept_id))).scalars().all()
    eval_states = {s.removeprefix("eval:") for s in states if s.startswith("eval:")}
    assert eval_states == {c for c, arm in arms.items() if arm == PRACTICE}

    # the pre result never reveals answers before the post-test
    r = await async_client.get(f"{API}/attempts/{result['attempt_id']}/result", headers=auth_headers)
    assert r.json()["answers_revealed"] is False


async def test_a_second_submit_is_refused_and_assignment_never_moves(
    async_client, auth_headers, papers, db_session
):
    await _consent(async_client, auth_headers)
    paper, _ = await _sit_pre(async_client, auth_headers)
    before = (await db_session.execute(select(LearningEvalEnrollment.assignment))).scalar_one()
    r = await async_client.post(f"{API}/attempts/{paper['attempt_id']}/submit", json={"answers": {}}, headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "closed"
    after = (await db_session.execute(select(LearningEvalEnrollment.assignment))).scalar_one()
    assert before == after


async def test_a_lapsed_pre_test_voids_the_learner(async_client, auth_headers, papers, db_session):
    await _consent(async_client, auth_headers)
    paper = (await async_client.post(f"{API}/pre/start", headers=auth_headers)).json()
    await db_session.execute(
        update(LearningEvalAttempt).values(expires_at=datetime.now(UTC) - timedelta(minutes=5))
    )
    await db_session.commit()
    r = await async_client.post(f"{API}/attempts/{paper['attempt_id']}/submit", json={"answers": {}}, headers=auth_headers)
    assert r.status_code == 410
    status = (await async_client.get(f"{API}/status", headers=auth_headers)).json()
    assert status["phase"] == "void"
    assert (await async_client.post(f"{API}/pre/start", headers=auth_headers)).status_code == 403


async def test_post_test_opens_on_day_seven_and_flags_late_sittings(
    async_client, auth_headers, papers, db_session, test_user
):
    await _consent(async_client, auth_headers)
    await _sit_pre(async_client, auth_headers)
    r = await async_client.post(f"{API}/post/start", headers=auth_headers)
    assert r.status_code == 403 and "post_opens_at" in r.json()["error"]["details"]

    await _shift_pre_back(db_session, test_user, days=11)
    post = (await async_client.post(f"{API}/post/start", headers=auth_headers)).json()
    done = (
        await async_client.post(f"{API}/attempts/{post['attempt_id']}/submit", json={"answers": {}}, headers=auth_headers)
    ).json()
    assert done["late"] is True and done["answers_revealed"] is True
    assert all("correct_answer" in item for item in done["items"])
    assert done["status_after"]["phase"] == "done"
    # with the post-test in, the pre-test answers are revealed too
    pre_id = done["status_after"]["pre"]["attempt_id"]
    assert (await async_client.get(f"{API}/attempts/{pre_id}/result", headers=auth_headers)).json()["answers_revealed"]


async def test_practice_serves_only_due_practice_concepts_and_feeds_both_engines(
    async_client, auth_headers, papers, db_session, test_user
):
    await _consent(async_client, auth_headers)
    await _sit_pre(async_client, auth_headers)
    enrollment = (await db_session.execute(select(LearningEvalEnrollment))).scalar_one()
    await db_session.refresh(enrollment)
    practice = {c for c, arm in enrollment.assignment.items() if arm == PRACTICE}

    # right after the Pre-test nothing is due yet
    nothing = (await async_client.get(f"{API}/practice/next", headers=auth_headers)).json()
    assert nothing["item"] is None and nothing["next_due_at"]

    await db_session.execute(
        update(LearnerConceptState).values(next_review_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db_session.commit()
    item = (await async_client.get(f"{API}/practice/next", headers=auth_headers)).json()["item"]
    concept = item["id"].split("#")[0]
    assert concept in practice
    assert "accepted" not in str(item)

    r = await async_client.post(f"{API}/practice/answer", json={"item_id": item["id"], "answer": "zzz"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["correct"] is False and r.json()["correct_answer"]
    attempts = (await db_session.execute(select(ExerciseAttempt.exercise_type))).scalars().all()
    assert attempts == ["learning_eval_practice"]  # skill engine
    state = (
        await db_session.execute(select(LearnerConceptState).where(LearnerConceptState.concept_id == f"eval:{concept}"))
    ).scalar_one()
    await db_session.refresh(state)
    assert state.attempt_count == 3  # two Pre items + this answer: the schedule engine
    # the practice answer reached the schedule discounted by its format
    from app.models.learner_state import LearnerObservationEvent
    from app.services.learner_state import FORMAT_CONFIDENCE

    event = (
        await db_session.execute(
            select(LearnerObservationEvent).where(
                LearnerObservationEvent.concept_id == f"eval:{concept}",
                LearnerObservationEvent.payload["source"].as_string() == "exercise",
            )
        )
    ).scalar_one()
    fmt = "multiple_choice" if item["type"] == "multiple_choice" else "fill_blank"
    assert event.confidence == pytest.approx(0.8 * FORMAT_CONFIDENCE[fmt])

    # replaying the same item is refused: the next item for that concept has moved on
    again = await async_client.post(f"{API}/practice/answer", json={"item_id": item["id"], "answer": "x"}, headers=auth_headers)
    assert again.status_code == 409


async def test_control_concepts_cannot_be_practised(async_client, auth_headers, papers, db_session):
    await _consent(async_client, auth_headers)
    await _sit_pre(async_client, auth_headers)
    enrollment = (await db_session.execute(select(LearningEvalEnrollment))).scalar_one()
    await db_session.refresh(enrollment)
    control = next(c for c, arm in enrollment.assignment.items() if arm == CONTROL)
    r = await async_client.post(f"{API}/practice/answer", json={"item_id": f"{control}#0", "answer": "x"}, headers=auth_headers)
    assert r.status_code == 403 and r.json()["error"]["details"]["reason"] == "not_practice_concept"


async def test_practice_closes_a_day_before_the_post_test(async_client, auth_headers, papers, db_session, test_user):
    await _consent(async_client, auth_headers)
    await _sit_pre(async_client, auth_headers)
    await _shift_pre_back(db_session, test_user, days=6.5)
    status = (await async_client.get(f"{API}/status", headers=auth_headers)).json()
    assert status["phase"] == "wait"
    r = await async_client.get(f"{API}/practice/next", headers=auth_headers)
    assert r.status_code == 403 and r.json()["error"]["details"]["phase"] == "wait"


async def test_study_concepts_never_reach_the_general_due_queue(async_client, auth_headers, papers, db_session):
    await _consent(async_client, auth_headers)
    await _sit_pre(async_client, auth_headers)
    await db_session.execute(
        update(LearnerConceptState).values(next_review_at=datetime.now(UTC) - timedelta(days=1))
    )
    await db_session.commit()
    r = await async_client.get("/api/v1/concepts/due", headers=auth_headers)
    assert r.status_code == 200
    assert not [i for i in r.json().get("items", r.json() if isinstance(r.json(), list) else []) if "eval:" in str(i)]
    assert "eval:" not in r.text


async def test_withdraw_stop_keeps_data_and_delete_erases_it(
    async_client, auth_headers, papers, db_session, test_user
):
    await _consent(async_client, auth_headers)
    await _sit_pre(async_client, auth_headers)
    stopped = (await async_client.post(f"{API}/withdraw", json={"scope": "stop"}, headers=auth_headers)).json()
    assert stopped["phase"] == "withdrawn"
    assert (await db_session.execute(select(LearningEvalAttempt))).scalars().all()

    await async_client.post(f"{API}/withdraw", json={"scope": "delete"}, headers=auth_headers)
    assert (await db_session.execute(select(LearningEvalAttempt))).scalars().all() == []
    states = (await db_session.execute(select(LearnerConceptState.concept_id))).scalars().all()
    assert not [s for s in states if s.startswith("eval:")]
    enrollment = (await db_session.execute(select(LearningEvalEnrollment))).scalar_one()
    await db_session.refresh(enrollment)
    assert enrollment.withdrawal_scope == "delete" and enrollment.withdrawn_phase == "practice"
    assert enrollment.assignment is None

    again = await async_client.post(f"{API}/consent", json={"consent_version": CONSENT_VERSION}, headers=auth_headers)
    assert again.status_code == 409 and again.json()["error"]["details"]["reason"] == "withdrawn"


async def test_without_papers_nobody_can_enrol_into_a_dead_end(async_client, auth_headers):
    status = (await async_client.get(f"{API}/status", headers=auth_headers)).json()
    assert status["papers_ready"] is False
    r = await async_client.post(f"{API}/consent", json={"consent_version": CONSENT_VERSION}, headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["details"]["reason"] == "no_paper"


async def _complete_study(client, headers, db):
    await _consent(client, headers)
    await _sit_pre(client, headers)
    await _shift_pre_back(db, None, days=7.5)
    post = (await client.post(f"{API}/post/start", headers=headers)).json()
    answers = {q["id"]: (q["options"][1] if q["options"] else "nope") for q in post["questions"]}
    r = await client.post(f"{API}/attempts/{post['attempt_id']}/submit", json={"answers": answers}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_admin_report_analyses_completed_learners_pseudonymously(
    async_client, auth_headers, admin_headers, papers, db_session, test_user
):
    user_email = test_user.email
    user_id = str(test_user.id)
    await _complete_study(async_client, auth_headers, db_session)

    r = await async_client.get(
        "/api/v1/admin/learning-eval/report?include_rows=true", headers=admin_headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["flow"]["analysed"] == 1 and body["primary"]["n_learners"] == 1
    assert len(body["rows"]) == 15
    assert {row["arm"] for row in body["rows"]} == {"practice", "control"}
    assert user_email not in r.text and user_id not in r.text
    assert "primary_itt" in body["markdown"]


async def test_admin_report_needs_analytics_permission(async_client, auth_headers):
    r = await async_client.get("/api/v1/admin/learning-eval/report", headers=auth_headers)
    assert r.status_code in (401, 403)


async def test_post_reminder_is_sent_once_and_stops_after_the_post_test(
    async_client, auth_headers, papers, db_session, test_user, monkeypatch
):
    from app.core.config import settings
    from app.models.notification import Notification
    from app.services.learning_eval_reminders import POST_OPEN, run_post_reminders

    monkeypatch.setattr(settings, "LEARNING_EVAL_REMINDERS_ENABLED", True)

    class _Push:
        sent: list[str] = []

        async def send_nurture(self, *, tokens, kind, title, body, route):
            self.sent.append(kind)
            return True

    await _consent(async_client, auth_headers)
    await _sit_pre(async_client, auth_headers)
    now = datetime.now(UTC)
    assert (await run_post_reminders(db_session, now, push=_Push()))["selected"] == 0  # day 0

    await _shift_pre_back(db_session, None, days=7.2)
    first = await run_post_reminders(db_session, now, push=_Push())
    again = await run_post_reminders(db_session, now, push=_Push())
    assert first["inbox"] == 1 and again["duplicate"] == 1
    kinds = (await db_session.execute(select(Notification.type))).scalars().all()
    assert kinds == [POST_OPEN]

    post = (await async_client.post(f"{API}/post/start", headers=auth_headers)).json()
    await async_client.post(f"{API}/attempts/{post['attempt_id']}/submit", json={"answers": {}}, headers=auth_headers)
    assert (await run_post_reminders(db_session, now, push=_Push()))["selected"] == 0



async def test_losing_the_consent_race_resumes_instead_of_failing(papers, db_session, test_user):
    """The insert collides with a row another request committed; only the savepoint rolls back."""
    from app.services import learning_eval_service as svc

    db_session.add(
        LearningEvalEnrollment(
            user_id=test_user.id, consent_version=CONSENT_VERSION, item_bank_version="x", status="consented"
        )
    )
    await db_session.commit()
    real = svc.get_enrollment
    calls = {"n": 0}

    async def first_miss(db, user_id):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real(db, user_id)

    with patch.object(svc, "get_enrollment", side_effect=first_miss):
        got = await svc.consent(db_session, test_user, CONSENT_VERSION, datetime.now(UTC))
    assert got.user_id == test_user.id and calls["n"] == 2


async def test_an_abandoned_pre_test_counts_as_void_in_the_flow(
    async_client, auth_headers, papers, db_session
):
    from app.services.learning_eval_report import load_study

    await _consent(async_client, auth_headers)
    await async_client.post(f"{API}/pre/start", headers=auth_headers)
    await db_session.execute(update(LearningEvalAttempt).values(expires_at=datetime.now(UTC) - timedelta(hours=1)))
    await db_session.commit()
    _, flow = await load_study(db_session)
    assert flow["void_pre_lapsed"] == 1 and flow.get("randomised", 0) == 0
