import hashlib
from pathlib import Path

from app.services import cefr_level_fit

AI_COPY = Path(__file__).resolve().parents[2] / "ai-service" / "data" / "lexicon" / "cefr_vocabulary.jsonl"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_vendored_lexicon_is_the_ai_service_copy():
    if not AI_COPY.exists():
        return
    assert _sha(cefr_level_fit.LEXICON_PATH) == _sha(AI_COPY)


def test_reference_lexicon_lists_common_words_at_their_level():
    lexicon = cefr_level_fit.reference_lexicon()
    assert lexicon["a"] == "A1"
    assert len(lexicon) > 5000


def test_the_lexicon_is_not_served_by_any_route():
    from app.main import app

    assert not [r.path for r in app.routes if "lexicon" in getattr(r, "path", "")]
