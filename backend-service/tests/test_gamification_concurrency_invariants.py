"""Static guards for race-safety invariants in gamification writes."""

import ast
from pathlib import Path


ROOT = Path(__file__).parents[1]


def _function_calls(path: str, function_name: str, class_name: str | None = None) -> set[str]:
    tree = ast.parse((ROOT / path).read_text())
    scope = tree.body
    if class_name:
        scope = next(
            node.body
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == class_name
        )
    function = next(
        node for node in scope
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == function_name
    )
    names = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                names.add(node.func.attr)
            elif isinstance(node.func, ast.Name):
                names.add(node.func.id)
    return names


def test_gamification_updates_lock_rows_and_claim_is_idempotent() -> None:
    assert "with_for_update" in _function_calls(
        "app/crud/gamification.py", "add_gems", "WalletCRUD"
    )
    assert "with_for_update" in _function_calls(
        "app/services/streak_service.py", "record_weekly_leaderboard_activity"
    )
    # Seats are counted under a per-(week, tier) advisory lock.
    assert "execute" in _function_calls("app/services/streak_service.py", "_open_cohort")
    assert "pg_advisory_xact_lock" in (ROOT / "app/services/streak_service.py").read_text()
    claim_calls = _function_calls(
        "app/routes/challenges.py", "claim_challenge_reward"
    )
    # The user lock moved into lock_reward_user, which every reward writer shares.
    assert {"begin_nested", "flush", "lock_reward_user"} <= claim_calls
    bonus_calls = _function_calls(
        "app/routes/challenges.py", "claim_daily_bonus"
    )
    assert {"begin_nested", "flush", "lock_reward_user"} <= bonus_calls
    migration = (ROOT / "alembic/versions/add_challenge_reward_claim_unique.py").read_text()
    assert "create_unique_constraint" in migration
    assert '["user_id", "challenge_id", "claim_date"]' in migration
