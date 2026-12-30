"""
Tests for Vocabulary API Routes
/Users/nguyenhuuthang/Documents/RepoGitHub/LexiLingo/backend-service/app/routes/vocabulary.py

Covers:
- GET  /api/v1/vocabulary/items              — list vocab items (public)
- GET  /api/v1/vocabulary/items/{id}         — get vocab item (public)
- GET  /api/v1/vocabulary/collection         — user vocab collection (auth)
- POST /api/v1/vocabulary/collection         — add to collection (auth, query param)
- POST /api/v1/vocabulary/collection/quick-save — quick-save from app surfaces
- POST /api/v1/vocabulary/collection/bulk    — bulk add (auth)
- GET  /api/v1/vocabulary/due                — due for review (auth)
- POST /api/v1/vocabulary/review/{id}        — submit review (auth)
- GET  /api/v1/vocabulary/stats              — vocab stats (auth)
- POST /api/v1/vocabulary/decks              — create deck (auth, query params)
- GET  /api/v1/vocabulary/decks              — list decks (auth)
"""

import pytest
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport


BASE = "/api/v1/vocabulary"
VOCAB_ID = "00000000-0000-0000-0000-000000000050"
USER_VOCAB_ID = "00000000-0000-0000-0000-000000000060"


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture(autouse=True)
def _no_enrichment_broker():
    with patch("app.routes.vocabulary.schedule_enrichment", autospec=True) as queued:
        yield queued


@pytest.fixture
async def auth_client():
    from app.main import app
    from app.core.database import get_db
    from app.core.dependencies import get_current_user

    mock_result = MagicMock()
    mock_result.one.return_value = (0, None)
    mock_result.scalar.return_value = None
    mock_result.scalar_one_or_none.return_value = None
    mock_result.scalars.return_value.all.return_value = []
    mock_result.all.return_value = []
    mock_session = MagicMock()
    mock_session.scalars = AsyncMock(return_value=[])

    async def fake_execute(query):
        return mock_result

    mock_session.execute = fake_execute
    mock_session.add = MagicMock()
    mock_session.commit = AsyncMock()
    mock_session.flush = AsyncMock()
    mock_session.refresh = AsyncMock()

    mock_user = MagicMock()
    mock_user.id = "00000000-0000-0000-0000-000000000001"
    mock_user.username = "testuser"
    mock_user.email = "test@example.com"
    mock_user.is_active = True
    mock_user.is_verified = True
    mock_user.level = "A1"
    mock_user.native_language = "vi"
    mock_user.target_language = "en"
    mock_user.total_xp = 100
    mock_user.display_name = "Test User"

    async def mock_get_db():
        yield mock_session

    async def mock_get_current_user():
        return mock_user

    app.dependency_overrides[get_db] = mock_get_db
    app.dependency_overrides[get_current_user] = mock_get_current_user

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, mock_session, mock_result, mock_user
    app.dependency_overrides.clear()


@pytest.fixture
async def no_auth_client():
    from app.main import app
    from app.core.database import get_db

    mock_result = MagicMock()
    mock_result.one.return_value = (0, None)
    mock_result.scalar.return_value = None
    mock_result.scalar_one_or_none.return_value = None
    mock_result.scalars.return_value.all.return_value = []
    mock_result.all.return_value = []
    mock_session = MagicMock()
    mock_session.scalars = AsyncMock(return_value=[])

    async def fake_execute(query):
        return mock_result

    mock_session.execute = fake_execute

    async def mock_get_db():
        yield mock_session

    app.dependency_overrides[get_db] = mock_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


def _make_mock_vocab_item(vocab_id: str = VOCAB_ID):
    """Build a mock VocabularyItem."""
    item = MagicMock()
    item.id = uuid.UUID(vocab_id)
    item.word = "hello"
    item.definition = "A greeting"
    item.translation = {"vi": "xin chào"}
    item.part_of_speech = "interjection"
    item.pronunciation = "həˈləʊ"
    item.difficulty_level = "A1"
    item.audio_url = None
    item.examples = ["Hello, how are you?"]
    item.tags = None
    item.course_id = None
    item.lesson_id = None
    item.usage_frequency = 0
    item.is_basic = False
    item.created_at = datetime.now(UTC)
    item.updated_at = datetime.now(UTC)
    return item


def _make_mock_user_vocab():
    """Build a mock UserVocabulary."""
    uv = MagicMock()
    uv.id = uuid.UUID(USER_VOCAB_ID)
    uv.vocabulary_id = uuid.UUID(VOCAB_ID)
    uv.user_id = uuid.UUID("00000000-0000-0000-0000-000000000001")
    uv.status = "learning"
    uv.ease_factor = 2.5
    uv.interval = 1
    uv.streak = 0
    uv.repetitions = 0
    uv.next_review_date = datetime.now(UTC)
    uv.last_reviewed_at = None
    uv.fsrs_stability = 0.0
    uv.fsrs_difficulty = 0.0
    uv.fsrs_elapsed_days = 0
    uv.fsrs_scheduled_days = 0
    uv.fsrs_reps = 0
    uv.fsrs_lapses = 0
    uv.fsrs_state = 0
    uv.fsrs_last_review = None
    uv.is_due = False
    uv.accuracy = 0.0
    uv.total_reviews = 0
    uv.correct_reviews = 0
    uv.longest_streak = 0
    uv.total_xp_earned = 0
    uv.notes = None
    uv.source_type = None
    uv.added_at = datetime.now(UTC)
    return uv


# ============================================================================
# GET /api/v1/vocabulary/items  — List vocab items (public)
# ============================================================================

class TestGetVocabularyItems:
    """Tests for GET /api/v1/vocabulary/items."""

    @pytest.mark.asyncio
    async def test_returns_200_with_empty_list(self, no_auth_client: AsyncClient):
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_items", new=AsyncMock(return_value=[])):
            response = await no_auth_client.get(f"{BASE}/items")
        assert response.status_code == 200
        assert response.json() == []

    @pytest.mark.asyncio
    async def test_does_not_require_auth(self, no_auth_client: AsyncClient):
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_items", new=AsyncMock(return_value=[])):
            response = await no_auth_client.get(f"{BASE}/items")
        assert response.status_code != 401

    @pytest.mark.asyncio
    async def test_search_param_calls_search_method(self, no_auth_client: AsyncClient):
        mock_search = AsyncMock(return_value=[])
        with patch("app.crud.vocabulary.vocabulary_crud.search_vocabulary", new=mock_search):
            response = await no_auth_client.get(f"{BASE}/items?search=hello")
        assert response.status_code == 200
        mock_search.assert_called_once()

    @pytest.mark.asyncio
    async def test_limit_max_is_100(self, no_auth_client: AsyncClient):
        """limit > 100 should fail validation."""
        response = await no_auth_client.get(f"{BASE}/items?limit=101")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_limit_min_is_1(self, no_auth_client: AsyncClient):
        response = await no_auth_client.get(f"{BASE}/items?limit=0")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_difficulty_level_filter_is_forwarded(self, no_auth_client: AsyncClient):
        mock_get_items = AsyncMock(return_value=[])
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_items", new=mock_get_items):
            await no_auth_client.get(f"{BASE}/items?difficulty_level=B1")
        _, call_kwargs = mock_get_items.call_args
        assert call_kwargs.get("difficulty_level") == "B1"


# ============================================================================
# GET /api/v1/vocabulary/items/{id}  — Get single vocab item (public)
# ============================================================================

class TestGetVocabularyItem:
    """Tests for GET /api/v1/vocabulary/items/{vocabulary_id}."""

    @pytest.mark.asyncio
    async def test_returns_404_when_not_found(self, no_auth_client: AsyncClient):
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_item", new=AsyncMock(return_value=None)):
            response = await no_auth_client.get(f"{BASE}/items/{VOCAB_ID}")
        assert response.status_code == 404
        assert "not found" in response.json()["error"]["message"].lower()

    @pytest.mark.asyncio
    async def test_returns_item_when_found(self, no_auth_client: AsyncClient):
        mock_item = _make_mock_vocab_item()
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_item", new=AsyncMock(return_value=mock_item)):
            response = await no_auth_client.get(f"{BASE}/items/{VOCAB_ID}")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_invalid_uuid_returns_422(self, no_auth_client: AsyncClient):
        response = await no_auth_client.get(f"{BASE}/items/not-a-uuid")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_does_not_require_auth(self, no_auth_client: AsyncClient):
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_item", new=AsyncMock(return_value=None)):
            response = await no_auth_client.get(f"{BASE}/items/{VOCAB_ID}")
        assert response.status_code != 401


# ============================================================================
# GET /api/v1/vocabulary/collection  — User vocabulary collection (auth)
# ============================================================================

class TestGetUserCollection:
    """Tests for GET /api/v1/vocabulary/collection."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.get(f"{BASE}/collection")
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_returns_200_with_empty_collection(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_list", new=AsyncMock(return_value=[])):
            response = await client.get(f"{BASE}/collection")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_has_items_and_total(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_list", new=AsyncMock(return_value=[])):
            response = await client.get(f"{BASE}/collection")
        data = response.json()
        assert "items" in data
        assert "total" in data

    @pytest.mark.asyncio
    async def test_total_comes_from_count_query(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_list", new=AsyncMock(return_value=[])), \
             patch("app.crud.vocabulary.vocabulary_crud.count_user_vocabulary", new=AsyncMock(return_value=42)):
            response = await client.get(f"{BASE}/collection")
        assert response.status_code == 200
        assert response.json()["total"] == 42

    @pytest.mark.asyncio
    async def test_invalid_status_returns_400(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_list", new=AsyncMock(return_value=[])):
            response = await client.get(f"{BASE}/collection?status=invalid_status")
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_valid_status_learning_accepted(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_list", new=AsyncMock(return_value=[])):
            response = await client.get(f"{BASE}/collection?status=learning")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_valid_status_mastered_accepted(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_list", new=AsyncMock(return_value=[])):
            response = await client.get(f"{BASE}/collection?status=mastered")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_limit_100_is_accepted(self, auth_client):
        client, _, _, _ = auth_client
        with patch(
            "app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_list",
            new=AsyncMock(return_value=[]),
        ):
            response = await client.get(f"{BASE}/collection?limit=100")
        assert response.status_code == 200
        assert response.json()["limit"] == 100

    @pytest.mark.asyncio
    async def test_limit_above_1000_is_rejected(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.get(f"{BASE}/collection?limit=1001")
        assert response.status_code == 422


# ============================================================================
# POST /api/v1/vocabulary/collection  — Add to collection (auth, query param)
# ============================================================================

class TestAddToCollection:
    """Tests for POST /api/v1/vocabulary/collection?vocabulary_id=<uuid>."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.post(
            f"{BASE}/collection", params={"vocabulary_id": VOCAB_ID}
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_returns_404_when_vocab_not_found(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_item", new=AsyncMock(return_value=None)):
            response = await client.post(
                f"{BASE}/collection", params={"vocabulary_id": VOCAB_ID}
            )
        assert response.status_code == 404
        assert "not found" in response.json()["error"]["message"].lower()

    @pytest.mark.asyncio
    async def test_adds_to_collection_successfully(self, auth_client):
        client, _, _, _ = auth_client
        mock_item = _make_mock_vocab_item()
        mock_user_vocab = _make_mock_user_vocab()
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_item", new=AsyncMock(return_value=mock_item)), \
             patch("app.crud.vocabulary.vocabulary_crud.add_to_collection", new=AsyncMock(return_value=mock_user_vocab)):
            response = await client.post(
                f"{BASE}/collection", params={"vocabulary_id": VOCAB_ID}
            )
        assert response.status_code == 201

    @pytest.mark.asyncio
    async def test_missing_vocabulary_id_returns_422(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.post(f"{BASE}/collection")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_invalid_uuid_returns_422(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.post(
            f"{BASE}/collection", params={"vocabulary_id": "not-a-uuid"}
        )
        assert response.status_code == 422


# ============================================================================
# POST /api/v1/vocabulary/collection/quick-save  — Quick save (auth)
# ============================================================================

class TestQuickSaveToCollection:
    """Tests for POST /api/v1/vocabulary/collection/quick-save."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.post(
            f"{BASE}/collection/quick-save",
            json={"word": "consistency", "source_type": "lexi_chat"},
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_creates_new_vocab_item_when_missing(self, auth_client):
        client, _, _, _ = auth_client
        mock_vocab = _make_mock_vocab_item()
        mock_vocab.word = "consistency"
        mock_user_vocab = _make_mock_user_vocab()

        mock_create = AsyncMock(return_value=mock_vocab)
        looked_up = {
            "definition": "the quality of always behaving in the same way",
            "translation": "sự nhất quán",
            "part_of_speech": "noun",
            "phonetic": "/kənˈsɪstənsi/",
        }
        with patch("app.crud.vocabulary.vocabulary_crud.find_vocabulary_by_word", new=AsyncMock(return_value=None)), \
             patch("app.routes.vocabulary._lookup_word", new=AsyncMock(return_value=looked_up)), \
             patch("app.crud.vocabulary.vocabulary_crud.create_vocabulary_item", new=mock_create), \
             patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary", new=AsyncMock(return_value=None)), \
             patch("app.crud.vocabulary.vocabulary_crud.add_to_collection", new=AsyncMock(return_value=mock_user_vocab)):
            response = await client.post(
                f"{BASE}/collection/quick-save",
                json={
                    "word": "Consistency",
                    "source_type": "news",
                    "source_reference": "article_123",
                },
            )

        assert response.status_code == 201
        data = response.json()
        assert data["created_new_item"] is True
        assert data["already_in_collection"] is False
        assert "user_vocabulary" in data
        assert "vocabulary" in data
        kwargs = mock_create.call_args.kwargs
        assert kwargs["definition"] == looked_up["definition"]
        assert kwargs["translation"] == "sự nhất quán"
        assert kwargs["pronunciation"] == "/kənˈsɪstənsi/"

    @pytest.mark.asyncio
    async def test_fills_placeholder_definition_on_resave(self, auth_client):
        client, _, _, _ = auth_client
        mock_vocab = _make_mock_vocab_item()
        mock_vocab.word = "eating"
        mock_vocab.definition = "A user-saved word: eating"
        mock_user_vocab = _make_mock_user_vocab()
        mock_fill = AsyncMock(return_value=mock_vocab)

        with patch("app.crud.vocabulary.vocabulary_crud.find_vocabulary_by_word", new=AsyncMock(return_value=mock_vocab)), \
             patch("app.routes.vocabulary._lookup_word", new=AsyncMock(return_value={"definition": "taking in food"})), \
             patch("app.crud.vocabulary.vocabulary_crud.fill_placeholder_item", new=mock_fill), \
             patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary", new=AsyncMock(return_value=mock_user_vocab)):
            response = await client.post(
                f"{BASE}/collection/quick-save",
                json={"word": "eating"},
            )

        assert response.status_code == 201
        assert mock_fill.call_args.kwargs["definition"] == "taking in food"

    @pytest.mark.asyncio
    async def test_uses_existing_item_when_already_in_collection(self, auth_client):
        client, _, _, _ = auth_client
        mock_vocab = _make_mock_vocab_item()
        mock_vocab.word = "curiosity"
        mock_user_vocab = _make_mock_user_vocab()

        mock_add = AsyncMock(return_value=mock_user_vocab)
        with patch("app.crud.vocabulary.vocabulary_crud.find_vocabulary_by_word", new=AsyncMock(return_value=mock_vocab)), \
             patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary", new=AsyncMock(return_value=mock_user_vocab)), \
             patch("app.crud.vocabulary.vocabulary_crud.add_to_collection", new=mock_add):
            response = await client.post(
                f"{BASE}/collection/quick-save",
                json={"word": "curiosity", "source_type": "topic_chat"},
            )

        assert response.status_code == 201
        data = response.json()
        assert data["created_new_item"] is False
        assert data["already_in_collection"] is True
        mock_add.assert_not_called()

    @pytest.mark.asyncio
    async def test_rejects_blank_word(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.post(
            f"{BASE}/collection/quick-save",
            json={"word": "   "},
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_review_now_queues_first_save_without_duplicates(
        self, async_client, db_session, auth_headers, test_user
    ):
        test_user.has_seeded_basic_words = True
        await db_session.commit()
        client = async_client
        client.headers.update(auth_headers)

        url = f"{BASE}/collection/quick-save"
        payload = {
            "word": "consistent",
            "source_type": "word_scramble",
            "source_reference": "consistent-word",
            "definition": "Acting in the same way over time",
            "translation": "nhất quán",
            "difficulty_level": "B2",
            "review_now": True,
        }
        first = await client.post(url, json=payload)
        assert first.status_code == 201, first.text
        first_saved = first.json()
        assert first_saved["already_in_collection"] is False
        assert first_saved["review_scheduled"] is True
        assert first_saved["in_review_queue"] is True
        assert first_saved["user_vocabulary"]["is_due"] is True
        assert first_saved["vocabulary"]["difficulty_level"] == "B2"
        queued_id = first_saved["user_vocabulary"]["id"]

        due = await client.get(f"{BASE}/due")
        assert due.status_code == 200, due.text
        assert [word["id"] for word in due.json()["items"]] == [queued_id]

        again = await client.post(url, json=payload)
        assert again.status_code == 201, again.text
        assert again.json()["already_in_collection"] is True
        assert again.json()["review_scheduled"] is False
        assert again.json()["in_review_queue"] is True
        assert again.json()["user_vocabulary"]["id"] == queued_id

        regular_payload = {
            "word": "garden",
            "source_type": "news",
            "definition": "An area for growing plants",
            "translation": "khu vườn",
        }
        regular = await client.post(url, json=regular_payload)
        assert regular.status_code == 201, regular.text
        assert regular.json()["review_scheduled"] is False
        assert regular.json()["in_review_queue"] is False
        assert regular.json()["user_vocabulary"]["is_due"] is False

        due = await client.get(f"{BASE}/due")
        assert due.status_code == 200, due.text
        assert due.json()["total_due"] == 1
        assert [word["id"] for word in due.json()["items"]] == [queued_id]

        # The game can also miss a word already saved for a later review.
        existing = await client.post(
            url,
            json={
                **regular_payload,
                "source_type": "word_scramble",
                "source_reference": "garden-word",
                "review_now": True,
            },
        )
        assert existing.status_code == 201, existing.text
        assert existing.json()["already_in_collection"] is True
        assert existing.json()["in_review_queue"] is True, existing.text
        existing_id = regular.json()["user_vocabulary"]["id"]
        assert existing.json()["user_vocabulary"]["id"] == existing_id

        due = await client.get(f"{BASE}/due")
        assert due.status_code == 200, due.text
        assert due.json()["total_due"] == 2
        assert {word["id"] for word in due.json()["items"]} == {queued_id, existing_id}


# ============================================================================
# GET /api/v1/vocabulary/due  — Due for review (auth)
# ============================================================================


class TestEvaluatePronunciation:
    """Tests for POST /api/v1/vocabulary/pronunciation/evaluate."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.post(
            f"{BASE}/pronunciation/evaluate",
            data={"vocabulary_id": VOCAB_ID},
            files={"audio": ("recording.wav", b"audio-bytes", "audio/wav")},
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_maps_ai_score_to_feedback(self, auth_client):
        client, _, _, _ = auth_client
        mock_item = _make_mock_vocab_item()
        ai_response = {
            "overall_score": 84.5,
            "transcription": "hello",
            "phoneme_scores": {"overall_confidence": 0.91},
            "errors": [],
            "duration_ms": 42.0,
        }

        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_item", new=AsyncMock(return_value=mock_item)), \
             patch("app.routes.vocabulary.AIServiceClient.assess_pronunciation", new=AsyncMock(return_value=ai_response)):
            response = await client.post(
                f"{BASE}/pronunciation/evaluate",
                data={"vocabulary_id": VOCAB_ID},
                files={"audio": ("recording.wav", b"audio-bytes", "audio/wav")},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["score"] == 84.5
        assert data["stars"] == 3
        assert data["feedback_label"] == "Amazing"

    @pytest.mark.asyncio
    async def test_returns_404_when_vocabulary_missing(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_vocabulary_item", new=AsyncMock(return_value=None)):
            response = await client.post(
                f"{BASE}/pronunciation/evaluate",
                data={"vocabulary_id": VOCAB_ID},
                files={"audio": ("recording.wav", b"audio-bytes", "audio/wav")},
            )

        assert response.status_code == 404

class TestGetDueVocabulary:
    """Tests for GET /api/v1/vocabulary/due."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.get(f"{BASE}/due")
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_returns_200_with_no_due_items(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_due_vocabulary", new=AsyncMock(return_value=[])), \
             patch("app.crud.vocabulary.vocabulary_crud.count_due_vocabulary", new=AsyncMock(return_value=0)), \
             patch("app.crud.vocabulary.vocabulary_crud.count_reviewed_on", new=AsyncMock(return_value=0)):
            response = await client.get(f"{BASE}/due")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_has_required_fields(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_due_vocabulary", new=AsyncMock(return_value=[])), \
             patch("app.crud.vocabulary.vocabulary_crud.count_due_vocabulary", new=AsyncMock(return_value=0)), \
             patch("app.crud.vocabulary.vocabulary_crud.count_reviewed_on", new=AsyncMock(return_value=0)):
            response = await client.get(f"{BASE}/due")
        data = response.json()
        assert "items" in data
        assert "total_due" in data
        assert "daily_target" in data
        assert "progress_percentage" in data

    @pytest.mark.asyncio
    async def test_limit_param_accepted(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_due_vocabulary", new=AsyncMock(return_value=[])), \
             patch("app.crud.vocabulary.vocabulary_crud.count_due_vocabulary", new=AsyncMock(return_value=0)), \
             patch("app.crud.vocabulary.vocabulary_crud.count_reviewed_on", new=AsyncMock(return_value=0)):
            response = await client.get(f"{BASE}/due?limit=10")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_limit_max_is_50(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.get(f"{BASE}/due?limit=51")
        assert response.status_code == 422


# ============================================================================
# POST /api/v1/vocabulary/review/{id}  — Submit review (auth)
# ============================================================================

def _DUE():
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone.utc) - timedelta(minutes=1)


class TestSubmitReview:
    """Tests for POST /api/v1/vocabulary/review/{user_vocabulary_id}."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.post(
            f"{BASE}/review/{USER_VOCAB_ID}", json={"quality": 4, "time_spent_ms": 2000}
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_returns_404_when_not_found(self, auth_client):
        client, mock_session, mock_result, _ = auth_client
        mock_result.scalar_one_or_none.return_value = None
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary", new=AsyncMock(return_value=None)):
            response = await client.post(
                f"{BASE}/review/{USER_VOCAB_ID}",
                json={"quality": 4, "time_spent_ms": 2000},
            )
        assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_returns_403_when_wrong_user(self, auth_client):
        client, mock_session, mock_result, mock_user = auth_client
        mock_user_vocab = _make_mock_user_vocab()
        mock_user_vocab.user_id = "00000000-0000-0000-0000-999999999999"  # different user
        mock_result.scalar_one_or_none.return_value = mock_user_vocab
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary", new=AsyncMock(return_value=None)):
            response = await client.post(
                f"{BASE}/review/{USER_VOCAB_ID}",
                json={"quality": 4, "time_spent_ms": 2000},
            )
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test_submits_review_successfully(self, async_client, auth_headers, db_session, test_user, test_vocabulary):
        from sqlalchemy import select
        from app.models.games import XPTransaction
        from app.models.vocabulary import UserVocabulary
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id, next_review_date=_DUE())
        db_session.add(word)
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/review/{word.id}", headers=auth_headers,
            json={"quality": 4, "time_spent_ms": 2000, "review_id": str(uuid.uuid4())},
        )
        assert response.status_code == 200, response.text
        await db_session.refresh(word)
        assert word.total_reviews == 1
        paid = (await db_session.scalars(select(XPTransaction).where(XPTransaction.user_id == test_user.id))).one()
        assert paid.amount == response.json()['xp_awarded'] == 10

    @pytest.mark.asyncio
    async def test_one_card_pays_once_a_day(self, async_client, auth_headers, db_session, test_user, test_vocabulary):
        from app.models.vocabulary import UserVocabulary
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id, next_review_date=_DUE())
        db_session.add(word)
        await db_session.commit()
        paid = []
        for _ in range(3):
            response = await async_client.post(
                f"{BASE}/review/{word.id}", headers=auth_headers,
                json={"quality": 5, "time_spent_ms": 2000},
            )
            assert response.status_code == 200, response.text
            paid.append(response.json()["xp_awarded"])
        assert paid[0] > 0 and paid[1:] == [0, 0]
        await db_session.refresh(word)
        assert word.total_reviews == 3 and word.total_xp_earned == paid[0]

    @pytest.mark.asyncio
    async def test_review_xp_is_not_cut_by_a_daily_cap(self, async_client, auth_headers, db_session, test_user, test_vocabulary):
        from app.models.games import XPTransaction
        from app.models.vocabulary import UserVocabulary
        db_session.add(XPTransaction(
            user_id=test_user.id, amount=496, base_amount=496,
            source="news", source_id="earlier", counts_toward_daily_cap=True,
        ))
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id, next_review_date=_DUE())
        db_session.add(word)
        await db_session.commit()
        response = await async_client.post(
            f"{BASE}/review/{word.id}", headers=auth_headers, json={"quality": 5, "time_spent_ms": 2000},
        )
        assert response.json()["xp_awarded"] > 4

    @pytest.mark.asyncio
    @pytest.mark.asyncio
    async def test_a_card_not_yet_due_pays_nothing(self, async_client, auth_headers, db_session, test_user, test_vocabulary):
        from datetime import datetime, timedelta, timezone
        from app.models.vocabulary import UserVocabulary
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id,
                              next_review_date=datetime.now(timezone.utc) + timedelta(days=2))
        db_session.add(word)
        await db_session.commit()
        response = await async_client.post(f"{BASE}/review/{word.id}", headers=auth_headers,
                                           json={"quality": 5, "time_spent_ms": 2000})
        assert response.status_code == 200, response.text
        assert response.json()["xp_awarded"] == 0

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("hours_ago", "paid"), [(21, 10), (2, 0)])
    async def test_a_due_card_pays_once_a_day_has_passed(
        self, async_client, auth_headers, db_session, test_user, test_vocabulary, hours_ago, paid
    ):
        # Re-saving makes a card due at once; the gap is what keeps that unpaid.
        from datetime import datetime, timedelta, timezone
        from app.models.vocabulary import UserVocabulary, VocabularyReview
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id, next_review_date=_DUE())
        db_session.add(word)
        await db_session.flush()
        db_session.add(VocabularyReview(
            user_vocabulary_id=word.id, quality=4,
            reviewed_at=datetime.now(timezone.utc) - timedelta(hours=hours_ago),
        ))
        await db_session.commit()
        response = await async_client.post(f"{BASE}/review/{word.id}", headers=auth_headers,
                                           json={"quality": 0, "time_spent_ms": 2000})
        assert response.json()["xp_awarded"] == paid

    @pytest.mark.asyncio
    async def test_the_self_grade_does_not_set_the_xp(self, async_client, auth_headers, db_session, test_user, test_vocabulary):
        from app.models.vocabulary import UserVocabulary
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id, next_review_date=_DUE())
        db_session.add(word)
        await db_session.commit()
        response = await async_client.post(f"{BASE}/review/{word.id}", headers=auth_headers,
                                           json={"quality": 0, "time_spent_ms": 2000})
        assert response.json()["xp_awarded"] == 10

    @pytest.mark.asyncio
    async def test_a_placeholder_word_pays_nothing(self, async_client, auth_headers, db_session, test_user, test_vocabulary):
        from app.crud.vocabulary import USER_SAVED_PLACEHOLDER
        from app.models.vocabulary import UserVocabulary
        test_vocabulary.definition = f"{USER_SAVED_PLACEHOLDER} zzqx"
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id, next_review_date=_DUE())
        db_session.add(word)
        await db_session.commit()
        response = await async_client.post(f"{BASE}/review/{word.id}", headers=auth_headers,
                                           json={"quality": 5, "time_spent_ms": 2000})
        assert response.json()["xp_awarded"] == 0

    @pytest.mark.asyncio
    async def test_only_30_new_cards_a_day_pay(self, async_client, auth_headers, db_session, test_user, test_vocabulary):
        from app.models.games import XPTransaction
        from app.models.vocabulary import UserVocabulary
        for i in range(30):
            db_session.add(XPTransaction(
                user_id=test_user.id, amount=10, base_amount=10, source="vocab_review",
                source_id=f"earlier-{i}", source_detail="vocabulary_first_review",
            ))
        word = UserVocabulary(user_id=test_user.id, vocabulary_id=test_vocabulary.id, next_review_date=_DUE())
        db_session.add(word)
        await db_session.commit()
        response = await async_client.post(f"{BASE}/review/{word.id}", headers=auth_headers,
                                           json={"quality": 5, "time_spent_ms": 2000})
        assert response.status_code == 200, response.text
        assert response.json()["xp_awarded"] == 0

    async def test_missing_quality_returns_422(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.post(
            f"{BASE}/review/{USER_VOCAB_ID}", json={"time_spent_ms": 2000}
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_invalid_uuid_returns_422(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.post(
            f"{BASE}/review/not-a-uuid", json={"quality": 3, "time_spent_ms": 1000}
        )
        assert response.status_code == 422


# ============================================================================
# GET /api/v1/vocabulary/stats  — Vocabulary stats (auth)
# ============================================================================

class TestGetVocabularyStats:
    """Tests for GET /api/v1/vocabulary/stats."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.get(f"{BASE}/stats")
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_returns_200(self, auth_client):
        client, _, _, _ = auth_client
        mock_stats = {
            "total": 10,
            "learning": 5,
            "reviewing": 3,
            "mastered": 2,
            "due_for_review": 1,
            "total_xp": 50,
            "best_streak": 7,
        }
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_stats", new=AsyncMock(return_value=mock_stats)):
            response = await client.get(f"{BASE}/stats")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_has_total_words(self, auth_client):
        client, _, _, _ = auth_client
        mock_stats = {
            "total": 10,
            "learning": 5,
            "reviewing": 3,
            "mastered": 2,
            "due_for_review": 1,
            "total_xp": 50,
            "best_streak": 7,
        }
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_vocabulary_stats", new=AsyncMock(return_value=mock_stats)):
            response = await client.get(f"{BASE}/stats")
        data = response.json()
        assert "total" in data


# ============================================================================
# POST /api/v1/vocabulary/decks  — Create deck (auth, query params)
# ============================================================================

class TestCreateDeck:
    """Tests for POST /api/v1/vocabulary/decks?name=<name>."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.post(
            f"{BASE}/decks", params={"name": "Travel Phrases"}
        )
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_missing_name_returns_422(self, auth_client):
        client, _, _, _ = auth_client
        response = await client.post(f"{BASE}/decks")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_creates_deck_successfully(self, auth_client):
        client, _, _, _ = auth_client
        mock_deck = MagicMock()
        mock_deck.id = uuid.UUID("00000000-0000-0000-0000-000000000070")
        mock_deck.name = "Travel Phrases"
        mock_deck.description = "Words for travel"
        mock_deck.color = "#2196F3"
        mock_deck.created_at = datetime.now(UTC)
        mock_deck.user_id = "00000000-0000-0000-0000-000000000001"
        mock_deck.word_count = 0
        with patch("app.crud.vocabulary.vocabulary_crud.create_deck", new=AsyncMock(return_value=mock_deck)):
            response = await client.post(
                f"{BASE}/decks",
                params={"name": "Travel Phrases", "description": "Words for travel"},
            )
        assert response.status_code == 201

    @pytest.mark.asyncio
    async def test_name_max_length_100(self, auth_client):
        """Name exceeding 100 chars fails validation."""
        client, _, _, _ = auth_client
        long_name = "A" * 101
        response = await client.post(f"{BASE}/decks", params={"name": long_name})
        assert response.status_code == 422


# ============================================================================
# GET /api/v1/vocabulary/decks  — List decks (auth)
# ============================================================================

class TestGetUserDecks:
    """Tests for GET /api/v1/vocabulary/decks."""

    @pytest.mark.asyncio
    async def test_requires_auth(self, no_auth_client: AsyncClient):
        response = await no_auth_client.get(f"{BASE}/decks")
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_returns_200_with_empty_list(self, auth_client):
        client, _, _, _ = auth_client
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_decks", new=AsyncMock(return_value=[])):
            response = await client.get(f"{BASE}/decks")
        assert response.status_code == 200
        assert response.json() == []

    @pytest.mark.asyncio
    async def test_returns_user_decks(self, auth_client):
        client, _, _, _ = auth_client
        mock_deck = MagicMock()
        mock_deck.id = uuid.UUID("00000000-0000-0000-0000-000000000070")
        mock_deck.name = "Travel Phrases"
        mock_deck.description = "Words for travel"
        mock_deck.color = "#2196F3"
        mock_deck.created_at = datetime.now(UTC)
        mock_deck.user_id = "00000000-0000-0000-0000-000000000001"
        mock_deck.word_count = 5
        with patch("app.crud.vocabulary.vocabulary_crud.get_user_decks", new=AsyncMock(return_value=[mock_deck])):
            response = await client.get(f"{BASE}/decks")
        assert response.status_code == 200


@pytest.mark.parametrize(("tags", "expected"), [
    (None, None),
    ("Travel", ["travel"]),
    ([" Travel ", "travel", "business"], ["travel", "business"]),
    ({"source": "anki_5000", "topic": ["daily_life", {"tags": ["Travel"]}]}, ["anki_5000", "daily", "travel"]),
    ({"unsupported": "private"}, []),
    ([None, 42, True, {}, " "], []),
])
def test_response_normalizes_legacy_tags_in_nested_vocabulary(tags, expected):
    from app.schemas.vocabulary import UserVocabularyWithItem

    saved = _make_mock_user_vocab()
    saved.vocabulary = _make_mock_vocab_item()
    saved.vocabulary.tags = tags
    assert UserVocabularyWithItem.model_validate(saved).vocabulary.tags == expected


class TestGetWordOfDay:
    """GET /vocabulary/word-of-day — public, no auth.

    Regression coverage for a real production 500: build_cache_key(prefix,
    **params) was called with a positional date arg instead of a keyword,
    raising TypeError before the DB was ever touched. No test exercised
    this route at all, so it shipped and only surfaced live.
    """

    @pytest.fixture
    async def word_of_day_client(self):
        from app.main import app
        from app.core.database import get_db

        count_result = MagicMock()
        count_result.one.return_value = (1, 123)
        item_result = MagicMock()
        item_result.scalar_one_or_none.return_value = _make_mock_vocab_item()

        mock_session = MagicMock()
        mock_session.scalars = AsyncMock(return_value=[])
        mock_session.execute = AsyncMock(side_effect=[count_result, item_result])

        async def mock_get_db():
            yield mock_session

        app.dependency_overrides[get_db] = mock_get_db
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
        app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_returns_a_word(self, word_of_day_client):
        response = await word_of_day_client.get(f"{BASE}/word-of-day")
        assert response.status_code == 200
        assert response.json()["word"] == "hello"

    @pytest.mark.asyncio
    async def test_cached_revision_supplies_size_for_daily_lookup(self):
        from app.routes import vocabulary
        from app.services import word_of_day

        snapshot = MagicMock()
        snapshot.one.return_value = (5, 123)
        result = MagicMock()
        result.scalar_one_or_none.return_value = _make_mock_vocab_item()
        db = MagicMock()
        db.execute = AsyncMock(side_effect=[snapshot, result])
        cache = {}

        async def put(key, value, ttl):
            cache[key] = value

        with patch.object(word_of_day, "get_cached", AsyncMock(side_effect=cache.get)), \
             patch.object(word_of_day, "set_cached", put):
            assert await vocabulary._revision(db) == "5-123"
            first = await word_of_day.word_of_the_day(db)
            assert first.word == "hello"
            assert await word_of_day.word_of_the_day(db) == first
            assert db.execute.await_count == 2

    @pytest.mark.asyncio
    async def test_404_when_no_vocabulary_exists(self):
        from app.main import app
        from app.core.database import get_db

        count_result = MagicMock()
        count_result.one.return_value = (0, None)
        mock_session = MagicMock()
        mock_session.scalars = AsyncMock(return_value=[])
        mock_session.execute = AsyncMock(return_value=count_result)

        async def mock_get_db():
            yield mock_session

        app.dependency_overrides[get_db] = mock_get_db
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(f"{BASE}/word-of-day")
        app.dependency_overrides.clear()
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_quick_save_lookup_timeout_returns_empty_data():
    from app.routes.vocabulary import _lookup_word

    with patch("app.routes.youtube._fetch_word_data", new=AsyncMock(side_effect=TimeoutError)):
        assert await _lookup_word("apple") == {}
