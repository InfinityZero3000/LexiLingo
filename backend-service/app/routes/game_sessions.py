"""Playing and finishing a game session."""

import logging
import math
import random
import uuid
from datetime import datetime, timezone
from typing import Callable

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.ai_service_client import AIServiceClient
from app.core.cefr import CEFR_LEVEL_SET
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.crud.games import (
    GAME_SESSION_TTL_SECONDS,
    get_game_session_for_update,
)
from app.models.games import GameSession
from app.models.user import User
from app.schemas.games import (
    GameAttemptRequest,
    GameItemRequest,
    GameSessionCompleteRequest,
    GameSessionCompleteResponse,
    HangmanHintRequest,
)
from app.schemas.proficiency import GradedBatch, ProficiencyLevel
from app.services import check_achievements_for_user, unit_milestones
from app.services import game_completion_service as game_completion
from app.services import game_play_service as game_play
from app.services.audio_rate_limit import enforce_tts_rate_limit
from app.services.exercise_evidence import record_exercise_results_best_effort
from app.services.game_scoring_service import (
    GameScoringError,
    score_game,
)
from app.services.item_effects_service import ItemEffectsService
from app.services.proficiency_service import ProficiencyService
from app.services.streak_service import update_user_streak
from app.services.xp_service import (
    XP_SOURCE_CAPS,
    award_xp_transaction,
    get_existing_xp_award,
    invalidate_reward_caches,
    lock_reward_user,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/games", tags=["Games"])

# Ceiling for Double XP x Score Multiplier on one game.
MAX_COMBINED_ITEM_MULTIPLIER = 3.0


def combined_item_multiplier(xp_boost: float, session_data: dict) -> float:
    """Double XP and this session's Score Multiplier stack, up to a ceiling,
    so two 2x items cannot quadruple a game."""
    score_multiplier = max(1, session_data.get("score_multiplier", 1) or 1)
    return min(MAX_COMBINED_ITEM_MULTIPLIER, max(1.0, xp_boost) * score_multiplier)


async def _open_session(db: AsyncSession, session_id: uuid.UUID, user: User) -> GameSession:
    """The learner's own protocol-2 session, locked, still being played."""
    session = await get_game_session_for_update(db, session_id=session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Game session not found.")
    if session.completed_at is not None or session.xp_awarded:
        raise HTTPException(status.HTTP_409_CONFLICT, "Game session is already completed.")
    if (session.session_data or {}).get("protocol") != game_play.PROTOCOL:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the game with protocol=2.")
    started_at = session.started_at or session.created_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if (datetime.now(timezone.utc) - started_at).total_seconds() > GAME_SESSION_TTL_SECONDS:
        raise HTTPException(status.HTTP_410_GONE, "Game session has expired.")
    return session


async def _play(
    db: AsyncSession,
    session_id: uuid.UUID,
    user: User,
    step: Callable[[str, dict], tuple[dict, dict]],
) -> dict:
    session = await _open_session(db, session_id, user)
    try:
        data, result = step(session.game_type, dict(session.session_data or {}))
    except game_play.PlayError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    session.session_data = data
    await db.commit()
    return result


@router.post("/sessions/{session_id}/attempt")
async def attempt_game_item(
    session_id: uuid.UUID,
    body: GameAttemptRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Grade one answer. The item's answer is returned only once it is resolved."""
    return await _play(db, session_id, current_user, lambda game, data: game_play.attempt(
        game, data, body.item_id, body.answer,
        attempt_id=str(body.attempt_id) if body.attempt_id else None,
    ))


@router.post("/sessions/{session_id}/resolve")
async def resolve_game_item(
    session_id: uuid.UUID,
    body: GameItemRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Time ran out, the learner skipped or gave up: a miss, and its answer."""
    return await _play(db, session_id, current_user,
                       lambda _game, data: game_play.give_up(data, body.item_id))


@router.post("/sessions/{session_id}/hint")
async def hangman_hint(
    session_id: uuid.UUID,
    body: HangmanHintRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Hangman hint 2 (definition) or 3 (a letter); its XP cost is charged at completion."""
    def step(game: str, data: dict) -> tuple[dict, dict]:
        if game != "hangman":
            raise game_play.PlayError("Hints are a hangman feature")
        return game_play.hangman_hint(data, body.item_id, body.level, random.SystemRandom())
    return await _play(db, session_id, current_user, step)


@router.get("/sessions/{session_id}/items/{item_id}/audio")
async def game_item_audio(
    session_id: uuid.UUID,
    item_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Spelling bee: the word is what is heard, so it is spoken here."""
    await enforce_tts_rate_limit(current_user.id)
    session = await _open_session(db, session_id, current_user)
    if session.game_type != "spelling_bee":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No audio for this game.")
    try:
        item = game_play._item(session.session_data or {}, item_id)
    except game_play.PlayError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    await db.commit()  # release the row lock before the slow TTS call
    try:
        audio, media_type = await AIServiceClient().synthesize_speech(
            text=str(item["answer"]), authorization=request.headers.get("authorization")
        )
    except httpx.HTTPError as exc:
        logger.warning("Game audio synthesis failed: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Audio unavailable") from exc
    return Response(content=audio, media_type=media_type,
                    headers={"Cache-Control": "private, max-age=3600"})


MIN_GAME_SECONDS = 5


SECONDS_PER_ITEM = 1.0


@router.post(
    "/sessions/{session_id}/complete",
    response_model=GameSessionCompleteResponse,
)
async def complete_game_session(
    session_id: uuid.UUID,
    body: GameSessionCompleteRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    session = await get_game_session_for_update(db, session_id=session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Game session not found.",
        )
    if session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This game session belongs to another user.",
        )
    if session.completed_at is not None:
        existing_award = await get_existing_xp_award(
            db=db,
            user=current_user,
            source="game",
            source_id=str(session.id),
        )
        practice = (session.session_data or {}).get("practice_only")
        # A session that earned nothing (every answer wrong, or an old practice
        # session) has no XP row to find; only one that earned XP must have one.
        if existing_award is None and (session.xp_earned or 0) > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Completed game session has no XP transaction.",
            )
        score_result = (session.session_data or {}).get("score_result") or {}
        return GameSessionCompleteResponse(
            session_id=str(session.id),
            game_type=session.game_type,
            score=score_result.get("score", session.correct_answers or 0),
            correct_count=session.correct_answers or 0,
            total_count=session.total_questions or 0,
            raw_xp=score_result.get("raw_xp", session.xp_earned or 0),
            penalties=score_result.get("penalties", 0),
            base_xp=score_result.get(
                "base_xp",
                existing_award.base_xp if existing_award else 0,
            ),
            xp_awarded=existing_award.xp_awarded if existing_award else 0,
            bonus_gems_awarded=score_result.get("bonus_gems_awarded", 0),
            award_status="practice" if practice else "already_awarded",
            duration_seconds=session.duration_seconds or 0,
            rescued_count=len(score_result.get("rescued_ids") or []),
            xp_reduced_by_repeats=score_result.get("xp_reduced_by_repeats", 0),
            xp_result=existing_award.to_dict() if existing_award else None,
        )
    if session.xp_awarded:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Game session is in an inconsistent completion state.",
        )

    started_at = session.started_at or session.created_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    completed_at = datetime.now(timezone.utc)
    duration_seconds = max(0, int((completed_at - started_at).total_seconds()))
    if duration_seconds > GAME_SESSION_TTL_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Game session has expired.",
        )
    session_data = session.session_data or {}
    if session_data.get("protocol") != game_play.PROTOCOL:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the game with protocol=2.")
    # First: the learner-error rows below take a key-share lock on the user, and
    # upgrading it later deadlocks two completions at once. It also makes two
    # parallel completions see each other in the overlap check.
    await lock_reward_user(db, current_user)
    expected_items = session_data.get("expected_items") or []
    skip_tokens = session_data.get("skip_tokens", 0)
    skipped = session_data.get("skipped_items", [])
    saved = [*skipped, *session_data.get("clover_rescues", [])]
    # Every answer was graded as it came in; the client's list is ignored.
    submitted_answers = game_play.graded_answers(session_data)
    hint_penalty = game_play.hint_penalty(session_data)

    try:
        score = score_game(
            game_type=session.game_type,
            expected_items=expected_items,
            submitted_answers=submitted_answers,
            hint_penalty=hint_penalty,
        )
    except GameScoringError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    # A second per answered item at least: a person cannot answer faster, a
    # script can. Unanswered items do not count, so leaving early still completes.
    answered = {item_id.strip() for item_id in game_play.answered_ids(session_data)}
    answered_count = len(answered)
    if duration_seconds < max(MIN_GAME_SECONDS, math.ceil(SECONDS_PER_ITEM * answered_count)):
        # A purchased skip can legitimately finish a one-word round at once.
        covers_skipped_round = (
            score.correct_count == 0
            and len(score.incorrect_ids.difference(skipped)) <= skip_tokens
            and score.incorrect_ids.difference(skipped).issubset(
                rescued_id.strip() for rescued_id in body.rescued_ids
            )
        )
        if not covers_skipped_round:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Game session completed too quickly.",
            )

    # Only course challenges carry a unit assigned by the server at start.
    course_round = bool(session_data.get("unit_id"))
    submitted_by_id = {a["id"].strip(): a["answer"] for a in submitted_answers}
    await game_completion.record_game_misses(
        db,
        current_user.id,
        session,
        expected_items=expected_items,
        incorrect_ids=score.incorrect_ids,
        answered=answered,
        submitted_by_id=submitted_by_id,
        course_round=course_round,
        completed_at=completed_at,
    )

    # Successful clovers and skip tokens restore XP after incorrect answers
    # have been recorded for learning. Each saved use covers one distinct miss.
    rescue_budget = sum(
        1 for rolled in (session_data.get("lucky_clovers") or []) if rolled is True
    ) + skip_tokens
    xp_by_id = {
        str(item["id"]).strip(): int(item["xp_value"]) for item in expected_items
    }
    # Current games bind each rescue to the outcome as it happens. Only
    # older sessions can have unassigned rolls or tokens to reconcile.
    rescued_ids = [key for key in dict.fromkeys(saved) if key in score.incorrect_ids]
    for raw_id in body.rescued_ids:
        rescued_id = raw_id.strip()
        if rescue_budget <= 0:
            break
        if rescued_id in rescued_ids or rescued_id not in score.incorrect_ids:
            continue
        rescued_ids.append(rescued_id)
        rescue_budget -= 1
    rescued_xp = sum(xp_by_id[rescued_id] for rescued_id in rescued_ids)
    base_xp = score.final_base_xp + rescued_xp

    paid_keys: list[str] = []
    xp_reduced_by_repeats = 0
    practice = await game_completion.overlaps_a_paid_session(
        db, current_user.id, session.id, started_at, completed_at
    )
    if practice:
        # Paid play time cannot overlap: a session run alongside one that was
        # already paid is practice. It is still graded and still teaches.
        base_xp = 0
        session_data = {**session_data, "practice_only": True}
        session.session_data = session_data
    else:
        decay = await game_completion.apply_repeat_decay(
            db,
            current_user.id,
            expected_items=expected_items,
            xp_by_id=xp_by_id,
            paid_ids=[i for i in xp_by_id if i not in score.incorrect_ids] + rescued_ids,
            base_xp=base_xp,
            completed_at=completed_at,
        )
        # What the learner actually lost is measured after the per-award cap.
        cap = XP_SOURCE_CAPS["game"]
        xp_reduced_by_repeats = min(base_xp, cap) - min(decay.base_xp, cap)
        base_xp, paid_keys = decay.base_xp, decay.paid_keys

    item_multiplier = combined_item_multiplier(
        await ItemEffectsService(db).get_xp_multiplier(current_user.id),
        session_data,
    )
    xp_result = await award_xp_transaction(
        db=db,
        user=current_user,
        source="game",
        base_xp=base_xp,
        source_id=str(session.id),
        source_detail=session.game_type,
        # Computed above from the server's own start/finish times, not from
        # body.client_duration_seconds.
        duration_seconds=duration_seconds,
        commit=False,
        item_multiplier=item_multiplier,
    )

    session_score = score.correct_count * session_data.get("score_multiplier", 1)
    session.score = session_score
    session.correct_answers = score.correct_count
    session.total_questions = score.total_count
    session.duration_seconds = duration_seconds
    session.xp_earned = xp_result.xp_awarded
    # `games_completed` counts these. A round left without an answer is not a played game.
    session.xp_awarded = answered_count > 0 or xp_result.xp_awarded > 0
    session.completed_at = completed_at
    bonus_gems = await unit_milestones.reward_scramble(db, session)
    session.session_data = {
        **session_data,
        # Only server-graded attempts count toward daily challenges.
        "challenge_answers": answered_count,
        "client_duration_seconds": body.client_duration_seconds,
        "hints_used": body.hints_used,
        "score_result": {
            "score": session_score,
            "bonus_gems_awarded": bonus_gems,
            "raw_xp": score.raw_xp,
            "penalties": score.penalties,
            "base_xp": base_xp,
            "rescued_ids": rescued_ids,
            "rescued_xp": rescued_xp,
            "paid_keys": paid_keys,
            "xp_reduced_by_repeats": xp_reduced_by_repeats,
        },
    }
    if answered_count > 0:
        try:
            await update_user_streak(db, current_user.id)
        except Exception as e:
            logger.error("Error updating streak on game completion: %s", e, exc_info=True)
    await db.commit()
    await invalidate_reward_caches(current_user.id)

    # Only server-assigned course rounds may contribute proficiency evidence.
    level_code = session.cefr_level
    if course_round and answered and level_code in CEFR_LEVEL_SET:
        total = len(answered)
        correct = len(answered - score.incorrect_ids)
        await record_exercise_results_best_effort(
            db,
            current_user,
            [
                GradedBatch(
                    answered_count=total,
                    correct_count=correct,
                    exercise_type="game",
                    skill=ProficiencyService.skill_for_game(session.game_type),
                    difficulty_level=ProficiencyLevel(level_code),
                    is_correct=correct >= total,
                    score=100.0 * correct / total,
                    time_spent_seconds=duration_seconds,
                )
            ],
            # The response and the achievement check below still read it.
            refresh=(session,),
        )

    try:
        unlocked_achievements = await check_achievements_for_user(
            db,
            current_user.id,
            "game_complete",
        )
        if unlocked_achievements:
            await db.commit()
    except Exception:
        logger.exception(
            "Achievement evaluation failed after game session %s",
            session.id,
        )
        await db.rollback()
        await db.refresh(session)

    return GameSessionCompleteResponse(
        session_id=str(session.id),
        game_type=session.game_type,
        score=session_score,
        correct_count=score.correct_count,
        total_count=score.total_count,
        raw_xp=score.raw_xp,
        penalties=score.penalties,
        base_xp=base_xp,
        xp_awarded=xp_result.xp_awarded,
        bonus_gems_awarded=bonus_gems,
        award_status=(
            "practice" if practice
            else "awarded" if xp_result.xp_awarded > 0
            else "no_reward"
        ),
        duration_seconds=duration_seconds,
        rescued_count=len(rescued_ids),
        xp_reduced_by_repeats=xp_reduced_by_repeats,
        xp_result=xp_result.to_dict(),
    )
