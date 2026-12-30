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
    "ActivityFeed",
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
        "update LearnerConceptState": "stop_concept_reviews: a deleted saved word leaves the review queue",
    },
    "services/cefr_level_service.py": {
        "new UserLevelHistory": "apply_level_change: every level change leaves a history row",
        "profile.assessed_level": "apply_level_change: the working level",
        "user.level": "apply_level_change: the working level",
        "user.certified_level": "apply_level_change: only the level exam moves it, only upward",
    },
    "services/social_feed.py": {
        "new ActivityFeed": "publish_*: every feed line, in the transaction of what it tells",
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


LOWER_LAYERS = ("services", "crud", "models", "core", "schemas", "tasks")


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
        "Services, crud, models, core, schemas and tasks may not import a route module; "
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


CONSTANT_NAME = re.compile(r"^_?[A-Z][A-Z0-9_]*$")

# name -> (modules that may each define it, reason). D-002 was a constant copied
# into a route and left behind when the service took it over.
ALLOWED_DUPLICATE_CONSTANTS: dict[str, tuple[frozenset[str], str]] = {
    "ACTIVE_STATUSES": (
        frozenset({"services/content_agent_jobs.py", "services/notification_campaign_jobs.py", "services/ranking_agent_jobs.py"}),
        "each agent job has its own state machine with different states",
    ),
    "ALLOWED_TRANSITIONS": (
        frozenset({"services/content_agent_jobs.py", "services/notification_campaign_jobs.py", "services/ranking_agent_jobs.py"}),
        "each agent job has its own state machine with different transitions",
    ),
    "TERMINAL_STATUSES": (
        frozenset({"services/content_agent_jobs.py", "services/notification_campaign_jobs.py", "services/ranking_agent_jobs.py"}),
        "same three words today, but each job machine owns its terminal set",
    ),
    "APPROVED": (
        frozenset({"services/content_evidence.py", "services/question_review.py"}),
        "lesson review and question review are separate state machines (legacy vs rejected)",
    ),
    "NEEDS_REVIEW": (
        frozenset({"services/content_evidence.py", "services/question_review.py"}),
        "lesson review and question review are separate state machines (legacy vs rejected)",
    ),
    "BATCH_SIZE": (
        frozenset({"services/question_bank_builder.py", "services/vocabulary_translation.py"}),
        "different batches: questions per LLM call vs words per translation call",
    ),
    "PRUNE_BATCH_SIZE": (
        frozenset({"services/feature_processor.py", "services/skill_history_service.py", "services/wallet_retention_service.py"}),
        "per-table delete batch, tuned separately even if equal today",
    ),
    "BLUEPRINT": (
        frozenset({"services/ielts_paper_builder.py", "services/question_bank_builder.py"}),
        "IELTS question groups vs promotion-exam category mix",
    ),
    "LEVELS": (
        frozenset({"services/cefr_level_fit.py", "services/question_bank_builder.py", "services/reference_content.py", "services/youtube_pool.py"}),
        "different sets: exam levels exclude A1, youtube maps labels to levels, reference_content reads the enum",
    ),
    "CONTENT_SOURCES": (
        frozenset({"routes/xp.py", "services/content_xp_policy.py"}),
        "ordered display tuple vs pricing set; test_content_sources_agree keeps them equal",
    ),
    "FILE_FORMAT": (
        frozenset({"services/course_content_import.py", "services/reference_content.py"}),
        "version of two different file formats",
    ),
    "GAP_UI_TYPES": (
        frozenset({"core/blank_contract.py", "services/exercise_generation.py"}),
        "the generator also requires {blank} in dictation; the blank contract does not",
    ),
    "NEWS_CATEGORIES": (
        frozenset({"routes/news.py", "tasks/content_prefetch.py"}),
        "the prefetch warms a subset of the route's catalog",
    ),
    "PROMPT_VERSION": (
        frozenset({"services/exercise_generation.py", "services/question_bank_builder.py", "services/reading_lessons.py"}),
        "each generator versions its own prompt",
    ),
    "VERIFY_METHOD": (
        frozenset({"services/exercise_generation.py", "services/reading_lessons.py"}),
        "different verification passes (blind answer vs blind evidence)",
    ),
    "SECONDS_PER_ITEM": (
        frozenset({"routes/game_sessions.py", "services/learning_eval_study.py"}),
        "minimum game round pace vs study paper time limit per item",
    ),
    "SUBMIT_GRACE": (
        frozenset({"services/learning_eval_service.py", "services/level_exam_service.py"}),
        "study papers and promotion exams set their own grace; equal today by choice",
    ),
    "_ANSWER_KEYS": (
        frozenset({"routes/ielts.py", "routes/learning.py"}),
        "each route strips the answer fields its own payload carries",
    ),
    "_CONTRACTIONS": (
        frozenset({"core/free_form_writing.py", "services/answer_matching.py"}),
        "different expansions: tokenising suffixes vs normalising whole words for exact grading",
    ),
    "_QUOTED": (frozenset({"core/free_form_writing.py", "services/template_fit.py"}), "different quote patterns"),
    "_VOWELS": (frozenset({"core/free_form_writing.py", "services/cefr_level_fit.py"}), "Vietnamese-aware set vs English-only"),
    "_WORD": (
        frozenset({"core/blank_contract.py", "core/free_form_writing.py", "services/cefr_level_fit.py"}),
        "different tokenisers (apostrophes, digits, lowercase only)",
    ),
}


def _top_level_statements(body: list[ast.stmt]) -> list[ast.stmt]:
    """Module statements, including those inside top-level if/try blocks (not defs or classes)."""
    out: list[ast.stmt] = []
    for stmt in body:
        out.append(stmt)
        if isinstance(stmt, ast.If):
            out += _top_level_statements(stmt.body) + _top_level_statements(stmt.orelse)
        elif isinstance(stmt, ast.Try):
            nested = stmt.body + stmt.orelse + stmt.finalbody
            nested += [s for handler in stmt.handlers for s in handler.body]
            out += _top_level_statements(nested)
    return out


def _assigned_names(target: ast.AST) -> set[str]:
    if isinstance(target, (ast.Tuple, ast.List)):
        return {name for element in target.elts for name in _assigned_names(element)}
    if isinstance(target, ast.Starred):
        return _assigned_names(target.value)
    return {target.id} if isinstance(target, ast.Name) else set()


def _is_typevar(value: ast.AST) -> bool:
    return isinstance(value, ast.Call) and getattr(value.func, "id", getattr(value.func, "attr", None)) == "TypeVar"


def module_constants(source: str) -> set[str]:
    """UPPER_CASE names a module assigns at top level (imports and TypeVars do not count)."""
    names: set[str] = set()
    for node in _top_level_statements(ast.parse(source).body):
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        if _is_typevar(node.value):
            continue
        for target in targets:
            names |= {name for name in _assigned_names(target) if CONSTANT_NAME.match(name)}
    return names


def test_module_constants_are_defined_once() -> None:
    definers: dict[str, set[str]] = defaultdict(set)
    for path in sorted(APP.rglob("*.py")):
        for name in module_constants(path.read_text(encoding="utf-8")):
            definers[name].add(path.relative_to(APP).as_posix())
    duplicated = {name: paths for name, paths in definers.items() if len(paths) > 1}

    unexpected = sorted(
        f"{name}: {sorted(paths - ALLOWED_DUPLICATE_CONSTANTS.get(name, (frozenset(), ''))[0])}"
        for name, paths in duplicated.items()
        if not paths <= ALLOWED_DUPLICATE_CONSTANTS.get(name, (frozenset(), ""))[0]
    )
    stale = sorted(
        f"{name}: {path}"
        for name, (allowed, _reason) in ALLOWED_DUPLICATE_CONSTANTS.items()
        for path in allowed
        if path not in definers.get(name, set()) or name not in duplicated
    )
    assert not unexpected, (
        "A constant is defined in more than one module. Import it from the module that owns it "
        "(app/core/cefr.py for CEFR levels), or allowlist it with a reason if the meaning differs:\n"
        + "\n".join(unexpected)
    )
    assert not stale, (
        "These allowlisted modules no longer define the name (or it is no longer duplicated); "
        "remove them from ALLOWED_DUPLICATE_CONSTANTS:\n" + "\n".join(stale)
    )


def test_content_sources_agree() -> None:
    from app.routes.xp import CONTENT_SOURCES as shown
    from app.services.content_xp_policy import CONTENT_SOURCES as priced

    assert set(shown) == priced


def test_the_constant_detector_sees_each_form() -> None:
    assert module_constants("MAX = 5") == {"MAX"}
    assert module_constants("_LIMIT: int = 3") == {"_LIMIT"}
    assert module_constants("A, B = 1, 2") == {"A", "B"}
    assert module_constants("[C, (D, *E)] = x") == {"C", "D", "E"}
    assert module_constants("try:\n    X = 1\nexcept ImportError:\n    Y = 2\n") == {"X", "Y"}
    assert module_constants("if FLAG:\n    Z = 1\nelse:\n    W = 2\n") == {"Z", "W"}
    assert module_constants("T = TypeVar('T')") == set()
    assert module_constants("from x import MAX") == set()
    assert module_constants("ANNOTATED_ONLY: int") == set()
    assert module_constants("logger = get_logger()") == set()
    assert module_constants("def f():\n    INNER = 1\n") == set()
    assert module_constants("class C:\n    FIELD = 1\n") == set()


# Only a test may raise the certified level (rank reads it). A call that passes
# anything but a literal None for `certified=` (or **kwargs) must say source="exam".
ALLOWED_CERTIFYING_SOURCES: dict[str, str] = {
    "exam": "the promotion exam: the one way the certified level rises after placement",
}


def _level_change_names(tree: ast.AST) -> set[str]:
    names = {"apply_level_change"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {alias.asname for alias in node.names if alias.name == "apply_level_change" and alias.asname}
    return names


def certifying_sources(source: str) -> list[str | None]:
    """The literal `source=` of each apply_level_change call that may move the certified level."""
    tree = ast.parse(source)
    names = _level_change_names(tree)
    found: list[str | None] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)) not in names:
            continue
        certifies = any(
            kw.arg is None
            or (kw.arg == "certified" and not (isinstance(kw.value, ast.Constant) and kw.value.value is None))
            for kw in node.keywords
        )
        if not certifies:
            continue
        literal = next(
            (kw.value.value for kw in node.keywords
             if kw.arg == "source" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str)),
            None,
        )
        found.append(literal)
    return found


def test_only_a_test_moves_the_certified_level() -> None:
    seen: set[str | None] = set()
    offenders: list[str] = []
    for path, source in _app_sources().items():
        for literal in certifying_sources(source):
            seen.add(literal)
            if literal not in ALLOWED_CERTIFYING_SOURCES:
                offenders.append(f"{path}: source={literal!r}")
    stale = sorted(s for s in ALLOWED_CERTIFYING_SOURCES if s not in seen)
    assert not offenders, (
        "Only the level exam may pass certified= to apply_level_change (rank reads the certified "
        "level), and it must say source=\"exam\" literally; pass working= instead:\n" + "\n".join(sorted(offenders))
    )
    assert not stale, f"No call certifies with these sources any more; remove them from ALLOWED_CERTIFYING_SOURCES: {stale}"


def test_the_certifier_detector_sees_each_form() -> None:
    assert certifying_sources("apply_level_change(db, u, p, source='exam', certified=lvl)") == ["exam"]
    assert certifying_sources("await svc.apply_level_change(db, u, p, source=s, certified=x)") == [None]
    assert certifying_sources("apply_level_change(db, u, p, **kwargs)") == [None]
    assert certifying_sources("from m import apply_level_change as alc\nalc(db, u, p, source='self', certified=x)") == ["self"]
    assert certifying_sources("apply_level_change(db, u, p, source='self', working='B1')") == []
    assert certifying_sources("apply_level_change(db, u, p, source='placement', certified=None)") == []
    assert certifying_sources("other(certified=lvl)") == []


def test_learner_update_requests_cannot_name_a_certified_level_or_rank() -> None:
    from app.routes.user_management import UserUpdateRequest
    from app.schemas.user import AdminUserUpdate, UserUpdate

    for model in (UserUpdate, AdminUserUpdate, UserUpdateRequest):
        assert not {"certified_level", "rank"} & set(model.model_fields), model.__name__


# Known false negative: a field typed through an alias (`Seconds = int`) is not seen as numeric.
CLAIMED_DURATION = re.compile(r"(_ms|_seconds|_minutes)$|^duration|^time_spent")
NUMERIC_TYPES = frozenset({
    "int", "float", "conint", "confloat",
    "PositiveInt", "NonNegativeInt", "PositiveFloat", "NonNegativeFloat",
})
REQUEST_MODEL_DIRS = ("schemas", "routes")
PARAM_SOURCES = frozenset({"Body", "Query", "Form"})

# "Class.field" -> reason. A request field here is a number the client claims.
ALLOWED_UNBOUNDED_DURATIONS: dict[str, str] = {
    "GameSessionCompleteResponse.duration_seconds": "response schema",
    "LocationUpdateResponse.expires_in_seconds": "response schema",
    "UserActivityLog.time_spent_minutes": "response schema",
    "LessonCompleteResponse.time_spent_seconds": "response schema",
    "RecommendationResponse.latency_ms": "response schema",
    "PronunciationEvaluationResponse.duration_ms": "response schema",
    "VocabularyReviewHistoryItem.time_spent_ms": "response schema",
    "IeltsTestSummary.duration_minutes": "response schema",
    "ContentActivityResponse.total_minutes": "response schema",
    "LessonContentResponse.estimated_minutes": "response schema",
    "LessonDetailResponse.estimated_minutes": "response schema",
    "WeeklyProgressData.study_time_minutes": "response schema",
    "LessonBase.estimated_minutes": (
        "admin-authored lesson metadata, not a learner claim; LessonBase also backs LessonResponse, "
        "so a bound would refuse stored rows"
    ),
    "LessonUpdate.estimated_minutes": "admin-authored lesson metadata, not a learner claim (same rule as LessonCreate)",
    "OnboardingProfile.daily_minutes": "bounded by its validator: one of ALLOWED_DAILY_MINUTES (5-60)",
    "TestExamBase.duration_minutes": "response base; TestExamCreate/TestExamUpdate re-declare it with bounds",
    "XPAwardRequest.duration_seconds": "ignored: price_content_award sets the duration on the server",
}


def _is_bound_value(value: ast.AST) -> bool:
    return not (isinstance(value, ast.Constant) and value.value is None)


def _declares_upper_bound(node: ast.AST | None) -> bool:
    if node is None:
        return False
    for n in ast.walk(node):
        if not isinstance(n, ast.Call):
            continue
        if any(kw.arg in ("le", "lt") and _is_bound_value(kw.value) for kw in n.keywords):
            return True
        if getattr(n.func, "id", getattr(n.func, "attr", None)) in ("Le", "Lt") and n.args:
            return True
    return False


def _is_numeric(annotation: ast.AST | None) -> bool:
    return annotation is not None and any(
        isinstance(n, ast.Name) and n.id in NUMERIC_TYPES for n in ast.walk(annotation)
    )


def _names_param_source(node: ast.AST | None) -> bool:
    return node is not None and any(
        isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", None)) in PARAM_SOURCES
        for n in ast.walk(node)
    )


def unbounded_duration_fields(source: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef):
            for stmt in node.body:
                if not (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)):
                    continue
                if not (CLAIMED_DURATION.search(stmt.target.id) and _is_numeric(stmt.annotation)):
                    continue
                if not (_declares_upper_bound(stmt.annotation) or _declares_upper_bound(stmt.value)):
                    found.add(f"{node.name}.{stmt.target.id}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args.args + node.args.kwonlyargs
            defaults = [None] * (len(node.args.args) - len(node.args.defaults)) + node.args.defaults
            defaults += node.args.kw_defaults
            for arg, default in zip(args, defaults):
                if not (CLAIMED_DURATION.search(arg.arg) and _is_numeric(arg.annotation)):
                    continue
                if not (_names_param_source(default) or _names_param_source(arg.annotation)):
                    continue
                if not (_declares_upper_bound(arg.annotation) or _declares_upper_bound(default)):
                    found.add(f"{node.name}({arg.arg})")
    return found


def test_client_claimed_durations_are_bounded() -> None:
    """A client-reported duration with no ceiling is a number anyone can make as large as they like."""
    found: set[str] = set()
    for layer in REQUEST_MODEL_DIRS:
        for path in (APP / layer).rglob("*.py"):
            found |= unbounded_duration_fields(path.read_text(encoding="utf-8"))
    unexpected = sorted(found - set(ALLOWED_UNBOUNDED_DURATIONS))
    stale = sorted(set(ALLOWED_UNBOUNDED_DURATIONS) - found)
    assert not unexpected, (
        "A duration field with no upper bound. Add le=/lt= (Field, Query, conint or Annotated), "
        "or allowlist a response schema with its reason:\n" + "\n".join(unexpected)
    )
    assert not stale, f"Now bounded or gone; remove from ALLOWED_UNBOUNDED_DURATIONS: {stale}"


def test_the_duration_detector_sees_each_form() -> None:
    def fields(body: str) -> set[str]:
        return unbounded_duration_fields(f"class M(BaseModel):\n    {body}\n")

    def params(signature: str) -> set[str]:
        return unbounded_duration_fields(f"async def route({signature}):\n    pass\n")

    assert fields("time_spent_ms: int = Field(0, ge=0)") == {"M.time_spent_ms"}
    assert fields("duration_seconds: Optional[int] = None") == {"M.duration_seconds"}
    assert fields("latency_ms: float") == {"M.latency_ms"}
    assert fields("limit_minutes: int = 20") == {"M.limit_minutes"}
    assert fields("time_spent_ms: int = Field(0, le=None)") == {"M.time_spent_ms"}
    assert fields("time_spent_ms: int = Field(0, ge=0, le=3_600_000)") == set()
    assert fields("duration_seconds: conint(ge=0, lt=86400) = 0") == set()
    assert fields("time_spent_seconds: Annotated[int, Field(le=86400)] = 0") == set()
    assert fields("time_spent_seconds: Annotated[int, Le(86400)] = 0") == set()
    assert fields("duration_label: str = ''") == set()
    assert fields("score: int = 0") == set()
    assert params("duration_seconds: int = Query(0)") == {"route(duration_seconds)"}
    assert params("*, time_spent_ms: Annotated[int, Body()]") == {"route(time_spent_ms)"}
    assert params("duration_seconds: int = Query(0, le=3600)") == set()
    assert params("duration_seconds: int = 0") == set()
# Stateful sittings: a read-check-write (open a sitting, grade it, excuse it) must hold a
# per-learner row lock, or two requests both pass the check (two sittings, two grades).
# function -> lock helpers that satisfy it. Lock order: the user row first, then the child row.
SITTING_LOCKS: dict[tuple[str, str], frozenset[str]] = {
    ("services/level_exam_service.py", "open_sitting"): frozenset({"lock_users"}),
    ("services/level_exam_service.py", "lock_sitting"): frozenset({"lock_users"}),
    ("services/level_exam_service.py", "excuse_sitting"): frozenset({"lock_users"}),
    # The study serialises one learner on their enrollment row; it never also locks the user.
    ("services/learning_eval_service.py", "start"): frozenset({"lock_enrollment"}),
    ("services/learning_eval_service.py", "submit"): frozenset({"lock_enrollment"}),
}
# Routes that open or close a level exam sitting must go through the locked entry point.
SITTING_ROUTES: dict[tuple[str, str], str] = {
    ("routes/level_exam.py", "start_exam"): "open_sitting",
    ("routes/level_exam.py", "submit_exam"): "lock_sitting",
}


def _function(path: str, name: str) -> ast.AsyncFunctionDef | ast.FunctionDef:
    tree = ast.parse((APP / path).read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"{path}:{name} is gone; update SITTING_LOCKS / SITTING_ROUTES")


def _calls(node: ast.AST) -> list[tuple[int, str]]:
    found = []
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            func = call.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name:
                found.append((call.lineno, name))
    return sorted(found)


def test_stateful_sittings_take_a_per_learner_lock_user_row_first():
    for (path, name), helpers in SITTING_LOCKS.items():
        calls = _calls(_function(path, name))
        names = [call for _, call in calls]
        assert helpers & set(names), f"{path}:{name} must call one of {sorted(helpers)}"
        if "lock_users" in names and "lock_row" in names:
            assert names.index("lock_users") < names.index("lock_row"), (
                f"{path}:{name} locks the child row before the user row"
            )


# Streak paths that also write rows referencing the user (gem ledger, freeze grant, daily activity).
# XP awards lock the user row and then the streak row; these must take them in the same order.
STREAK_LOCKS: frozenset[tuple[str, str]] = frozenset({
    ("routes/progress.py", "update_streak"),
    ("routes/progress.py", "use_streak_freeze"),
    ("routes/progress.py", "restore_streak"),
    ("routes/progress.py", "claim_daily_reward"),
    ("routes/learner_state.py", "_credit_chat_streak"),
    ("routes/game_sessions.py", "complete_game_session"),
    ("routes/learning.py", "complete_lesson"),
    ("routes/vocabulary.py", "submit_review"),
    ("services/xp_service.py", "award_xp_transaction"),
})
TAKES_STREAK_ROW = frozenset({"with_for_update", "update_user_streak"})


def test_streak_paths_lock_the_user_row_first():
    for path, name in sorted(STREAK_LOCKS):
        names = [call for _, call in _calls(_function(path, name))]
        taken = [names.index(call) for call in TAKES_STREAK_ROW & set(names)]
        assert taken, f"{path}:{name} no longer locks a streak row; drop it from STREAK_LOCKS"
        assert "lock_reward_user" in names and names.index("lock_reward_user") < min(taken), (
            f"{path}:{name} must call lock_reward_user before it locks the streak row"
        )


def test_every_streak_credit_is_in_the_lock_order_guard():
    callers = {
        (path, node.name)
        for path, source in _app_sources().items()
        if "update_user_streak(" in source
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.AsyncFunctionDef) and "update_user_streak" in {c for _, c in _calls(node)}
    }
    assert callers <= STREAK_LOCKS, f"add to STREAK_LOCKS: {sorted(callers - STREAK_LOCKS)}"


def test_sitting_routes_use_the_locked_entry_points():
    for (path, name), entry in SITTING_ROUTES.items():
        names = {call for _, call in _calls(_function(path, name))}
        assert entry in names, f"{path}:{name} must open/close the sitting through {entry}"


ENTITLEMENT_OWNER = "services/entitlement_service.py"
ENTITLEMENT_MODEL_ALLOWED: dict[str, str] = {
    ENTITLEMENT_OWNER: "the one reader and writer of UserEntitlement",
}
ENTITLEMENT_DECISION = re.compile(
    r"""\.expires_at\s*(?:[<>]=?|==|!=)|(?:[<>]=?)\s*\w+\.expires_at\b|\.status\s*(?:==|!=|in\b|not\s+in\b)\s*[("'{\[]"""
)


def entitlement_decisions(source: str) -> list[str]:
    return [m.group(0) for m in ENTITLEMENT_DECISION.finditer(source)]


def test_premium_is_decided_in_one_place() -> None:
    """`/entitlements/me` once read `status == "active"` and kept expired subscriptions premium.

    Only `EntitlementService` may name `UserEntitlement`; a module that holds an entitlement
    row (it calls `EntitlementService`) may display its fields but never compare its status or
    expiry: that decision is `EntitlementService.is_active` / `row_is_active`.
    """
    sources = _app_sources()
    model_users = sorted(
        path for path, source in sources.items()
        if re.search(r"\bUserEntitlement\b", source) and path not in ENTITLEMENT_MODEL_ALLOWED
    )
    assert not model_users, f"go through EntitlementService, not UserEntitlement: {model_users}"
    deciders = sorted(
        f"{path}: {hit}"
        for path, source in sources.items()
        if path != ENTITLEMENT_OWNER and "EntitlementService" in source
        for hit in entitlement_decisions(source)
    )
    assert not deciders, f"use EntitlementService.is_active/row_is_active: {deciders}"
    for path in ENTITLEMENT_MODEL_ALLOWED:
        assert "UserEntitlement" in sources[path], f"{path} no longer uses UserEntitlement: drop it"


def test_the_entitlement_decision_detector_sees_each_form() -> None:
    assert entitlement_decisions('row.status == "active"')
    assert entitlement_decisions("row.status != 'expired'")
    assert entitlement_decisions('row.status in ("active",)')
    assert entitlement_decisions("row.expires_at > now")
    assert entitlement_decisions("now < row.expires_at")
    assert not entitlement_decisions('"status": row.status if row else "none"')
    assert not entitlement_decisions('"expires_at": _iso(row.expires_at)')


def test_bearer_auth_accepts_only_our_own_tokens():
    """A provider token taken as a session outlives a password change; exchange it at /auth/*."""
    source = (Path(__file__).resolve().parents[1] / "app/core/dependencies.py").read_text()
    assert "firebase_auth" not in source and "google_auth" not in source


OTHER_LEARNER_ROUTES = ("routes/gamification.py", "services/social_profiles.py", "crud/user.py", "routes/xp.py")


def test_other_learners_are_named_through_public_profile() -> None:
    """A Google sign-up once got its username from the email address, and every list showed it."""
    sources = _app_sources()
    raw = {path: re.findall(r"(?<!current_)user\.(?:username|display_name|email)\b", sources[path]) for path in OTHER_LEARNER_ROUTES}
    assert not any(raw.values()), f"use public_name()/public_username() from app.core.public_profile: {raw}"


def test_every_session_dependency_commits_before_the_response() -> None:
    """See get_db: a missing scope commits after the answer, and mixing scopes opens a second session."""
    tests = {path.name: path.read_text(encoding="utf-8") for path in Path(__file__).parent.rglob("test_*.py")}
    sources = _app_sources() | tests
    wrong = [
        path for path, source in sources.items()
        for call in re.findall(r"Depends\(\s*get_db\b[^)]*\)", source)
        if call != 'Depends(get_db, scope="function")'
    ]
    assert not wrong, f'use Depends(get_db, scope="function") in: {sorted(set(wrong))}'
