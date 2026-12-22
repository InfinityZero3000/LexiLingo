"""
Rank Service

A rank tier (Bronze .. Master) is how far a learner has come: XP earns the
level, and the certified CEFR level caps the tier that level can reach, so
grinding alone never buys a high rank and a certificate alone never does
either. Neither input ever goes down, and the stored rank never drops (owner
decision 2026-12-22): ranks earned under the old additive formula are kept.

Rank = min(tier the numeric level reaches, highest tier the certified CEFR allows)
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from app.services.level_service import calculate_numeric_level, total_xp_for_level


class RankTier(str, Enum):
    BRONZE = "bronze"
    SILVER = "silver"
    GOLD = "gold"
    PLATINUM = "platinum"
    SAPPHIRE = "sapphire"
    RUBY = "ruby"
    AMETHYST = "amethyst"
    MASTER = "master"


TIERS = list(RankTier)
CEFR_ORDER = ("A1", "A2", "B1", "B2", "C1", "C2")

# Calibrated on prod 2026-12-22: the most active learner earns ~1,000 XP a week,
# the median ~170. At the top pace Silver takes a week, Sapphire ~3 months and
# Master ~2 years (107k XP).
LEVEL_FLOORS: dict[RankTier, int] = {
    RankTier.BRONZE: 1,
    RankTier.SILVER: 4,
    RankTier.GOLD: 6,
    RankTier.PLATINUM: 8,
    RankTier.SAPPHIRE: 10,
    RankTier.RUBY: 14,
    RankTier.AMETHYST: 18,
    RankTier.MASTER: 24,
}
# The highest tier each certified level allows; no certificate counts as A1.
CEFR_CAPS: dict[str, RankTier] = {
    "A1": RankTier.SILVER,
    "A2": RankTier.GOLD,
    "B1": RankTier.PLATINUM,
    "B2": RankTier.RUBY,
    "C1": RankTier.AMETHYST,
    "C2": RankTier.MASTER,
}

_CDN = "https://cdn.jsdelivr.net/gh/InfinityZero3000/LexiLingo@main/flutter-app/assets/ranking"
_DISPLAY: dict[RankTier, tuple[str, str, str, str]] = {
    RankTier.BRONZE: ("Bronze", "#CD7F32", "🥉", f"{_CDN}/1-bronze.png"),
    RankTier.SILVER: ("Silver", "#C0C0C0", "🥈", f"{_CDN}/2-silver.png"),
    RankTier.GOLD: ("Gold", "#FFD700", "🥇", f"{_CDN}/3-gold.png"),
    RankTier.PLATINUM: ("Platinum", "#E5E4E2", "💎", f"{_CDN}/4-platinum.png"),
    RankTier.SAPPHIRE: ("Sapphire", "#4783EB", "🔹", f"{_CDN}/5-sapphire.png"),
    RankTier.RUBY: ("Ruby", "#E14242", "🔻", f"{_CDN}/6-ruby.png"),
    RankTier.AMETHYST: ("Amethyst", "#9652E3", "🔮", f"{_CDN}/7-amethyst.png"),
    RankTier.MASTER: ("Master", "#9966CC", "👑", f"{_CDN}/8-master.png"),
}


@dataclass
class RankInfo:
    rank: RankTier
    name: str
    # 0-100 along the whole ladder: tier index plus progress to the next tier.
    score: float
    # Where the level alone and the certificate alone would put the learner, 0-100.
    level_score: float
    proficiency_score: float
    color: str
    icon: str
    icon_url: str
    next_rank: Optional[str] = None
    # Total XP at which the level reaches the next tier.
    next_rank_xp: Optional[int] = None
    # The certified level the next tier needs, when the learner lacks it.
    cefr_required: Optional[str] = None
    # Enough XP for the next tier; only the certificate is missing.
    blocked_by_cefr: bool = False


def _cefr(proficiency_level: str | None) -> str:
    level = str(proficiency_level or "").strip().upper()
    return level if level in CEFR_ORDER else "A1"


def _tier_by_level(numeric_level: int) -> RankTier:
    return max(
        (tier for tier in TIERS if numeric_level >= LEVEL_FLOORS[tier]),
        key=TIERS.index,
        default=RankTier.BRONZE,
    )


def _min_cefr_for(tier: RankTier) -> str:
    return next(c for c in CEFR_ORDER if TIERS.index(CEFR_CAPS[c]) >= TIERS.index(tier))


def _ladder_score(index: int) -> float:
    return round(index / (len(TIERS) - 1) * 100, 2)


def _rank_info(tier: RankTier, numeric_level: int, cefr: str) -> RankInfo:
    by_level, cap = _tier_by_level(numeric_level), CEFR_CAPS[cefr]
    index = TIERS.index(tier)
    name, color, icon, icon_url = _DISPLAY[tier]
    info = RankInfo(
        rank=tier, name=name, score=100.0,
        level_score=_ladder_score(TIERS.index(by_level)),
        proficiency_score=_ladder_score(TIERS.index(cap)),
        color=color, icon=icon, icon_url=icon_url,
    )
    if tier is RankTier.MASTER:
        return info
    following = TIERS[index + 1]
    floor, next_floor = LEVEL_FLOORS[tier], LEVEL_FLOORS[following]
    progress = min(max((numeric_level - floor) / (next_floor - floor), 0.0), 0.99)
    needs = _min_cefr_for(following)
    info.score = round((index + progress) / (len(TIERS) - 1) * 100, 2)
    info.next_rank = following.value
    info.next_rank_xp = total_xp_for_level(next_floor)
    info.cefr_required = needs if CEFR_ORDER.index(cefr) < CEFR_ORDER.index(needs) else None
    info.blocked_by_cefr = info.cefr_required is not None and numeric_level >= next_floor
    return info


def calculate_rank(numeric_level: int, proficiency_level: str) -> RankInfo:
    """The tier this level and certified CEFR level reach, with what the next one needs."""
    cefr = _cefr(proficiency_level)
    level = max(int(numeric_level or 1), 1)
    tier = min(_tier_by_level(level), CEFR_CAPS[cefr], key=TIERS.index)
    return _rank_info(tier, level, cefr)


def rank_for_user(user, numeric_level: int | None = None) -> RankInfo:
    """The learner's rank: computed, but never below the rank already stored.

    The level is derived from total XP, not read from the cached column, so the
    tier, `blocked_by_cefr` and the XP still needed always agree. A caller that
    writes the result should hold the user lock (`lock_reward_user`), or a stale
    row could overwrite a promotion another request just committed.
    """
    level = max(int(numeric_level or calculate_numeric_level(getattr(user, "total_xp", 0) or 0)), 1)
    cefr = rank_proficiency_level(user)
    computed = calculate_rank(level, cefr)
    try:
        stored = RankTier(str(getattr(user, "rank", None) or "bronze").lower())
    except ValueError:
        stored = RankTier.BRONZE
    if TIERS.index(stored) <= TIERS.index(computed.rank):
        return computed
    return _rank_info(stored, level, cefr)


def apply_rank_info_to_user(user, rank_info: RankInfo) -> None:
    """Persist the user's single rank tier and cached rank score components."""
    user.rank = rank_info.rank.value
    user.rank_score = rank_info.score
    user.rank_level_score = rank_info.level_score
    user.rank_proficiency_score = rank_info.proficiency_score


async def heal_stored_rank(db, user, rank_info: RankInfo):
    """Leaderboards filter on the stored rank, so a read repairs it, but only when it
    drifted (constants changed). In the steady state nothing is locked or written.
    Returns the user row to read from (the locked, refreshed one after a repair)."""
    if (
        user.rank == rank_info.rank.value
        and float(user.rank_score or 0) == float(rank_info.score)
        and float(user.rank_level_score or 0) == float(rank_info.level_score)
        and float(user.rank_proficiency_score or 0) == float(rank_info.proficiency_score)
    ):
        return user
    from app.services.xp_service import lock_reward_user

    # Refreshed under the lock: a promotion committed since this row was read wins.
    locked = await lock_reward_user(db, user)
    apply_rank_info_to_user(locked, rank_for_user(locked))
    await db.commit()
    return locked


def rank_proficiency_level(user) -> str:
    """The CEFR level rank is computed from: the certified one.

    `user.level` is the working level a learner may pick themselves; ranking on
    it would let anyone climb by editing their profile.
    """
    return _cefr(getattr(user, "certified_level", None))
