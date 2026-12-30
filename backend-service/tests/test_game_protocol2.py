"""Game protocol 2: answers stay on the server and every attempt is graded there."""

import random
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.clients.ai_service_client import AIServiceClient
from app.models.games import GameSession
from app.models.learner_state import LearnerConceptState
from app.services import game_play_service as play

BASE = "/api/v1/games"
SECRET = play.SECRET_KEYS | {"definition_hint", "hint2_definition"}


def _keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


async def _start(client, headers, path, **params):
    resp = await client.get(f"{BASE}/{path}", params={"protocol": 2, **params}, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
class TestNoKeyInTheSession:
    @pytest.mark.parametrize("path", [
        "word-scramble", "matching", "spelling-bee", "hangman", "fill-blank", "grammar-quiz",
    ])
    async def test_nothing_that_states_the_answer_ships(self, async_client, auth_headers, path):
        body = await _start(async_client, auth_headers, path)
        assert body["protocol"] == 2
        if path == "matching":
            # The left column is the prompt. Check its exact shape separately
            # so only these labels may carry a public "word" field.
            labels = body.pop("words")
            assert labels and all(set(label) == {"word_id", "word"} for label in labels)
            assert sorted(label["word"] for label in labels) == sorted(body["words_column"])
        leaked = _keys(body) & SECRET
        assert not leaked, leaked
        if path == "hangman":
            assert set(body["pattern"]) <= {"_", " ", "-", "'"}

    async def test_a_client_without_protocol_2_is_refused(self, async_client, auth_headers):
        for params in ({}, {"protocol": 1}):
            resp = await async_client.get(f"{BASE}/grammar-quiz", params=params, headers=auth_headers)
            assert resp.status_code == 422


@pytest.mark.asyncio
class TestAttempts:
    async def test_a_quiz_answer_is_graded_once_and_then_revealed(self, async_client, auth_headers):
        quiz = await _start(async_client, auth_headers, "grammar-quiz", count=3)
        q = quiz["questions"][0]
        url = f"{BASE}/sessions/{quiz['session_id']}/attempt"
        first = (await async_client.post(url, headers=auth_headers,
                                         json={"item_id": str(q["id"]), "answer": "nonsense"})).json()
        assert first["resolved"] is True and first["correct"] is False
        right = first["reveal"]["correct_answer"]
        assert right in q["options"] and first["reveal"]["explanation"]
        again = (await async_client.post(url, headers=auth_headers,
                                         json={"item_id": str(q["id"]), "answer": right})).json()
        assert again["correct"] is False and again["replayed"] is True

    async def test_a_scramble_miss_reveals_nothing(self, async_client, auth_headers):
        game = await _start(async_client, auth_headers, "word-scramble", count=3)
        w = game["words"][0]
        url = f"{BASE}/sessions/{game['session_id']}/attempt"
        miss = (await async_client.post(url, headers=auth_headers,
                                        json={"item_id": w["word_id"], "answer": "zzzz"})).json()
        assert miss == {"resolved": False, "correct": False}
        gave_up = (await async_client.post(f"{BASE}/sessions/{game['session_id']}/resolve",
                                           headers=auth_headers, json={"item_id": w["word_id"]})).json()
        word = gave_up["reveal"]["word"]
        assert sorted(word.upper()) == sorted(w["shuffled_letters"])

    async def test_completion_pays_from_outcomes_not_from_claims(self, async_client, auth_headers, db_session):
        quiz = await _start(async_client, auth_headers, "grammar-quiz", count=3)
        sid = quiz["session_id"]
        for q in quiz["questions"]:
            await async_client.post(f"{BASE}/sessions/{sid}/attempt", headers=auth_headers,
                                    json={"item_id": str(q["id"]), "answer": "nonsense"})
        with patch("app.routes.game_sessions.GAME_SESSION_TTL_SECONDS", 10**6), \
             patch("app.routes.game_sessions.datetime") as clock:
            from datetime import datetime, timedelta, timezone
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(seconds=30)
            done = await async_client.post(
                f"{BASE}/sessions/{sid}/complete", headers=auth_headers,
                json={"answers": [{"id": f"claim-{n}", "answer": "x" * 500} for n in range(300)]},
            )
        assert done.status_code == 200, done.text
        assert done.json()["correct_count"] == 0 and done.json()["xp_awarded"] == 0
        stored = await db_session.scalar(select(GameSession.session_data).where(GameSession.id == UUID(sid)))
        assert "score_result" in stored and "claim-1" not in str(stored)

    async def test_audio_is_spoken_on_the_server(self, async_client, auth_headers):
        await _start(async_client, auth_headers, "word-scramble", count=3)  # stores words
        game = await _start(async_client, auth_headers, "spelling-bee", count=3)
        w = game["words"][0]
        assert w["audio_url"] == f"/games/sessions/{game['session_id']}/items/{w['word_id']}/audio"
        with patch.object(AIServiceClient, "synthesize_speech", autospec=True,
                          return_value=(b"RIFF", "audio/wav")) as tts:
            resp = await async_client.get(f"/api/v1{w['audio_url']}", headers=auth_headers)
        assert resp.content == b"RIFF"
        assert tts.call_args.kwargs["text"]


# ── pure rules ──────────────────────────────────────────────────────────────

def _data(game_answer="cat", **extra):
    return {"protocol": 2, "max_lives": 2, "hint_costs": [3, 4],
            "expected_items": [{"id": "w", "answer": game_answer, "xp_value": 10,
                                "options": ["cat", "dog", "cow", "pig"],
                                "reveal": {"word": game_answer, "definition": "a pet"}}],
            **extra}


def test_hangman_is_won_and_lost_on_the_server():
    data, r = play.attempt("hangman", _data(), "w", "c")
    assert r["hit"] and r["positions"]["c"] == [0] and not r["resolved"]
    data, _ = play.attempt("hangman", data, "w", "a")
    data, won = play.attempt("hangman", data, "w", "t")
    assert won["resolved"] and won["correct"] and won["reveal"]["word"] == "cat"

    data, _ = play.attempt("hangman", _data(), "w", "x")
    data, lost = play.attempt("hangman", data, "w", "y")
    assert lost["resolved"] and not lost["correct"] and lost["misses"] == 2


def test_a_shield_absorbs_one_miss():
    data, _ = play.apply_powerup("hangman", _data(), "mistake_shield", None, random.Random(1))
    data, r = play.attempt("hangman", data, "w", "x")
    assert r["misses"] == 0 and data["shields"] == 0
    assert r["shield_used"] and not r["shield_active"]
    data, _ = play.apply_powerup("hangman", data, "mistake_shield", "w", random.Random(1))
    data, repeated = play.attempt("hangman", data, "w", "x")
    assert not repeated["shield_used"] and repeated["shield_active"]
    assert repeated["misses"] == 0 and data["shields"] == 1


def test_hints_are_charged_by_the_server():
    data, r = play.hangman_hint(_data(), "w", 2, random.Random(1))
    assert r["definition"] == "a pet"
    data, first = play.hangman_hint(data, "w", 3, random.Random(1))
    data, replay = play.hangman_hint(data, "w", 3, random.Random(2))
    assert first == replay and len(replay["positions"]) == 1
    data, extra = play.apply_powerup("hangman", data, "reveal_hint", "w", random.Random(3))
    assert len(extra["hangman"]["positions"]) == 2
    assert play.hint_penalty(data) == 7


def test_powerups_work_from_the_server_key():
    rng = random.Random(3)
    _, e = play.apply_powerup("grammar_quiz", _data(), "reveal_hint", "w", rng)
    assert len(e["eliminate"]) == 2 and "cat" not in e["eliminate"]
    data, e = play.apply_powerup("word_scramble", _data(), "reveal_hint", "w", rng)
    assert e["reveal"] == {"position": 0, "letter": "C"}
    _, e = play.apply_powerup("word_scramble", data, "reveal_hint", "w", rng)
    assert e["reveal"] == {"position": 1, "letter": "A"}
    data, e = play.apply_powerup("matching", _data(), "pair_swap", None, rng)
    assert e["pair"] == {"word_id": "w", "match_text": "cat"}
    assert play.graded_answers(data) == [{"id": "w", "answer": "cat"}]


def test_a_spelling_miss_is_final_unless_shielded():
    _, r = play.attempt("spelling_bee", _data(), "w", "kat")
    assert r["resolved"] and r["reveal"]["word"] == "cat"
    _, r = play.attempt("spelling_bee", _data(shields=1), "w", "kat")
    assert r == {"resolved": False, "correct": False, "shield_used": True}


def test_extra_heart_adds_what_the_item_says():
    data, _ = play.apply_powerup("hangman", _data(), "extra_heart", None, random.Random(1),
                                 {"lives": 3})
    assert data["extra_lives"] == 3


def test_an_empty_translation_is_refused_not_spent():
    with pytest.raises(play.PlayError):
        play.apply_powerup("spelling_bee", _data(), "translate_hint", "w", random.Random(1))
    data = _data()
    data["expected_items"][0]["reveal"]["vietnamese_translation"] = "con mèo"
    _, e = play.apply_powerup("spelling_bee", data, "translate_hint", "w", random.Random(1))
    assert e["translation"] == "con mèo"


def _scramble_hint(data, slots):
    return play.apply_powerup(
        "word_scramble", data, "reveal_hint", "w", random.Random(1), scramble_slots=slots,
    )


def test_scramble_reveal_follows_edits_and_preserves_paid_tiles():
    data, effect = _scramble_hint(_data("enormous"), ["e", "N"] + [None] * 6)
    assert effect == {"reveal": {"position": 2, "letter": "O"}}
    # Removing E opens an earlier slot, while the paid O stays locked.
    data, effect = _scramble_hint(data, [None, "N", "O"] + [None] * 5)
    assert effect == {"reveal": {"position": 0, "letter": "E"}}
    _, effect = _scramble_hint(data, ["E", "N", "O"] + [None] * 5)
    assert effect == {"reveal": {"position": 3, "letter": "R"}}
    assert "outcomes" not in data


def test_scramble_reveal_understands_legacy_session_count_and_legacy_clients():
    data, effect = _scramble_hint(_data("enormous", reveals={"w": 1}), ["E", "N"] + [None] * 6)
    assert effect["reveal"] == {"position": 2, "letter": "O"}
    _, effect = _scramble_hint(data, None)
    assert effect["reveal"] == {"position": 1, "letter": "N"}


def test_scramble_reveal_repairs_full_board_without_stealing_a_correct_duplicate():
    _, effect = _scramble_hint(_data("enormous"), list("ENORMUOS"))
    assert effect["reveal"] == {"position": 5, "letter": "O", "source_position": 6}


@pytest.mark.parametrize("slots", [[None], ["C", "C", None], ["Z", None, None], list("CAT")])
def test_scramble_reveal_refuses_impossible_or_already_correct_boards(slots):
    with pytest.raises(play.PlayError):
        _scramble_hint(_data(), slots)


@pytest.mark.parametrize("game", ["grammar_quiz", "fill_blank"])
def test_quiz_reveal_requires_a_new_elimination_and_leaves_a_distractor(game):
    rng = random.Random(1)
    data = _data()
    data["expected_items"][0]["options"] = ["cat", "cow", "cow", "dog"]
    data, effect = play.apply_powerup(game, data, "reveal_hint", "w", rng)
    assert effect["eliminate"] in (["cow"], ["dog"])
    _, retry = play.apply_powerup(game, data, "reveal_hint", "w", rng)
    assert retry == {**effect, "replayed": True}

    data = _data()
    data["expected_items"][0]["options"] = ["cat", "dog"]
    with pytest.raises(play.PlayError):
        play.apply_powerup(game, data, "reveal_hint", "w", rng)


def test_translation_cannot_be_spent_twice_or_after_resolution():
    rng = random.Random(1)
    data = _data()
    data["expected_items"][0]["reveal"]["vietnamese_translation"] = "con mèo"
    translated, _ = play.apply_powerup("word_scramble", data, "translate_hint", "w", rng)
    resolved, _ = play.give_up(data, "w")
    _, retry = play.apply_powerup("word_scramble", translated, "translate_hint", "w", rng)
    assert retry == {"translation": "con mèo", "replayed": True}
    with pytest.raises(play.PlayError):
        play.apply_powerup("word_scramble", resolved, "translate_hint", "w", rng)
    with pytest.raises(play.PlayError):
        _scramble_hint(resolved, [None] * 3)


def test_shielded_spelling_attempt_retries_do_not_count_as_a_second_miss():
    attempt_id = str(uuid4())
    data, first = play.attempt("spelling_bee", _data(shields=1), "w", "kat", attempt_id=attempt_id)
    data, replay = play.attempt("spelling_bee", data, "w", "kat", attempt_id=attempt_id)
    for response in (first, replay):
        assert response["shield_used"] and not response["resolved"] and "reveal" not in response
    _, second = play.attempt("spelling_bee", data, "w", "kat", attempt_id=str(uuid4()))
    assert second["resolved"] and not second["correct"]


@pytest.mark.parametrize("game", ["word_scramble", "matching"])
def test_a_resent_wrong_answer_is_one_miss(game):
    attempt_id = str(uuid4())
    data, first = play.attempt(game, _data(), "w", "wrong", attempt_id=attempt_id)
    data, replay = play.attempt(game, data, "w", "wrong", attempt_id=attempt_id)
    assert replay == first and data["misses"] == {"w": 1}
    data, _ = play.attempt(game, data, "w", "wrong", attempt_id=str(uuid4()))
    assert data["misses"] == {"w": 2}


def test_rescued_pair_preserves_the_match_on_replay_and_cannot_be_swapped_again():
    data = _data(active_clover=True)
    data["expected_items"][0]["reveal"]["match_text"] = "cat"
    data, first = play.attempt("matching", data, "w", "wrong")
    data, retry = play.attempt("matching", data, "w", "cat")
    for response in (first, retry):
        assert response["resolved"] and response["rescued"] and not response["correct"]
        assert response["reveal"]["match_text"] == "cat"
    assert data["clover_rescues"] == ["w"]
    assert play.graded_answers(data) == [{"id": "w", "answer": "wrong"}]
    with pytest.raises(play.PlayError):
        play.apply_powerup("matching", data, "pair_swap", None, random.Random(1))


def test_matching_miss_after_a_lost_rescue_is_explicitly_unprotected():
    data = _data(active_clover=True)
    data["expected_items"].append({"id": "other", "answer": "dog"})
    data, _ = play.attempt("matching", data, "w", "dog")
    data, miss = play.attempt("matching", data, "other", "cat")
    assert miss == {"resolved": False, "correct": False, "rescued": False}
    assert "other" not in data["outcomes"]
    data, _ = play.attempt("matching", data, "other", "dog")
    _, replay = play.attempt("matching", data, "other", "cat")
    assert replay["correct"] and replay["replayed"]


def test_a_resent_last_miss_still_says_it_was_not_rescued():
    data = _data()
    for _ in range(play.MAX_RETRY_MISSES):
        data, lost = play.attempt("matching", data, "w", "dog")
    assert lost["resolved"] and lost["rescued"] is False
    _, replay = play.attempt("matching", data, "w", "dog")
    assert replay == {**lost, "replayed": True}


def test_only_items_the_learner_answered_are_evidence():
    data = _data()
    data["expected_items"] = [
        {"id": i, "answer": "cat", "xp_value": 5, "reveal": {}}
        for i in ("right", "wrong", "gave_up", "skipped", "blank", "never_seen")
    ]
    data, _ = play.attempt("spelling_bee", data, "right", "cat")
    data, _ = play.attempt("spelling_bee", data, "wrong", "kat")
    data, _ = play.give_up(data, "gave_up")
    data, _ = play.give_up(data, "skipped")
    data["skipped_items"] = ["skipped"]
    data, _ = play.attempt("spelling_bee", data, "blank", " ")

    assert play.answered_ids(data) == {"right", "wrong"}
    assert len(play.graded_answers(data)) == 6


@pytest.mark.parametrize("game", ["grammar_quiz", "fill_blank", "matching"])
@pytest.mark.parametrize("answer", ["", "   ", "wrong"])
def test_clover_rescue_only_records_nonblank_attempts(game, answer):
    data, result = play.attempt(game, _data(active_clover=True), "w", answer)
    assert result["rescued"] and not result["correct"]
    assert play.answered_ids(data) == ({"w"} if answer.strip() else set())


def test_a_lost_hangman_word_is_evidence_and_a_swapped_pair_is_not():
    data = _data(max_lives=1)
    data, lost = play.attempt("hangman", data, "w", "z")
    assert lost["resolved"] and not lost["correct"]
    assert play.answered_ids(data) == {"w"}

    data, _ = play.apply_powerup("matching", _data(), "pair_swap", None, random.Random(1))
    assert play.answered_ids(data) == set()


def test_a_session_opened_before_the_answered_flag_still_completes():
    data = _data(outcomes={
        "right": {"correct": True, "answer": "cat"},
        "wrong": {"correct": False, "answer": "kat"},
        "gave_up": {"correct": False, "answer": ""},
        "blank": {"correct": False, "answer": "   "},
    })
    assert play.answered_ids(data) == {"right", "wrong"}


@pytest.mark.asyncio
@pytest.mark.parametrize("answers", [0, 2])
async def test_quitting_records_only_the_answered_questions(
    async_client, auth_headers, db_session, answers
):
    quiz = await _start(async_client, auth_headers, "grammar-quiz", count=5)
    session = f"{BASE}/sessions/{quiz['session_id']}"
    for question in quiz["questions"][:answers]:
        await async_client.post(f"{session}/attempt", headers=auth_headers,
                                json={"item_id": str(question["id"]), "answer": "nonsense"})
    with patch("app.services.game_completion_service.record_learner_error", autospec=True) as errors, \
         patch("app.services.exercise_evidence.record_exercise_results_for_user", autospec=True) as evidence, \
         patch("app.routes.game_sessions.datetime", wraps=datetime) as clock:
        clock.now.side_effect = lambda tz=None: datetime.now(tz) + timedelta(seconds=30)
        done = await async_client.post(f"{session}/complete", headers=auth_headers, json={
            "answers": [], "client_duration_seconds": 30,
        })
    assert done.status_code == 200, done.text
    assert done.json()["total_count"] == len(quiz["questions"])
    assert errors.await_count == answers
    assert await db_session.scalar(select(LearnerConceptState.concept_id)) is None
    evidence.assert_not_awaited()
