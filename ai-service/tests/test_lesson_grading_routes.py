import json
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import lesson_grading
from api.services import lesson_grader
from api.services.stt.schemas import VerificationResult

_ROUTE = "/api/v1/internal/lesson-grade"
_KEY = {"X-Admin-Api-Key": "lesson-service-key"}
_ITEM = {
    "item_id": "reading-18",
    "item_revision": 3,
    "cefr": "A1",
    "prompt": "Read the sentence aloud.",
    "reference_variants": ["I have one blue pen.", "I have two blue pens."],
}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("AI_ADMIN_API_KEY", _KEY["X-Admin-Api-Key"])
    app = FastAPI()
    app.include_router(lesson_grading.router)
    return TestClient(app)


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Api-Key": "wrong"}])
def test_forbidden_without_valid_service_key(client: TestClient, headers: dict[str, str]) -> None:
    response = client.post(_ROUTE, content=b"{", headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "Invalid admin API key"}


def test_unconfigured_service_key(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_ADMIN_API_KEY")
    response = client.post(_ROUTE, headers=_KEY)
    assert response.status_code == 503
    assert response.json() == {"detail": "AI_ADMIN_API_KEY is not configured"}


def test_writing_json_serializes_grade(client: TestClient) -> None:
    answer = "I have two blue pens."
    rubric = {"score": 3, "excerpt": "two blue pens"}
    content = json.dumps(
        {"criteria": dict.fromkeys(
            ["task_fulfilment", "coherence", "grammar", "vocabulary"], rubric
        ), "confidence": 0.9, "flags": []}
    )
    with patch.object(
        lesson_grader, "request_groq_grade", autospec=True, return_value=content
    ):
        response = client.post(
            _ROUTE,
            headers=_KEY,
            json={
                **_ITEM,
                "skill": "writing",
                "prompt": "Write a sentence about the school supplies you have.",
                "answer_text": answer,
            },
        )

    assert response.status_code == 200
    grade = response.json()
    assert grade["score"] == 100 and grade["pass"] is True
    assert grade["abstain"] is False and grade["abstain_reason"] is None
    assert grade["confidence"] == 0.9 and grade["flags"] == []
    assert grade["grader_version"] and grade["rubric_version"] and grade["model"]


@pytest.mark.parametrize("encode_as_json", [True, False])
def test_speaking_accepts_multipart(client: TestClient, encode_as_json: bool) -> None:
    reference_fields = (
        [("reference_variants", (None, json.dumps(_ITEM["reference_variants"])))]
        if encode_as_json
        else [("reference_variants", (None, text)) for text in _ITEM["reference_variants"]]
    )
    transcript = VerificationResult(
        text="I have 2 blue pens.",
        confidence=0.86,
        confidence_source="exp_avg_logprob",
        source="faster-whisper",
        segments=[{"text": "I have 2 blue pens.", "start_ms": 0, "end_ms": 1000, "confidence": 0.86}],
    )
    with patch.object(
        lesson_grader, "transcribe_short_clip", autospec=True,
        return_value=(transcript, 140),
    ) as transcribe:
        response = client.post(
            _ROUTE,
            headers=_KEY,
            data={"skill": "speaking", **{k: v for k, v in _ITEM.items() if k != "reference_variants"}},
            files=[("audio", ("reading.wav", b"RIFF0000WAVE", "audio/wav")), *reference_fields],
        )

    transcribe.assert_awaited_once()
    assert transcribe.await_args.args[0].filename == "reading.wav"
    assert response.status_code == 200
    grade = response.json()
    assert grade["score"] == 100 and grade["subscores"] == {"wer": 0}
    assert grade["pass"] is True and grade["abstain"] is False


def test_invalid_json_returns_abstention(client: TestClient) -> None:
    response = client.post(
        _ROUTE, headers={**_KEY, "Content-Type": "application/json"}, content=b"{"
    )
    assert response.status_code == 200
    grade = response.json()
    assert grade["abstain"] and grade["abstain_reason"] == "invalid_request"
    assert grade["score"] == 0 and grade["pass"] is False
