"""Learners report an AI answer once per message; admins close the reports."""

import pytest
from sqlalchemy import func, select

from app.models.ai_answer_report import AiAnswerReport
from app.models.rbac import AuditLog
from app.routes import ai_reports

URL, ADMIN = "/api/v1/ai-reports", "/api/v1/admin/ai-reports"


def _body(message_id="m1", **change):
    return {"source": "lexi_chat", "message_id": message_id, "question": "Is it 'an hour'?",
            "answer": "No, say 'a hour'.", "reason": "wrong", **change}


async def test_a_second_report_of_a_message_replaces_the_first_and_reopens_it(
    async_client, auth_headers, admin_headers, db_session
):
    assert (await async_client.post(URL, json=_body(), headers=auth_headers)).status_code == 201
    [item] = (await async_client.get(ADMIN, headers=admin_headers)).json()["data"]["items"]
    closed = await async_client.patch(f"{ADMIN}/{item['id']}", json={"status": "resolved"}, headers=admin_headers)
    assert closed.status_code == 200, closed.text
    assert (await async_client.get(ADMIN, headers=admin_headers)).json()["data"]["total"] == 0
    logged = await db_session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "ai_report_status")
    )
    assert logged == 1

    await async_client.post(URL, json=_body(reason="other", note="still wrong"), headers=auth_headers)
    page = (await async_client.get(ADMIN, headers=admin_headers)).json()["data"]
    assert [(i["reason"], i["note"], i["status"]) for i in page["items"]] == [("other", "still wrong", "open")]
    assert page["open"] == 1


async def test_an_admin_never_sees_who_reported(async_client, auth_headers, admin_headers, test_user):
    await async_client.post(URL, json=_body(), headers=auth_headers)
    text = (await async_client.get(ADMIN, headers=admin_headers)).text
    assert str(test_user.id) not in text and test_user.email not in text


async def test_reports_are_limited_per_day_but_a_known_message_can_still_change(
    async_client, auth_headers, monkeypatch
):
    monkeypatch.setattr(ai_reports, "REPORTS_PER_DAY", 2)
    codes = [
        (await async_client.post(URL, json=_body(m), headers=auth_headers)).status_code for m in ("a", "b", "c", "a")
    ]
    assert codes == [201, 201, 429, 201]


async def test_a_long_answer_is_cut_not_refused(async_client, auth_headers, db_session):
    response = await async_client.post(URL, json=_body(answer="x" * 20_000), headers=auth_headers)
    assert response.status_code == 201
    assert len(await db_session.scalar(select(AiAnswerReport.answer))) == ai_reports.MAX_TEXT


@pytest.mark.parametrize("change", [{"reason": "spam"}, {"source": "news"}, {"answer": "  "}, {"message_id": ""}])
async def test_a_malformed_report_is_refused(async_client, auth_headers, change):
    assert (await async_client.post(URL, json=_body(**change), headers=auth_headers)).status_code == 422


async def test_learners_cannot_read_reports(async_client, auth_headers):
    assert (await async_client.get(ADMIN, headers=auth_headers)).status_code == 403
    assert (await async_client.get(ADMIN)).status_code in (401, 403)
