"""Source guards for rules that were each broken once by a second writer or a layer leak.

CLAUDE.md names one writer for XP, the weekly board, skill scores, concept state
and the learner's levels and rank. These tests fail when a new file starts
writing one of them, and when an allowlisted write disappears (remove the entry).
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

GUARDED_MODELS = frozenset({
    "XPTransaction",
    "LeaderboardEntry",
    "DailyActivity",
    "UserSkillScore",
    "LearnerConceptState",
    "UserLevelHistory",
})
GUARDED_ATTRIBUTES = frozenset({"total_xp", "level", "certified_level", "rank", "assessed_level"})
LEARNER_NAMES = frozenset({"user", "current_user", "target_user", "profile", "learner", "db_user"})
INSERT_CALLS = frozenset({"insert", "pg_insert", "sqlite_insert"})
LEARNER_TABLES = frozenset({"User", "UserProficiencyProfile"})

# file -> {write: reason}. A write is "new <Model>", "insert <Model>", "update <Model>"
# or "<name>.<attribute>".
ALLOWED_WRITES: dict[str, dict[str, str]] = {
    "services/xp_service.py": {
        "new XPTransaction": "award_xp_transaction / record_xp_reward: the XP ledger",
        "user.total_xp": "the lifetime total moves with the ledger row",
    },
    "services/streak_service.py": {
        "new DailyActivity": "record_daily_activity: the one accounting point for XP",
        "new LeaderboardEntry": "record_daily_activity writes the week's board row",
    },
    "services/ranking_agent/apply.py": {
        "insert DailyActivity": "batch UPSERT of the weekly settlement (CLAUDE.md exception)",
        "insert XPTransaction": "batch UPSERT of the weekly settlement (CLAUDE.md exception)",
        "user.total_xp": "the settlement credits the lifetime total with its ledger rows",
    },
    "services/reward_reconciliation.py": {
        "new DailyActivity": "admin repair rebuilds missing projection rows",
        "new LeaderboardEntry": "admin repair rebuilds missing projection rows",
        "new XPTransaction": "admin repair restores missing ledger rows",
        "user.rank": "undo keeps the current tier; the rank never goes down",
    },
    "services/exercise_evidence.py": {
        "new UserSkillScore": "record_exercise_results_for_user: the one skill-score writer",
    },
    "services/skill_history_service.py": {
        "update UserSkillScore": "weekly snapshot of score_7d_ago / score_30d_ago",
    },
    "services/learner_state.py": {
        "insert LearnerConceptState": "record_concept_observation: the one concept-state writer",
    },
    "services/cefr_level_service.py": {
        "new UserLevelHistory": "apply_level_change: every level change leaves a history row",
        "profile.assessed_level": "apply_level_change: the working level",
        "user.level": "apply_level_change: the working level",
        "user.certified_level": "apply_level_change: only the level exam moves it, only upward",
    },
    "services/rank_service.py": {
        "user.rank": "apply_rank_info_to_user: rank reads the certified level",
    },
}


def _root_name(node: ast.AST) -> str | None:
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _updated_table(node: ast.AST) -> str | None:
    """The model of an `update(Model)....` chain, if the chain starts with one."""
    while isinstance(node, (ast.Call, ast.Attribute)):
        if isinstance(node, ast.Call):
            func = node.func
            if getattr(func, "id", getattr(func, "attr", None)) == "update" and node.args:
                return _root_name(node.args[0])
            node = func
        else:
            node = node.value
    return None


def guarded_writes(source: str) -> set[str]:
    writes: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            first = _root_name(node.args[0]) if node.args else None
            if isinstance(func, ast.Name) and func.id in GUARDED_MODELS:
                writes.add(f"new {func.id}")
            elif name in INSERT_CALLS and first in GUARDED_MODELS:
                writes.add(f"insert {first}")
            elif name == "update" and first in GUARDED_MODELS:
                writes.add(f"update {first}")
            elif name == "insert" and isinstance(func, ast.Attribute) and _root_name(func.value) in GUARDED_MODELS:
                writes.add(f"insert {_root_name(func.value)}")
            elif name == "values" and _updated_table(func) in LEARNER_TABLES:
                writes |= {
                    f"update {_updated_table(func)}.{kw.arg}"
                    for kw in node.keywords
                    if kw.arg in GUARDED_ATTRIBUTES
                }
            continue
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if (
                isinstance(target, ast.Attribute)
                and target.attr in GUARDED_ATTRIBUTES
                and isinstance(target.value, ast.Name)
                and target.value.id in LEARNER_NAMES
            ):
                writes.add(f"{target.value.id}.{target.attr}")
    return writes


def _app_sources() -> dict[str, str]:
    return {
        path.relative_to(APP).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(APP.rglob("*.py"))
        if not path.relative_to(APP).as_posix().startswith("models/")
    }


def test_learner_totals_have_one_writer_each() -> None:
    sources = _app_sources()
    assert len(sources) > 200
    found: dict[str, set[str]] = defaultdict(set)
    for path, source in sources.items():
        found[path] |= guarded_writes(source)

    unexpected = sorted(
        f"{path}: {write}"
        for path, writes in found.items()
        for write in writes
        if write not in ALLOWED_WRITES.get(path, {})
    )
    stale = sorted(
        f"{path}: {write}"
        for path, allowed in ALLOWED_WRITES.items()
        for write in allowed
        if write not in found.get(path, set())
    )
    assert not unexpected, (
        "A second writer of learner totals. Go through the owning service "
        "(see ALLOWED_WRITES and CLAUDE.md) instead of writing here:\n" + "\n".join(unexpected)
    )
    assert not stale, "These allowed writes are gone; remove them from ALLOWED_WRITES:\n" + "\n".join(stale)


LOWER_LAYERS = ("services", "crud", "models", "core", "schemas")


def _imports_a_route(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
            if node.module == "app":
                names += [f"app.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        if any(name == "app.routes" or name.startswith("app.routes.") for name in names):
            return True
    return False


def test_lower_layers_never_import_routes() -> None:
    offenders = sorted(
        path.relative_to(APP).as_posix()
        for layer in LOWER_LAYERS
        for path in (APP / layer).rglob("*.py")
        if _imports_a_route(path.read_text(encoding="utf-8"))
    )
    assert not offenders, (
        "Services, crud, models, core and schemas may not import a route module; "
        "move the shared code to app/core or a service:\n" + "\n".join(offenders)
    )


def test_the_write_detector_sees_each_form() -> None:
    assert guarded_writes("user.total_xp += 5") == {"user.total_xp"}
    assert guarded_writes("current_user.level = 'B1'") == {"current_user.level"}
    assert guarded_writes("lesson.level = 'B1'") == set()
    assert guarded_writes("db.add(XPTransaction(user_id=u))") == {"new XPTransaction"}
    assert guarded_writes("pg_insert(LeaderboardEntry.__table__).values()") == {"insert LeaderboardEntry"}
    assert guarded_writes("update(UserSkillScore).values(score=1)") == {"update UserSkillScore"}
    assert guarded_writes("select(XPTransaction)") == set()
    assert _imports_a_route("from app.routes.youtube import X")
    assert _imports_a_route("def f():\n    import app.routes.games\n")
    assert not _imports_a_route("# Bumped by app.routes.product_events")
    assert _imports_a_route("from app import routes")
    assert not _imports_a_route("from app import services")
    assert guarded_writes("update(User).where(x).values(total_xp=1)") == {"update User.total_xp"}
    assert guarded_writes("update(Course).values(level='A1')") == set()


TEST_ROLE_FILTER = re.compile(r"""slug\s*(?:==|!=)\s*(?:["']test["']|TEST_ROLE_SLUG)|is_distinct_from\(\s*["']test["']""")
TEST_ROLE_ALLOWED = {
    "core/real_users.py": "the one definition: role_test_account_ids / analytics_user_clause",
    "services/league_settlement.py": "tests the role slug of a row it already loaded, in Python",
}


def test_test_accounts_are_filtered_in_one_place() -> None:
    """Four hand-rolled copies once drifted apart; a funnel counted test accounts as signups."""
    offenders = sorted(
        path
        for path, source in _app_sources().items()
        if TEST_ROLE_FILTER.search(source) and path not in TEST_ROLE_ALLOWED
    )
    assert not offenders, f"use analytics_user_clause()/role_test_account_ids() from app.core.real_users: {offenders}"
    for path in TEST_ROLE_ALLOWED:
        assert TEST_ROLE_FILTER.search(_app_sources()[path]), f"{path} no longer filters: drop it from the allowlist"
