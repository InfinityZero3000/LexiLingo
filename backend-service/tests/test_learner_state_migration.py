"""Schema contract tests for scalable learner state persistence."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from sqlalchemy import CheckConstraint, UniqueConstraint

from app.core.database import Base
from app.models import (  # noqa: F401 - imports register tables in metadata
    LearnerConceptState,
    LearnerObservationEvent,
    LearnerStateProfile,
)


def _unique_column_sets(table) -> set[frozenset[str]]:
    return {
        frozenset(constraint.columns.keys())
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }


def _check_names(table) -> set[str]:
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint) and constraint.name
    }


def test_learner_state_schema_is_sparse_versioned_and_idempotent() -> None:
    state = Base.metadata.tables["learner_concept_states"]
    profile = Base.metadata.tables["learner_state_profiles"]
    events = Base.metadata.tables["learner_observation_events"]

    assert {
        "user_id",
        "concept_id",
        "mastery_probability",
        "stability_days",
        "difficulty",
        "state_version",
    } <= set(state.c.keys())
    assert frozenset({"user_id", "concept_id"}) in _unique_column_sets(state)
    assert profile.c.user_id.primary_key is True
    assert profile.c.state_epoch.nullable is False
    assert events.c.event_id.unique is True
    assert {"status", "available_at", "claimed_at", "applied_at"} <= set(events.c.keys())
    assert {
        "ck_learner_state_mastery_probability",
        "ck_learner_state_difficulty",
        "ck_learner_state_stability",
        "ck_learner_state_counters_nonnegative",
        "ck_learner_state_counter_consistency",
        "ck_learner_state_version",
    } <= _check_names(state)
    assert "ck_learner_state_profile_epoch" in _check_names(profile)
    assert {
        "ck_learner_observation_confidence",
        "ck_learner_observation_outcome",
        "ck_learner_observation_status",
        "ck_learner_observation_attempt_count",
    } <= _check_names(events)


def test_learner_state_schema_has_bounded_query_and_outbox_indexes() -> None:
    state = Base.metadata.tables["learner_concept_states"]
    events = Base.metadata.tables["learner_observation_events"]

    state_indexes = {index.name: tuple(index.columns.keys()) for index in state.indexes}
    event_indexes = {index.name: tuple(index.columns.keys()) for index in events.indexes}

    assert state_indexes["ix_learner_state_user_due"] == ("user_id", "next_review_at")
    assert state_indexes["ix_learner_state_user_mastery"] == (
        "user_id",
        "mastery_probability",
    )
    assert state_indexes["ix_learner_state_user_updated"] == ("user_id", "updated_at")
    assert event_indexes["ix_learner_observation_claim"] == (
        "status",
        "available_at",
        "created_at",
    )
    assert event_indexes["ix_learner_observation_cleanup"] == ("status", "applied_at")
    assert event_indexes["ix_learner_observation_user_created"] == (
        "user_id",
        "created_at",
    )


def test_learner_state_foreign_keys_cascade_with_the_user() -> None:
    """Per-user overlays and pending events must not survive user deletion."""
    for table_name in (
        "learner_concept_states",
        "learner_state_profiles",
        "learner_observation_events",
    ):
        table = Base.metadata.tables[table_name]
        user_fk = next(iter(table.c.user_id.foreign_keys))

        assert user_fk.target_fullname == "users.id"
        assert user_fk.ondelete == "CASCADE"

# Columns added by later migrations (see d1e2f3a4b5c6), absent from the creating one.
LATER_COLUMNS = {"learner_observation_events": {"question_format", "source"}}


def test_migration_creates_the_same_tables_and_indexes_as_the_models(monkeypatch) -> None:
    """Catch drift where ORM tests pass but the deployed Alembic schema differs."""
    migration_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "add_learner_concept_state.py"
    )
    spec = spec_from_file_location("learner_state_migration_under_test", migration_path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    created_tables: dict[str, tuple[object, ...]] = {}
    created_indexes: dict[str, tuple[str, tuple[str, ...]]] = {}

    monkeypatch.setattr(
        migration.op,
        "create_table",
        lambda name, *items, **_kwargs: created_tables.setdefault(name, items),
    )
    monkeypatch.setattr(
        migration.op,
        "create_index",
        lambda name, table, columns, **_kwargs: created_indexes.setdefault(
            name, (table, tuple(columns))
        ),
    )

    migration.upgrade()

    for table_name in (
        "learner_concept_states",
        "learner_state_profiles",
        "learner_observation_events",
    ):
        assert table_name in created_tables
        migration_columns = {
            item.name for item in created_tables[table_name] if hasattr(item, "type")
        }
        assert migration_columns | LATER_COLUMNS.get(table_name, set()) == set(
            Base.metadata.tables[table_name].c.keys()
        )

    expected_indexes = {
        index.name: (table.name, tuple(index.columns.keys()))
        for table_name in created_tables
        for table in (Base.metadata.tables[table_name],)
        for index in table.indexes
    }
    assert created_indexes == expected_indexes


async def test_backfill_classifies_legacy_rows_from_what_the_payload_still_says(db_session, test_user) -> None:
    from datetime import UTC, datetime

    from sqlalchemy import select, text

    path = Path(__file__).parents[1] / "alembic" / "versions" / "d1e2f3a4b5c6_observation_source_format.py"
    spec = spec_from_file_location("observation_source_backfill_under_test", path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)

    legacy = {
        "a": {"source": "Lesson_Answer"},
        "b": {"error_count": 1},
        "c": {"skill": "speaking", "score": 80},
        "d": {"source": "vocab_review"},
        "e": {"algorithm_version": "v3"},
        "f": None,
    }
    for key, payload in legacy.items():
        db_session.add(LearnerObservationEvent(
            event_id=key * 64, user_id=test_user.id, concept_id=f"c:{key}", outcome="correct",
            confidence=1.0, observed_at=datetime.now(UTC), payload=payload, status="applied",
        ))
    await db_session.flush()
    for statement in migration.BACKFILL:
        await db_session.execute(text(statement))

    rows = {
        e.event_id[0]: (e.source, e.question_format)
        for e in (await db_session.scalars(select(LearnerObservationEvent))).all()
    }
    assert rows == {
        "a": ("lesson_answer", None),
        "b": ("chat", None),
        "c": ("chat", None),
        "d": ("vocab_review", "self_grade"),
        "e": (None, None),
        "f": (None, None),
    }


async def test_purge_drops_unverified_speaking_writing_scores_and_keeps_the_rest(db_session, test_user) -> None:
    from datetime import date

    from sqlalchemy import select, text

    from app.models.proficiency import SkillDailyStat, UserProficiencyProfile, UserSkillScore
    from app.models.proficiency import SkillType

    path = Path(__file__).parents[1] / "alembic" / "versions" / "f7a8b9c0d1e2_purge_unmeasured_skill_scores.py"
    spec = spec_from_file_location("purge_unmeasured_under_test", path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)

    profile = UserProficiencyProfile(user_id=test_user.id)
    db_session.add(profile)
    await db_session.flush()
    for skill in (SkillType.SPEAKING, SkillType.WRITING, SkillType.GRAMMAR):
        db_session.add(UserSkillScore(profile_id=profile.id, skill=skill, score=88.0, exercises_completed=9))
        db_session.add(SkillDailyStat(
            user_id=test_user.id, day=date(2026, 12, 1), skill=skill,
            attempts=4, correct=3, score_sum=300.0, difficulty_sum=8.0,
        ))
    await db_session.flush()

    for statement in migration.PURGE:
        await db_session.execute(text(statement))
    db_session.expire_all()

    scores = (await db_session.scalars(select(UserSkillScore.skill))).all()
    assert scores == [SkillType.GRAMMAR]
    stats = {s.skill: s for s in (await db_session.scalars(select(SkillDailyStat))).all()}
    for skill in (SkillType.SPEAKING, SkillType.WRITING):
        assert (stats[skill].attempts, stats[skill].correct, stats[skill].score_sum, stats[skill].difficulty_sum) == (4, 0, 0, 0)
    assert (stats[SkillType.GRAMMAR].correct, stats[SkillType.GRAMMAR].score_sum) == (3, 300.0)
