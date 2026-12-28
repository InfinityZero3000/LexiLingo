"""Real PostgreSQL regressions for rewards shared by every progress surface."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.games import XPTransaction
from app.models.gamification import LeaderboardEntry
from app.models.progress import DailyActivity, LessonAttempt, LessonCompletion
from app.models.user import User
from app.models.vocabulary import UserVocabulary, VocabularyReview


async def _assert_totals(session, user_id, expected):
    user = await session.get(User, user_id, populate_existing=True)
    ledger = await session.scalar(
        select(func.coalesce(func.sum(XPTransaction.amount), 0)).where(
            XPTransaction.user_id == user_id
        )
    )
    daily = await session.scalar(
        select(func.coalesce(func.sum(DailyActivity.xp_earned), 0)).where(
            DailyActivity.user_id == user_id
        )
    )
    weekly = await session.scalar(
        select(func.coalesce(func.sum(LeaderboardEntry.xp_earned), 0)).where(
            LeaderboardEntry.user_id == user_id
        )
    )
    assert (user.total_xp, ledger, daily, weekly) == (expected,) * 4


async def test_lesson_reward_is_visible_in_every_projection_and_retries_once(
    async_client, db_session, auth_headers, test_user, test_lesson_attempt
):
    test_lesson_attempt.score = 90
    test_lesson_attempt.xp_earned = 80
    await db_session.commit()
    # A warm progress cache must not conceal the committed completion.
    warm = await async_client.get('/api/v1/progress/me', headers=auth_headers)
    assert warm.status_code == 200
    url = f'/api/v1/learning/attempts/{test_lesson_attempt.id}/complete'

    first = await async_client.post(url, headers=auth_headers)
    assert first.status_code == 200, first.text
    second = await async_client.post(url, headers=auth_headers)
    assert second.status_code == 200, second.text
    assert second.json()['data']['total_xp_earned'] == 80
    await _assert_totals(db_session, test_user.id, 80)
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 1

    profile = await async_client.get('/api/v1/users/me/stats', headers=auth_headers)
    progress = await async_client.get('/api/v1/progress/me', headers=auth_headers)
    xp = await async_client.get('/api/v1/xp/profile', headers=auth_headers)
    activity = await async_client.get('/api/v1/users/me/weekly-activity', headers=auth_headers)
    assert profile.status_code == progress.status_code == xp.status_code == activity.status_code == 200
    assert profile.json()['data']['total_xp'] == progress.json()['data']['summary']['total_xp'] == 80
    assert xp.json()['total_xp'] == xp.json()['daily_xp_today'] == 80
    assert sum(day['xp'] for day in activity.json()['data']['week_data']) == 80


async def test_staged_reward_rolls_back_all_projections(db_session, test_user):
    from app.services.xp_service import record_xp_reward

    user_id = test_user.id
    await record_xp_reward(
        db=db_session, user=test_user, source='lesson', source_id='rollback-lesson', amount=70
    )
    await db_session.flush()
    await db_session.rollback()

    await _assert_totals(db_session, user_id, 0)


async def test_mixed_source_rewards_add_without_lost_updates(db_engine, db_session, test_user):
    from app.services.xp_service import record_xp_reward

    user_id = test_user.id
    await db_session.commit()
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)

    async def reward(source, amount):
        async with sessions() as session:
            # Load before acquiring the reward lock: deliberately exercise a
            # stale ORM identity when another transaction commits first.
            user = await session.get(User, user_id)
            await record_xp_reward(
                db=session, user=user, source=source, source_id=f'concurrent-{source}', amount=amount
            )
            await session.commit()

    await asyncio.gather(reward('lesson', 80), reward('daily_challenge', 25), reward('game', 15))
    await _assert_totals(db_session, user_id, 120)


async def test_same_reward_key_cannot_increment_again(db_session, test_user):
    from app.services.xp_service import record_xp_reward

    user_id = test_user.id
    await record_xp_reward(
        db=db_session, user=test_user, source='lesson', source_id='one-lesson', amount=80
    )
    await db_session.commit()
    with pytest.raises(HTTPException) as error:
        await record_xp_reward(
            db=db_session, user=test_user, source='lesson', source_id='one-lesson', amount=80
        )
    assert error.value.status_code == 409
    await db_session.rollback()
    await _assert_totals(db_session, user_id, 80)


async def test_two_reviews_of_one_word_are_distinct_but_retry_is_idempotent(
    async_client, db_session, auth_headers, test_user, test_vocabulary
):
    word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id)
    db_session.add(word)
    await db_session.commit()
    url = f'/api/v1/vocabulary/review/{word.id}'
    review_id = str(uuid.uuid4())
    payload = {'quality': 5, 'time_spent_ms': 60000, 'review_id': review_id}

    first = await async_client.post(url, headers=auth_headers, json=payload)
    assert first.status_code == 200, first.text
    replay = await async_client.post(url, headers=auth_headers, json=payload)
    assert replay.status_code == 200, replay.text
    assert replay.json()['xp_awarded'] == first.json()['xp_awarded']
    payload['review_id'] = str(uuid.uuid4())
    second = await async_client.post(url, headers=auth_headers, json=payload)
    assert second.status_code == 200, second.text

    await db_session.refresh(word)
    assert word.total_reviews == 2
    assert await db_session.scalar(select(func.count(VocabularyReview.id))) == 2
    transactions = (await db_session.execute(select(XPTransaction))).scalars().all()
    assert len(transactions) == 2
    assert len({tx.source_id for tx in transactions}) == 2
    await _assert_totals(db_session, test_user.id, first.json()['xp_awarded'] + second.json()['xp_awarded'])


async def test_profile_study_time_includes_non_lesson_activity(db_session, test_user):
    from app.services.user_stats_service import get_user_stats

    db_session.add(DailyActivity(
        user_id=test_user.id,
        activity_date=datetime.now(timezone.utc).date(),
        xp_earned=10,
        study_time_minutes=7,
    ))
    await db_session.commit()
    stats = await get_user_stats(db_session, test_user)
    assert stats.total_study_time == 7


async def test_lesson_failure_before_commit_does_not_leave_a_completed_attempt(
    async_client, db_session, auth_headers, test_user, test_lesson_attempt, monkeypatch
):
    from app.routes import learning

    original = learning.record_xp_reward
    user_id, attempt_id = test_user.id, test_lesson_attempt.id
    test_lesson_attempt.score = 90
    test_lesson_attempt.xp_earned = 80
    await db_session.commit()

    async def fail_after_reward(**kwargs):
        await original(**kwargs)
        await kwargs['db'].flush()
        raise RuntimeError('reward failpoint before commit')

    monkeypatch.setattr(learning, 'record_xp_reward', fail_after_reward)
    url = f'/api/v1/learning/attempts/{attempt_id}/complete'
    try:
        response = await async_client.post(url, headers=auth_headers)
        assert response.status_code == 500
    except RuntimeError as error:
        assert 'reward failpoint' in str(error)
    await db_session.rollback()

    attempt = await db_session.get(LessonAttempt, attempt_id)
    assert attempt.finished_at is None
    assert await db_session.scalar(select(func.count(LessonCompletion.id))) == 0
    await _assert_totals(db_session, user_id, 0)

    monkeypatch.setattr(learning, 'record_xp_reward', original)
    retry = await async_client.post(url, headers=auth_headers)
    assert retry.status_code == 200, retry.text
    await _assert_totals(db_session, user_id, 80)


async def test_reconciliation_dry_run_and_repeated_apply_do_not_reaward_xp(
    db_session, test_user, test_lesson_attempt
):
    from app.services.reward_reconciliation import reconcile_rewards

    test_user.total_xp = 80
    test_lesson_attempt.passed = True
    test_lesson_attempt.finished_at = datetime.now(timezone.utc)
    test_lesson_attempt.xp_earned = 80
    await db_session.commit()

    preview = await reconcile_rewards(db_session, test_user.id)
    assert preview['candidate_xp'] == 80
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 0
    assert await db_session.scalar(select(func.count(DailyActivity.id))) == 0

    applied = await reconcile_rewards(db_session, test_user.id, apply=True)
    await db_session.commit()
    assert applied['candidate_xp'] == 80
    await _assert_totals(db_session, test_user.id, 80)

    again = await reconcile_rewards(db_session, test_user.id, apply=True)
    await db_session.commit()
    assert again['ledger_backfills'] == []
    assert again['projection_repairs'] == []
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 1
    await _assert_totals(db_session, test_user.id, 80)


async def test_a_pruned_attempt_does_not_block_the_repair_of_a_recent_one(
    db_session, test_user, test_lesson_attempt
):
    from app.models.course import Lesson
    from app.services.reward_reconciliation import reconcile_rewards

    recent = await db_session.get(Lesson, test_lesson_attempt.lesson_id)
    old = Lesson(course_id=recent.course_id, unit_id=recent.unit_id, title='Old', order_index=99)
    db_session.add(old)
    await db_session.flush()
    # The old lesson was paid; only its completion is left once its attempt is pruned.
    db_session.add_all([
        LessonCompletion(user_id=test_user.id, lesson_id=old.id, is_passed=True, best_score=90),
        XPTransaction(user_id=test_user.id, source='lesson', source_id=str(old.id), amount=80, base_amount=80,
                      learner_day=datetime.now(timezone.utc).date()),
    ])
    test_user.total_xp = 160
    test_lesson_attempt.passed = True
    test_lesson_attempt.finished_at = datetime.now(timezone.utc)
    test_lesson_attempt.xp_earned = 80
    await db_session.commit()
    preview = await reconcile_rewards(db_session, test_user.id)
    assert preview['candidate_xp'] == 80, preview


async def test_reconciliation_preserves_unexplained_legacy_xp(db_session, test_user):
    from app.services.reward_reconciliation import reconcile_rewards

    test_user.total_xp = 900
    await db_session.commit()
    report = await reconcile_rewards(db_session, test_user.id, apply=True)
    await db_session.commit()

    assert report['residual_xp'] == 900
    assert report['ledger_backfills'] == report['projection_repairs'] == []
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 0
    await db_session.refresh(test_user)
    assert test_user.total_xp == 900


async def test_reconciliation_does_not_treat_an_unconfirmed_attempt_as_credited_xp(
    db_session, test_user, test_lesson_attempt
):
    from app.services.reward_reconciliation import reconcile_rewards

    test_user.total_xp = 500
    test_lesson_attempt.passed = True
    test_lesson_attempt.finished_at = datetime.now(timezone.utc)
    test_lesson_attempt.xp_earned = 80
    await db_session.commit()

    report = await reconcile_rewards(db_session, test_user.id, apply=True)
    await db_session.commit()

    assert report['ledger_backfills'] == []
    assert report['residual_xp'] == 500
    assert report['candidate_xp'] == 0
    unconfirmed = next(item for item in report['unresolved'] if item['reason'] == 'unconfirmed_lesson_credit')
    assert unconfirmed['amount'] == 80
    assert unconfirmed['source_id'] == str(test_lesson_attempt.lesson_id)
    assert unconfirmed['date'] == test_lesson_attempt.finished_at.date().isoformat()
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 0
    await db_session.refresh(test_user)
    assert test_user.total_xp == 500


async def test_client_source_detail_cannot_hide_xp_from_the_daily_total(
    async_client, db_session, auth_headers, test_user
):
    from app.services.xp_service import get_daily_xp

    test_user.total_xp = 490
    db_session.add(XPTransaction(
        user_id=test_user.id, source='lesson', source_id='prior-lesson',
        amount=490, base_amount=490, multiplier=1.0,
    ))
    db_session.add(DailyActivity(
        user_id=test_user.id, activity_date=datetime.now(timezone.utc).date(), xp_earned=490,
    ))
    await db_session.commit()
    response = await async_client.post('/api/v1/xp/award', headers=auth_headers, json={
        'source': 'news', 'source_id': 'read:forged:0', 'base_xp': 10,
        'source_detail': 'server_reward:any',
    })
    assert response.status_code == 200, response.text
    assert response.json()['xp_awarded'] == 5
    assert await get_daily_xp(test_user.id, db_session) == 495
    # The server names the detail; the client's label never reaches the ledger.
    details = (await db_session.execute(
        select(XPTransaction.source_detail).where(XPTransaction.source_id == 'read:forged:0')
    )).scalars().all()
    assert details == ['reading_time']

    more = await async_client.post('/api/v1/xp/award', headers=auth_headers, json={
        'source': 'news', 'source_id': 'read:forged:1', 'base_xp': 10,
        'source_detail': 'server_reward:any',
    })
    assert more.status_code == 200, more.text
    assert more.json()['xp_awarded'] == 5


@pytest.mark.parametrize('source', ['lesson', 'daily_challenge'])
async def test_client_cannot_mint_server_reward_sources(async_client, auth_headers, source):
    response = await async_client.post('/api/v1/xp/award', headers=auth_headers, json={
        'source': source, 'source_id': 'forged', 'base_xp': 100,
    })
    assert response.status_code == 400, response.text


async def test_review_key_does_not_authorize_another_users_word(
    async_client, db_session, auth_headers, admin_user, test_vocabulary
):
    word = UserVocabulary(user_id=admin_user.id, vocabulary_id=test_vocabulary.id)
    db_session.add(word)
    await db_session.commit()

    response = await async_client.post(
        f'/api/v1/vocabulary/review/{word.id}', headers=auth_headers,
        json={'quality': 5, 'review_id': str(uuid.uuid4())},
    )

    assert response.status_code == 403, response.text
    assert await db_session.scalar(select(func.count(VocabularyReview.id))) == 0
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 0


async def test_reconciliation_never_lowers_a_legacy_daily_projection(db_session, test_user):
    from app.services.reward_reconciliation import reconcile_rewards

    test_user.total_xp = 80
    db_session.add(XPTransaction(
        user_id=test_user.id, source='news', source_id='old-record', amount=80, base_amount=80,
    ))
    daily = DailyActivity(
        user_id=test_user.id, activity_date=datetime.now(timezone.utc).date(), xp_earned=104,
    )
    db_session.add(daily)
    await db_session.commit()

    report = await reconcile_rewards(db_session, test_user.id, apply=True)
    await db_session.commit()

    assert any(item['reason'] == 'daily_projection_exceeds_ledger' for item in report['unresolved'])
    await db_session.refresh(daily)
    assert daily.xp_earned == 104
    assert test_user.total_xp == 80


async def test_home_and_profile_agree_on_rolling_seven_days_not_lifetime(
    async_client, db_session, auth_headers, test_user
):
    today = datetime.now(timezone.utc).date()
    test_user.total_xp = 134
    for age, amount in [(0, 100), (6, 20), (7, 14)]:
        db_session.add(DailyActivity(
            user_id=test_user.id, activity_date=today - timedelta(days=age), xp_earned=amount,
        ))
    await db_session.commit()

    home = await async_client.get('/api/v1/progress/weekly', headers=auth_headers)
    profile = await async_client.get('/api/v1/users/me/weekly-activity', headers=auth_headers)
    assert home.status_code == profile.status_code == 200
    home_data, profile_data = home.json()['data'], profile.json()['data']
    assert home_data['total_xp'] == profile_data['total_xp'] == 120
    assert {day['date']: day['xp_earned'] for day in home_data['days']} == {
        day['date']: day['xp'] for day in profile_data['week_data']
    }
    assert test_user.total_xp == 134


async def test_reconciliation_undo_restores_only_its_changes(
    db_session, test_user, test_lesson_attempt
):
    from app.services.reward_reconciliation import reconcile_rewards, undo_reward_reconciliation

    test_user.total_xp = 80
    test_lesson_attempt.passed = True
    test_lesson_attempt.finished_at = datetime.now(timezone.utc)
    test_lesson_attempt.xp_earned = 80
    await db_session.commit()
    report = await reconcile_rewards(db_session, test_user.id, apply=True)
    await db_session.commit()
    daily = (await db_session.scalars(select(DailyActivity))).one()
    # Undo must preserve unrelated activity counters, even on a row it created.
    daily.vocabulary_reviewed = 2
    await db_session.commit()

    preview = await undo_reward_reconciliation(db_session, report)
    assert preview['ledger_rows'] == 1
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 1
    await undo_reward_reconciliation(db_session, report, apply=True)
    await db_session.commit()

    await db_session.refresh(daily)
    assert daily.xp_earned == 0
    assert daily.vocabulary_reviewed == 2
    assert await db_session.scalar(select(func.count(XPTransaction.id))) == 0
    await db_session.refresh(test_user)
    assert test_user.total_xp == 80


async def test_reconciliation_undo_refuses_after_live_reward(
    db_session, test_user, test_lesson_attempt
):
    from app.services.reward_reconciliation import reconcile_rewards, undo_reward_reconciliation
    from app.services.xp_service import record_xp_reward

    test_user.total_xp = 80
    test_lesson_attempt.passed = True
    test_lesson_attempt.finished_at = datetime.now(timezone.utc)
    test_lesson_attempt.xp_earned = 80
    await db_session.commit()
    report = await reconcile_rewards(db_session, test_user.id, apply=True)
    await db_session.commit()
    await record_xp_reward(db=db_session, user=test_user, source='news', source_id='after-repair', amount=10)
    await db_session.commit()

    with pytest.raises(ValueError, match='Account XP changed'):
        await undo_reward_reconciliation(db_session, report, apply=True)

    await _assert_totals(db_session, test_user.id, 90)
