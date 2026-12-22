"""Session power-ups and server-verified XP rescue on completion."""

import uuid
from datetime import UTC, datetime, timedelta
from collections import Counter
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.routes.games import complete_game_session
from app.schemas.games import GameSessionCompleteRequest
from app.services import game_play_service as play
from app.services.item_effects_service import ItemEffectsService


@pytest.fixture(autouse=True)
def _no_other_sessions():
    """Completion reads the learner's other sessions (overlap, decay); a mock db has none."""
    with patch("app.routes.games.lock_reward_user", new_callable=AsyncMock), patch(
        "app.services.game_completion_service.overlaps_a_paid_session", new_callable=AsyncMock, return_value=False,
    ), patch(
        "app.services.game_completion_service.reward_keys_paid_since", new_callable=AsyncMock, return_value=Counter(),
    ):
        yield


def _service(item_type="lucky_clover", effects=None):
    inventory = MagicMock(quantity=1)
    shop_item = MagicMock(
        item_type=item_type, effects={"chance": 0.3} if effects is None else effects
    )
    shop_item.name = item_type.replace("_", " ").title()
    # The user-row lock, then the inventory row, then the shop item.
    results = [MagicMock(), MagicMock(), MagicMock()]
    results[1].scalar_one_or_none.return_value = inventory
    results[2].scalar_one_or_none.return_value = shop_item
    db = MagicMock()
    db.execute = AsyncMock(side_effect=results)
    db.commit = AsyncMock()
    return ItemEffectsService(db), inventory, db


def _patched(session, roll):
    rng = MagicMock()
    rng.random.return_value = roll
    return (
        patch(
            "app.crud.games.get_game_session_for_update",
            new_callable=AsyncMock,
            return_value=session,
        ),
        patch("app.services.item_effects_service.secrets.SystemRandom", return_value=rng),
    )


def _session(user_id, **over):
    s = MagicMock()
    s.id = uuid.uuid4()
    s.user_id = user_id
    s.game_type = "grammar_quiz"
    s.started_at = datetime.now(UTC) - timedelta(seconds=20)
    s.created_at = s.started_at
    s.completed_at = None
    s.xp_awarded = False
    s.session_data = {"expected_items": []}
    for k, v in over.items():
        setattr(s, k, v)
    return s


class TestUseCloverWithSession:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("roll,rescue", [(0.1, True), (0.9, False)])
    async def test_roll_is_stored_and_item_consumed(self, roll, rescue):
        user_id = uuid.uuid4()
        session = _session(user_id)
        service, inventory, db = _service()
        p1, p2 = _patched(session, roll)
        with p1, p2:
            ok, _, effects = await service.use_item(
                user_id, uuid.uuid4(), game_session_id=uuid.uuid4()
            )
        assert ok is True
        assert effects["rescue"] is rescue
        assert effects["chance"] == 0.3
        assert session.session_data["lucky_clovers"] == [rescue]
        assert inventory.quantity == 0
        db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_refused_for_completed_session_without_consuming(self):
        user_id = uuid.uuid4()
        session = _session(user_id, completed_at=datetime.now(UTC))
        service, inventory, db = _service()
        p1, p2 = _patched(session, 0.1)
        with p1, p2:
            ok, message, effects = await service.use_item(
                user_id, uuid.uuid4(), game_session_id=uuid.uuid4()
            )
        assert ok is False and effects is None
        assert "completed" in message
        assert inventory.quantity == 1
        db.commit.assert_not_awaited()
        assert "lucky_clovers" not in session.session_data

    @pytest.mark.asyncio
    async def test_refused_for_another_users_session(self):
        user_id = uuid.uuid4()
        session = _session(uuid.uuid4())
        service, inventory, db = _service()
        p1, p2 = _patched(session, 0.1)
        with p1, p2:
            ok, _, _ = await service.use_item(
                user_id, uuid.uuid4(), game_session_id=uuid.uuid4()
            )
        assert ok is False
        assert inventory.quantity == 1

    @pytest.mark.asyncio
    async def test_without_session_keeps_legacy_behaviour(self):
        user_id = uuid.uuid4()
        service, inventory, db = _service()
        ok, _, effects = await service.use_item(user_id, uuid.uuid4())
        assert ok is True
        assert "rescue" not in effects
        assert inventory.quantity == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("session_values", "message"),
    [
        (None, "not found"),
        ({"game_type": "matching"}, "unavailable"),
        ({"started_at": datetime.now(UTC) - timedelta(hours=3)}, "expired"),
        ({"xp_awarded": True}, "completed"),
    ],
)
async def test_invalid_skip_token_session_keeps_inventory(session_values, message):
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    session = (
        _session(user_id, **session_values) if session_values is not None else None
    )
    service, inventory, db = _service("skip_token", {"skip": True})
    with patch(
        "app.crud.games.get_game_session_for_update",
        new=AsyncMock(return_value=session),
    ) as lock:
        ok, detail, effects = await service.use_item(
            user_id, uuid.uuid4(), game_session_id=session_id
        )

    assert not ok
    assert message in detail
    assert effects is None
    assert inventory.quantity == 1
    db.commit.assert_not_awaited()
    lock.assert_awaited_once_with(db, session_id=session_id, user_id=user_id)
    if session is not None:
        assert "skip_tokens" not in session.session_data


@pytest.mark.asyncio
async def test_reapplying_score_multiplier_keeps_inventory():
    user_id = uuid.uuid4()
    session = _session(user_id, game_type="word_scramble")
    session.session_data["score_multiplier"] = 2
    service, inventory, db = _service("score_multiplier", {"multiplier": 2})
    with patch(
        "app.crud.games.get_game_session_for_update",
        new=AsyncMock(return_value=session),
    ):
        ok, detail, effects = await service.use_item(
            user_id, uuid.uuid4(), game_session_id=session.id
        )

    assert not ok
    assert "already active" in detail
    assert effects is None
    assert inventory.quantity == 1
    assert session.session_data["score_multiplier"] == 2
    db.commit.assert_not_awaited()


def _complete_session(user_id, rolls):
    s = MagicMock()
    s.id = uuid.uuid4()
    s.user_id = user_id
    s.game_type = "grammar_quiz"
    s.started_at = datetime.now(UTC) - timedelta(seconds=20)
    s.created_at = s.started_at
    s.completed_at = None
    s.xp_awarded = False
    s.session_data = {
        "lucky_clovers": rolls,
        "expected_items": [
            {"id": "1", "answer": "is", "xp_value": 10},
            {"id": "2", "answer": "are", "xp_value": 7},
            {"id": "3", "answer": "am", "xp_value": 5},
        ],
    }
    return s


async def _complete(session, user_id, rescued_ids, *, answers=None):
    user = MagicMock()
    user.id = user_id
    db = MagicMock()
    db.commit = AsyncMock()
    xp_result = MagicMock(xp_awarded=0)
    xp_result.to_dict.return_value = {}
    with patch(
        "app.routes.games.get_game_session_for_update",
        new_callable=AsyncMock, return_value=session,
    ), patch(
        "app.routes.games.award_xp_transaction",
        new_callable=AsyncMock, return_value=xp_result,
    ) as award, patch(
        "app.services.game_completion_service.record_learner_error", new_callable=AsyncMock
    ) as lapse, patch(
        "app.services.game_completion_service.record_game_grammar_lapse", new_callable=AsyncMock
    ), patch(
        "app.services.game_completion_service.record_game_vocab_lapse", new_callable=AsyncMock
    ), patch(
        "app.routes.games.ItemEffectsService.get_xp_multiplier",
        new_callable=AsyncMock, return_value=1.0,
    ), patch(
        "app.routes.games.update_user_streak", new_callable=AsyncMock
    ), patch(
        "app.services.exercise_evidence.record_exercise_results_for_user", new_callable=AsyncMock
    ), patch(
        "app.routes.games.check_achievements_for_user",
        new_callable=AsyncMock, return_value=[],
    ), patch("app.routes.games.invalidate_reward_caches", new_callable=AsyncMock):
        answers = answers if answers is not None else [
            {"id": "1", "answer": "is"},
            {"id": "2", "answer": "wrong"},
            {"id": "3", "answer": "wrong"},
        ]
        data = session.session_data
        if "outcomes" not in data:
            # Protocol 2: each answer was graded by /attempt as it came in.
            expected = {i["id"]: i["answer"] for i in data["expected_items"]}
            data["protocol"] = 2
            data["outcomes"] = {
                a["id"]: {"correct": a["answer"].casefold() == expected[a["id"]].casefold(),
                          "answer": a["answer"]}
                for a in answers if a["id"] in expected
            }
        response = await complete_game_session(
            session_id=session.id,
            body=GameSessionCompleteRequest(answers=answers, rescued_ids=rescued_ids),
            db=db,
            current_user=user,
        )
    return response, award, lapse


class TestCompletionWithRescue:
    @pytest.mark.asyncio
    async def test_recent_hangman_round_requires_paid_skip_for_immediate_completion(self):
        user_id = uuid.uuid4()
        session = _complete_session(user_id, [])
        session.game_type = "hangman"
        session.started_at = datetime.now(UTC)
        session.session_data = {
            "expected_items": [{"id": "1", "answer": "cat", "xp_value": 8}],
        }
        answers = [{"id": "1", "answer": ""}]
        with pytest.raises(HTTPException, match="completed too quickly"):
            await _complete(session, user_id, ["1"], answers=answers)

        session.session_data["skip_tokens"] = 1
        result, _, _ = await _complete(session, user_id, ["1"], answers=answers)
        assert (result.correct_count, result.rescued_count, result.base_xp) == (0, 1, 8)

    @pytest.mark.asyncio
    async def test_skip_token_and_multiplier_persist_in_completion_and_replay(self):
        user_id = uuid.uuid4()
        session = _complete_session(user_id, [])
        session.game_type = "word_scramble"
        powerups = [
            ("skip_token", {"skip": True}),
            ("score_multiplier", {"multiplier": 2}),
        ]
        with patch(
            "app.crud.games.get_game_session_for_update",
            new=AsyncMock(return_value=session),
        ):
            for item_type, effects in powerups:
                service, inventory, db = _service(item_type, effects)
                ok, _, applied = await service.use_item(
                    user_id, uuid.uuid4(), game_session_id=session.id
                )
                assert ok
                assert applied == {**effects, "item_type": item_type}
                assert inventory.quantity == 0
                db.commit.assert_awaited_once()

        assert session.session_data["skip_tokens"] == 1
        assert session.session_data["score_multiplier"] == 2
        first, award, lapse = await _complete(session, user_id, ["2", "3"])
        assert (first.score, first.correct_count, first.total_count) == (2, 1, 3)
        assert (first.base_xp, first.rescued_count) == (17, 1)
        assert award.await_args.kwargs["base_xp"] == 17
        assert lapse.await_count == 2
        assert session.score == session.session_data["score_result"]["score"] == 2
        assert session.session_data["score_result"]["rescued_ids"] == ["2"]

        awarded = MagicMock(xp_awarded=17, base_xp=17)
        awarded.to_dict.return_value = {}
        with patch(
            "app.routes.games.get_game_session_for_update",
            new=AsyncMock(return_value=session),
        ), patch(
            "app.routes.games.get_existing_xp_award",
            new=AsyncMock(return_value=awarded),
        ):
            replay = await complete_game_session(
                session_id=session.id,
                body=GameSessionCompleteRequest(rescued_ids=["3"]),
                db=MagicMock(),
                current_user=MagicMock(id=user_id),
            )
        assert replay.award_status == "already_awarded"
        assert (replay.score, replay.correct_count, replay.base_xp) == (2, 1, 17)
        assert replay.rescued_count == 1

    @pytest.mark.asyncio
    async def test_rescued_xp_added_and_evidence_kept(self):
        uid = uuid.uuid4()
        s = _complete_session(uid, [True])
        response, award, lapse = await _complete(s, uid, ["2"])
        assert response.correct_count == 1
        assert response.raw_xp == 10
        assert response.base_xp == 17
        assert response.rescued_count == 1
        assert award.await_args.kwargs["base_xp"] == 17
        assert lapse.await_count == 2
        assert s.correct_answers == 1
        assert s.session_data["score_result"]["rescued_ids"] == ["2"]
        assert s.session_data["score_result"]["rescued_xp"] == 7

    @pytest.mark.asyncio
    async def test_capped_at_successful_rolls(self):
        uid = uuid.uuid4()
        s = _complete_session(uid, [False, True, False])
        response, _, _ = await _complete(s, uid, ["3", "2"])
        assert response.rescued_count == 1
        assert response.base_xp == 15

    @pytest.mark.asyncio
    async def test_invalid_and_duplicate_ids_ignored(self):
        uid = uuid.uuid4()
        s = _complete_session(uid, [True, True, True])
        response, _, _ = await _complete(s, uid, ["1", "nope", "2", "2"])
        assert response.rescued_count == 1
        assert response.base_xp == 17

    @pytest.mark.asyncio
    async def test_no_rolls_no_rescue(self):
        uid = uuid.uuid4()
        s = _complete_session(uid, [])
        response, _, _ = await _complete(s, uid, ["2"])
        assert response.rescued_count == 0
        assert response.base_xp == 10

    @pytest.mark.asyncio
    async def test_replay_returns_same_numbers(self):
        uid = uuid.uuid4()
        s = _complete_session(uid, [True])
        first, _, _ = await _complete(s, uid, ["2"])
        s.completed_at = datetime.now(UTC)
        s.xp_awarded = True
        s.correct_answers = first.correct_count
        s.total_questions = first.total_count
        s.duration_seconds = first.duration_seconds
        award = MagicMock(xp_awarded=0, base_xp=17)
        award.to_dict.return_value = {}
        user = MagicMock(id=uid)
        with patch(
            "app.routes.games.get_game_session_for_update",
            new_callable=AsyncMock, return_value=s,
        ), patch(
            "app.routes.games.get_existing_xp_award",
            new_callable=AsyncMock, return_value=award,
        ):
            again = await complete_game_session(
                session_id=s.id,
                body=GameSessionCompleteRequest(rescued_ids=["3"]),
                db=MagicMock(), current_user=user,
            )
        assert again.base_xp == first.base_xp == 17
        assert again.rescued_count == 1
        assert again.award_status == "already_awarded"


@pytest.mark.asyncio
@pytest.mark.parametrize("roll, expected_xp", [(0.1, 12), (0.9, 7)])
async def test_skip_and_clover_rescue_the_actual_items_not_the_clients_choice(roll, expected_xp):
    user_id = uuid.uuid4()
    session = _complete_session(user_id, [])
    session.session_data["protocol"] = 2
    for item in ["lucky_clover", "skip_token"]:
        service, _, _ = _service(item, {})
        lock, random = _patched(session, roll)
        with lock, random:
            ok, _, _ = await service.use_item(
                user_id, uuid.uuid4(), game_session_id=session.id, game_item_id="2",
            )
        assert ok
    # Skip on 2 leaves the clover for 3. Answer 1 is a more valuable miss.
    data, _ = play.attempt("grammar_quiz", session.session_data, "3", "wrong")
    session.session_data, _ = play.attempt("grammar_quiz", data, "1", "wrong")
    result, _, lapse = await _complete(session, user_id, ["1", "1"])
    assert result.base_xp == expected_xp
    assert result.correct_count == 0
    assert result.total_count == 3
    # A skip restores XP without evidence. A clover restores XP only,
    # so the wrong answer on item 3 still counts for learning on either roll.
    assert lapse.await_count == 2
    assert {call.kwargs["correct_answer"] for call in lapse.await_args_list} == {"is", "am"}
    assert set(session.session_data["score_result"]["rescued_ids"]) == (
        {"2", "3"} if roll < 0.3 else {"2"}
    )
