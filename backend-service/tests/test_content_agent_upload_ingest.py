"""The upload batch the backend sends must satisfy ai-service's direct-ingestion rule."""

import json
import uuid

import httpx
import pytest

from app.services import content_agent_client
from app.services.content_agent_client import ContentAgentClient
from app.tasks.content_agent import _public_error_message


@pytest.fixture
def captured(monkeypatch):
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(202, json={"accepted_records": 1, "stored_records": 1})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        content_agent_client.httpx, "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(content_agent_client.settings, "CONTENT_AGENT_SERVICE_TOKEN", "t" * 32)
    return sent


async def test_an_upload_batch_names_itself_admin_upload(captured):
    records = [{"record_id": "admin_upload:2:apple", "source_name": "admin_upload", "word": "apple"}]
    await ContentAgentClient().ingest_records(uuid.uuid4(), records)

    body = json.loads(captured[0].content)
    # Mirrors ai-service ContentAgentService.ingest_records: both the batch and every
    # record must be "admin_upload", or the batch is refused with 422.
    assert body["source_name"] == "admin_upload"
    assert {r["source_name"] for r in body["records"]} == {"admin_upload"}


def _status_error(status: int, payload) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://ai-service/internal/content-agent/jobs/x/records")
    response = httpx.Response(status, json=payload, request=request)
    return httpx.HTTPStatusError("failed", request=request, response=response)


def test_an_input_refusal_tells_the_admin_why():
    message = _public_error_message(_status_error(422, {"detail": "only admin_upload may use direct ingestion"}))
    assert message.endswith(": only admin_upload may use direct ingestion")


@pytest.mark.parametrize("status, payload", [(500, {"detail": "Traceback ..."}), (422, {"detail": [{"loc": ["x"]}]}), (422, ["x"])])
def test_server_errors_and_odd_bodies_stay_generic(status, payload):
    assert _public_error_message(_status_error(status, payload)) == (
        f"AI content service request failed with status {status}"
    )
