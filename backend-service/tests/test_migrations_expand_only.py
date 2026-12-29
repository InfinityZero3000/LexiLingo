"""New migrations must keep the previous image working: a rollback runs old code on the new schema."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[1]
# Revisions up to here predate the rule and are already applied everywhere.
BASELINE = "admin_request_receipts"

_CONTRACTING_OPS = {"drop_column", "drop_table", "rename_table"}
_CONTRACTING_SQL = re.compile(r"\b(DROP\s+(COLUMN|TABLE)|RENAME\s+(COLUMN|TO)|SET\s+NOT\s+NULL)\b", re.IGNORECASE)


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_false(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def contracting_steps(source: str) -> list[str]:
    """What `upgrade()` does that code from the previous release would trip over."""
    tree = ast.parse(source)
    found: list[str] = []
    # Everything but downgrade(): upgrade() often calls module-level helpers and SQL constants.
    for top in tree.body:
        if isinstance(top, ast.FunctionDef) and top.name == "downgrade":
            continue
        for node in ast.walk(top):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if match := _CONTRACTING_SQL.search(node.value):
                    found.append(f"line {node.lineno}: SQL {match.group(0)}")
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            name = node.func.attr
            if name in _CONTRACTING_OPS:
                found.append(f"line {node.lineno}: {name}")
            elif name == "alter_column" and (
                _is_false(_keyword(node, "nullable")) or _keyword(node, "new_column_name") is not None
            ):
                found.append(f"line {node.lineno}: alter_column to NOT NULL or a new name")
            elif name == "add_column":
                for column in (n for n in ast.walk(node) if isinstance(n, ast.Call) and n is not node):
                    if _is_false(_keyword(column, "nullable")) and _keyword(column, "server_default") is None:
                        found.append(f"line {node.lineno}: add_column NOT NULL without server_default")
    return found


def _declares_contract(source: str) -> bool:
    for node in ast.parse(source).body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "CONTRACT_AFTER" for t in targets):
            return isinstance(node.value, ast.Constant) and bool(str(node.value.value or "").strip())
    return False


def test_new_migrations_are_expand_only() -> None:
    scripts = ScriptDirectory(str(ROOT / "alembic"))
    old = {r.revision for r in scripts.iterate_revisions(BASELINE, "base")}
    problems = []
    for revision in scripts.walk_revisions():
        source = Path(revision.path).read_text()
        if revision.revision in old or _declares_contract(source):
            continue
        problems += [f"{Path(revision.path).name} {step}" for step in contracting_steps(source)]
    assert not problems, (
        "These steps break the previous image, which a rollback puts back. Expand first; contract in a later "
        "release and set CONTRACT_AFTER = '<version or PR that stopped using it>' in the migration:\n"
        + "\n".join(problems)
    )


@pytest.mark.parametrize(
    "step",
    [
        "op.drop_column('users', 'x')",
        "op.drop_table('users')",
        "op.execute('ALTER TABLE users DROP COLUMN x')",
        "op.alter_column('users', 'x', nullable=False)",
        "op.alter_column('users', 'x', new_column_name='y')",
        "op.add_column('users', sa.Column('x', sa.Integer(), nullable=False))",
    ],
)
def test_contracting_steps_are_found(step: str) -> None:
    assert contracting_steps(f"def upgrade():\n    {step}\n")


@pytest.mark.parametrize(
    "source",
    [
        "def upgrade():\n    op.add_column('users', sa.Column('x', sa.Integer(), nullable=True))\n",
        "def upgrade():\n    op.add_column('users', sa.Column('x', sa.Integer(), nullable=False, server_default='0'))\n",
        "def upgrade():\n    op.create_index('ix', 'users', ['x'])\ndef downgrade():\n    op.drop_column('users', 'x')\n",
    ],
)
def test_expanding_steps_pass(source: str) -> None:
    assert contracting_steps(source) == []


# Built before the rule, already applied everywhere.
_MIXED_INDEX_BASELINE = "c4e8a1b3d5f7"
_INDEX_HELPERS = {"create_index_concurrently", "drop_index_concurrently"}


def schema_steps_beside_a_concurrent_index(source: str) -> list[str]:
    """`op.` calls in an upgrade() that also builds an index concurrently."""
    upgrade = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "upgrade")
    calls = [n.func for n in ast.walk(upgrade) if isinstance(n, ast.Call)]
    if not any(isinstance(f, ast.Name) and f.id in _INDEX_HELPERS for f in calls):
        return []
    return [
        f"line {f.lineno}: op.{f.attr}"
        for f in calls
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "op"
    ]


def test_a_concurrent_index_has_a_revision_of_its_own() -> None:
    """The build commits the steps before it while the revision is not stamped, so a second run fails on them."""
    scripts = ScriptDirectory(str(ROOT / "alembic"))
    old = {r.revision for r in scripts.iterate_revisions(_MIXED_INDEX_BASELINE, "base")}
    problems = [
        f"{Path(r.path).name} {step}"
        for r in scripts.walk_revisions()
        if r.revision not in old
        for step in schema_steps_beside_a_concurrent_index(Path(r.path).read_text())
    ]
    assert not problems, problems
    mixed = "def upgrade():\n    op.add_column('a', 'b')\n    create_index_concurrently('i', 'a', ['b'])\n"
    assert schema_steps_beside_a_concurrent_index(mixed) == ["line 2: op.add_column"]
    assert "transaction_per_migration=True" in (ROOT / "alembic" / "env.py").read_text()
