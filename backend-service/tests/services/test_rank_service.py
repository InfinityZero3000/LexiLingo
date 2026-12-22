from types import SimpleNamespace

import pytest

from app.services.level_service import total_xp_for_level
from app.services.rank_service import (
    LEVEL_FLOORS,
    RankTier,
    apply_rank_info_to_user,
    calculate_rank,
    heal_stored_rank,
    rank_for_user,
)


@pytest.mark.parametrize(
    ("numeric_level", "cefr", "expected"),
    [
        (1, "C2", RankTier.BRONZE),     # a certificate alone buys nothing
        (4, "A1", RankTier.SILVER),
        (99, "A1", RankTier.SILVER),    # grinding stops at what A1 allows
        (6, "A2", RankTier.GOLD),
        (8, "B1", RankTier.PLATINUM),
        (10, "B2", RankTier.SAPPHIRE),
        (14, "B2", RankTier.RUBY),
        (30, "B2", RankTier.RUBY),
        (18, "C1", RankTier.AMETHYST),
        (23, "C2", RankTier.AMETHYST),
        (24, "C2", RankTier.MASTER),
    ],
)
def test_tier_is_the_lower_of_level_and_certificate(numeric_level, cefr, expected):
    assert calculate_rank(numeric_level, cefr).rank is expected


def test_floors_rise_with_every_tier():
    floors = [LEVEL_FLOORS[tier] for tier in RankTier]
    assert floors == sorted(floors) and len(set(floors)) == len(floors)


def test_missing_or_invalid_cefr_counts_as_a1():
    assert calculate_rank(40, "invalid").rank is calculate_rank(40, None).rank is RankTier.SILVER


def test_next_tier_names_the_xp_still_needed():
    info = calculate_rank(5, "A2")
    assert (info.rank, info.next_rank) == (RankTier.SILVER, "gold")
    assert info.next_rank_xp == total_xp_for_level(LEVEL_FLOORS[RankTier.GOLD])
    assert info.cefr_required is None and info.blocked_by_cefr is False


def test_a_learner_with_the_xp_but_not_the_certificate_is_told_so():
    info = calculate_rank(12, "A1")
    assert (info.rank, info.next_rank, info.cefr_required) == (RankTier.SILVER, "gold", "A2")
    assert info.blocked_by_cefr is True


def test_master_is_the_top():
    info = calculate_rank(50, "C2")
    assert (info.next_rank, info.next_rank_xp, info.score) == (None, None, 100.0)


def test_score_climbs_the_ladder_without_jumps():
    scores = [calculate_rank(level, "C2").score for level in range(1, 26)]
    assert scores == sorted(scores) and scores[0] == 0.0 and scores[-1] == 100.0


def test_a_stored_rank_is_never_lowered():
    # Earned under the old additive formula (C1 at level 4 was Gold).
    user = SimpleNamespace(rank="gold", total_xp=total_xp_for_level(4), certified_level="C1")
    assert calculate_rank(4, "C1").rank is RankTier.SILVER
    assert rank_for_user(user).rank is RankTier.GOLD


def test_rank_for_user_rises_past_the_stored_rank():
    user = SimpleNamespace(rank="silver", total_xp=total_xp_for_level(8), certified_level="B1")
    assert rank_for_user(user).rank is RankTier.PLATINUM


def test_the_level_comes_from_xp_not_a_stale_column():
    # A cached numeric_level ahead of the XP must not promote, nor say "XP done".
    user = SimpleNamespace(rank="bronze", numeric_level=6, total_xp=1600, certified_level="A1")
    info = rank_for_user(user)
    assert info.rank is RankTier.SILVER and info.blocked_by_cefr is False


@pytest.mark.asyncio
async def test_a_read_locks_and_writes_nothing_when_the_stored_rank_is_current():
    user = SimpleNamespace(total_xp=0, certified_level="A1", rank="bronze")
    apply_rank_info_to_user(user, rank_for_user(user))

    class NoTouch:
        def __getattr__(self, name):
            raise AssertionError(f"db.{name} used on a read with nothing to heal")

    assert await heal_stored_rank(NoTouch(), user, rank_for_user(user)) is user
