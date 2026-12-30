import ast
import re
from pathlib import Path
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[1]

GROQ_ALLOWLIST = {
    "api/core/groq_endpoint.py": "only defines the URL constant",
    "api/services/trace_cag/llm_client.py": "defines the override itself",
}

MONGO_LEGACY_REASON = "legacy: move this access into a service when the route is next changed"
MONGO_ALLOWLIST = MappingProxyType({
    "api/routes/admin.py": MONGO_LEGACY_REASON,
    "api/routes/chat.py": MONGO_LEGACY_REASON,
    "api/routes/lexi_chat.py": MONGO_LEGACY_REASON,
})

MONGO_METHODS = {
    "find",
    "find_one",
    "insert_one",
    "insert_many",
    "update_one",
    "update_many",
    "replace_one",
    "delete_one",
    "delete_many",
    "aggregate",
    "count_documents",
    "find_one_and_update",
    "bulk_write",
}


# Every LLM entry point a route can reach. A route function that references one
# must charge `enforce_llm_quota` (abuse ceiling + the shared Free cap), or be
# classified in LLM_QUOTA_EXEMPT with its reason. A new LLM service goes here.
LLM_ENTRYPOINTS = frozenset({
    # chat pipelines
    "run_lexi_pipeline",
    "stream_lexi_chat",
    "get_orchestrator",
    "call_tracecag_with_retry",
    "stream_tracecag_topic_message",
    "get_trace_cag",
    "get_trace_cag_service",
    "DuplexTurn",
    "stream_llm_tokens",
    # single-shot LLM helpers
    "suggest_replies",
    "build_visual_card",
    "diagnose_node",
    "grade_submission",
    "_throttled_post_json",
    "get_ollama_service",
})
ADMIN_ONLY = "admin or internal key only, no learner caller"
ABUSE_CEILING_ONLY = (
    "decorates a message Lexi already sent, so it takes no Free chat turn; "
    "enforce_llm_aux_quota gives free learners a small daily limit instead"
)
LLM_QUOTA_EXEMPT = MappingProxyType({
    "api/routes/ai.py::analyze_with_trace_cag": ADMIN_ONLY,
    "api/routes/ai.py::trace_cag_health": "builds the pipeline, calls no model",
    "api/routes/integration_trace_cag.py::analyze": ADMIN_ONLY,
    "api/routes/ai.py::get_monitoring_dashboard": ADMIN_ONLY,
    "api/routes/topic_chat.py::check_llm_health": "health: reads orchestrator stats, calls no model",
    "api/routes/lexi_chat.py::suggest_lexi_replies": ABUSE_CEILING_ONLY,
    "api/routes/lexi_chat.py::visualize_lexi_message": ABUSE_CEILING_ONLY,
    "api/routes/error_diagnosis.py::diagnose_error": ADMIN_ONLY,
    "api/routes/ielts_grading.py::grade": ADMIN_ONLY,
    "api/routes/translate.py::_translate_via_groq": "helper of the admin-key /translate route",
    "api/routes/translate.py::_translate_via_ollama": "helper of the admin-key /translate route",
    "api/routes/ollama_router.py::ollama_health": ADMIN_ONLY,
    "api/routes/ollama_router.py::ollama_chat": ADMIN_ONLY,
    "api/routes/ollama_router.py::ollama_analyze": ADMIN_ONLY,
    "api/routes/ollama_router.py::list_ollama_models": ADMIN_ONLY,
})


GROQ_ENDPOINT_MARKERS = ("chat/completions", "api.groq.com", "GROQ_CHAT_URL", "groq_chat_url")
MONGO_RECEIVER = re.compile(r"collection|(?<![A-Za-z])db(?![A-Za-z])")


def _missing_groq_reasoning_override(source: str) -> bool:
    mentions_endpoint = any(marker in source for marker in GROQ_ENDPOINT_MARKERS)
    mentions_override = "_throttled_post_json" in source or "_qwen_reasoning_overrides" in source
    return mentions_endpoint and not mentions_override


def _calls_mongo_collection(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in MONGO_METHODS:
            continue
        receiver = node.func.value
        if isinstance(receiver, ast.Subscript):
            return True
        if isinstance(receiver, (ast.Attribute, ast.Name)):
            receiver_source = ast.get_source_segment(source, receiver) or ""
            if MONGO_RECEIVER.search(receiver_source):
                return True
    return False


def _names(node: ast.AST) -> set[str]:
    found = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            found.add(child.id)
        elif isinstance(child, ast.Attribute):
            found.add(child.attr)
    return found


def _llm_route_functions(source: str) -> dict[str, bool]:
    """Module-level functions that reference an LLM entry point, mapped to
    whether they call enforce_llm_quota."""
    result = {}
    for node in ast.parse(source).body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        names = _names(node)
        if names & LLM_ENTRYPOINTS:
            result[node.name] = _calls_llm_quota(node)
    return result


def _calls_llm_quota(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == "enforce_llm_quota":
                return True
    return False


def test_every_route_reaching_an_llm_is_classified() -> None:
    charged = set()
    unclassified = []
    exempt_seen = set()
    for path in sorted((ROOT / "api" / "routes").glob("*.py")):
        relative_path = path.relative_to(ROOT).as_posix()
        for function, calls_quota in _llm_route_functions(path.read_text(encoding="utf-8")).items():
            key = f"{relative_path}::{function}"
            if calls_quota:
                charged.add(key)
            elif key in LLM_QUOTA_EXEMPT:
                exempt_seen.add(key)
            else:
                unclassified.append(key)
    stale = sorted(LLM_QUOTA_EXEMPT.keys() - exempt_seen)
    errors = []
    if unclassified:
        errors.append(
            "Charge enforce_llm_quota (api/core/quota_guard.py) before the LLM, or classify "
            "in LLM_QUOTA_EXEMPT with a reason: " + ", ".join(unclassified)
        )
    if stale:
        errors.append("Remove these entries from LLM_QUOTA_EXEMPT: " + ", ".join(stale))
    assert charged, "LLM_ENTRYPOINTS matched no charged route: the names drifted from the code"
    assert not errors, "\n".join(errors)


def test_llm_route_classifier_detector() -> None:
    source = """
async def chat():
    await enforce_llm_quota(uid, "x", text=m)
    return await svc.run_lexi_pipeline(request)

async def chips():
    from api.services.lexi_reply_suggestions import suggest_replies
    return await suggest_replies(text)

async def analyze(service=Depends(get_trace_cag_service)):
    return 1

def plain():
    return "run_lexi_pipeline"
"""
    assert _llm_route_functions(source) == {"chat": True, "chips": False, "analyze": False}


def test_groq_endpoint_references_require_reasoning_override() -> None:
    offending = []
    for path in sorted((ROOT / "api").rglob("*.py")):
        relative_path = path.relative_to(ROOT).as_posix()
        if relative_path not in GROQ_ALLOWLIST and _missing_groq_reasoning_override(
            path.read_text(encoding="utf-8")
        ):
            offending.append(relative_path)

    assert not offending, (
        "Every API file referencing chat/completions or api.groq.com must contain "
        "_throttled_post_json or _qwen_reasoning_overrides to apply Groq's Qwen reasoning override.\n"
        + "\n".join(offending)
    )


def test_the_groq_url_is_built_in_one_place() -> None:
    """A second copy ignores GROQ_BASE_URL, so load tests on staging would spend the real quota."""
    copies = sorted(
        path.relative_to(ROOT).as_posix()
        for folder in ("api", "scripts")
        for path in (ROOT / folder).rglob("*.py")
        if "api.groq.com" in path.read_text(encoding="utf-8")
    )
    assert copies == ["api/core/groq_endpoint.py"], "Use groq_chat_url() (api/core/groq_endpoint.py)"


def test_routes_have_no_new_mongo_access() -> None:
    offenders = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "api" / "routes").glob("*.py")
        if _calls_mongo_collection(path.read_text(encoding="utf-8"))
    }
    new = sorted(offenders - MONGO_ALLOWLIST.keys())
    stale = sorted(MONGO_ALLOWLIST.keys() - offenders)
    errors = []
    if new:
        errors.append("Move direct Mongo collection calls into a service for: " + ", ".join(new))
    if stale:
        errors.append("Remove these entries from MONGO_ALLOWLIST: " + ", ".join(stale))

    assert not errors, "\n".join(errors)


def test_no_route_reaches_the_observation_replay_collection() -> None:
    """The spool replays what it finds there with the service token, so only the spool writes it."""
    offenders = [
        path.name for path in (ROOT / "api" / "routes").rglob("*.py") if "ai_interactions" in path.read_text()
    ]
    assert not offenders, "Use another collection in: " + ", ".join(offenders)


def test_groq_reasoning_override_detector() -> None:
    assert _missing_groq_reasoning_override('client.post("https://api.groq.com")')
    assert _missing_groq_reasoning_override("httpx.post(groq_chat_url(), json=payload)")
    assert not _missing_groq_reasoning_override('_throttled_post_json(url="/chat/completions")')


def test_mongo_collection_detector() -> None:
    assert _calls_mongo_collection('db["stories"].find({})')
    assert _calls_mongo_collection("self.db.sessions.find_one({})")
    assert not _calls_mongo_collection('text.find("db")')
    assert not _calls_mongo_collection('feedback.find("x")')


def _module_level_imports(source: str, module: str) -> list[int]:
    """Line numbers where `module` is imported outside any function body."""
    found: list[int] = []

    def visit(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Import) and any(a.name.split(".")[0] == module for a in child.names):
                found.append(child.lineno)
            elif isinstance(child, ast.ImportFrom) and (child.module or "").split(".")[0] == module:
                found.append(child.lineno)
            visit(child)

    visit(ast.parse(source))
    return found


def test_llama_cpp_is_only_imported_lazily() -> None:
    """llama-cpp-python is an optional extra: a module-level import would stop the app booting without it."""
    offenders = [
        f"{path.relative_to(ROOT).as_posix()}:{line}"
        for path in (ROOT / "api").rglob("*.py")
        for line in _module_level_imports(path.read_text(encoding="utf-8"), "llama_cpp")
    ]
    assert not offenders, "Import llama_cpp inside the function that uses it: " + ", ".join(offenders)


def test_module_level_import_detector() -> None:
    assert _module_level_imports("import llama_cpp", "llama_cpp") == [1]
    assert _module_level_imports("try:\n    from llama_cpp import Llama\nexcept ImportError:\n    pass", "llama_cpp") == [2]
    assert _module_level_imports("def f():\n    from llama_cpp import Llama", "llama_cpp") == []
    assert _module_level_imports("class C:\n    async def f(self):\n        import llama_cpp", "llama_cpp") == []


_WARMUP_ROUTE_CHECK = """
from fastapi.routing import APIRoute
from api.main import app
from api.routes.admin import verify_admin_api_key

def calls(dependant):
    found = set()
    for dep in dependant.dependencies:
        found.add(dep.call)
        found |= calls(dep)
    return found

from api.routes import ai

# FastAPI >= 0.16x keeps an included router as one nested entry in app.routes, so read the ai router itself.
routes = [(r.path, r) for r in app.routes if isinstance(r, APIRoute)]
routes += [("/api/v1/ai" + r.path, r) for r in ai.router.routes if isinstance(r, APIRoute)]
warmups = [(path, r) for path, r in routes if "warmup" in path]
print("PATHS", sorted({path for path, _ in warmups}))
print("OPEN", sorted(f"{sorted(r.methods)} {path}" for path, r in warmups if verify_admin_api_key not in calls(r.dependant)))
"""


def test_warmup_routes_require_the_admin_key() -> None:
    """Startup already warms the models; an open trigger let anyone make the service reload them."""
    import ast as _ast
    import os
    import subprocess
    import sys

    # A fresh interpreter: other tests replace route modules in sys.modules, which hides real routes from app.routes.
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
    env["SECRET_KEY"] = "test-import-check-not-a-runtime-secret"
    result = subprocess.run(
        [sys.executable, "-c", _WARMUP_ROUTE_CHECK],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    lines = {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in result.stdout.splitlines() if line.startswith(("PATHS ", "OPEN "))}
    paths = set(_ast.literal_eval(lines["PATHS"]))
    open_routes = _ast.literal_eval(lines["OPEN"])
    assert paths >= {"/warmup", "/api/v1/warmup", "/api/v1/ai/warmup"}
    assert not open_routes, "Warm-up routes without verify_admin_api_key: " + ", ".join(open_routes)
