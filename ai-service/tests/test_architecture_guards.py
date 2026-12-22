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
    "api/routes/ai.py": MONGO_LEGACY_REASON,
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


def test_groq_reasoning_override_detector() -> None:
    assert _missing_groq_reasoning_override('client.post("https://api.groq.com")')
    assert _missing_groq_reasoning_override("httpx.post(groq_chat_url(), json=payload)")
    assert not _missing_groq_reasoning_override('_throttled_post_json(url="/chat/completions")')


def test_mongo_collection_detector() -> None:
    assert _calls_mongo_collection('db["stories"].find({})')
    assert _calls_mongo_collection("self.db.sessions.find_one({})")
    assert not _calls_mongo_collection('text.find("db")')
    assert not _calls_mongo_collection('feedback.find("x")')
