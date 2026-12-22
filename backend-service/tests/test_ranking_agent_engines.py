"""Tests for the ranking-agent job configs."""


import pytest

from app.schemas.ranking_agent import (
    AchievementBatchConfig,
    RankingAgentJobCreate,
    XPEventConfig,
)


# ---------------------------------------------------------------------------
# Schema validation tests
# ---------------------------------------------------------------------------

def test_xp_event_config_all_target():
    cfg = XPEventConfig(name="Weekend Boost", multiplier=2.0, duration_hours=48, target="all")
    assert cfg.target == "all"


def test_xp_event_config_league_target():
    cfg = XPEventConfig(name="Gold Boost", multiplier=1.5, duration_hours=24, target="league:gold")
    assert cfg.target == "league:gold"


def test_xp_event_config_invalid_league():
    with pytest.raises(Exception, match="Unknown league"):
        XPEventConfig(name="x", multiplier=2.0, duration_hours=24, target="league:diamond")


def test_xp_event_config_invalid_cefr():
    with pytest.raises(Exception, match="Unknown CEFR level"):
        XPEventConfig(name="x", multiplier=2.0, duration_hours=24, target="cefr:Z1")


def test_achievement_batch_requires_slugs():
    with pytest.raises(Exception):
        AchievementBatchConfig(achievement_slugs=[])


def test_ranking_agent_job_create_invalid_type():
    with pytest.raises(Exception, match="Unknown job_type"):
        RankingAgentJobCreate(job_type="invalid_type", config={})


def test_ranking_agent_job_create_refuses_league_reset():
    # Weeks settle by themselves now (league_settlement); there is nothing to reset.
    with pytest.raises(Exception, match="Unknown job_type"):
        RankingAgentJobCreate(job_type="league_reset", config={})


def test_ranking_agent_job_create_achievement_batch():
    payload = RankingAgentJobCreate(
        job_type="achievement_batch",
        config={"achievement_slugs": ["streak_30"]},
    )
    assert payload.job_type == "achievement_batch"
