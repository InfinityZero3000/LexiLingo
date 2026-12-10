"""Admin-reviewed prerequisite_of edges: rules, routes, the internal feed and the migration."""
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.clients import ai_service_client
from app.core.config import settings
from app.core.permissions import PERMISSION_CATALOG
from app.models.kg_prerequisite import KgPrerequisiteEdge
from app.models.rbac import Permission
from app.services.kg_prerequisites import approved_version, find_cycle

BASE = "/api/v1/admin/kg/prerequisites"
A, B, C, D = "concept:grammar.a", "concept:grammar.b", "concept:grammar.c", "concept:grammar.d"
CONCEPTS = {
    A: {"id": A, "title": "Alpha", "level": "A1"},
    B: {"id": B, "title": "Beta", "level": "A2"},
    C: {"id": C, "title": "Gamma", "level": "B1"},
    D: {"id": D, "title": "Delta", "level": "B2"},
}
GOOD = "A has to be mastered first because B reuses it."


class FakeKg:
    def __init__(self):
        self.file_edges = [{"prerequisite_id": A, "dependent_id": B}]
        self.cards = [B, C]
        self.known = dict(CONCEPTS)
        self.down = False

    async def concepts(self, ids=None, q=None, limit=20):
        if self.down:
            return None
        if ids:
            return [self.known[i] for i in ids if i in self.known]
        return [c for c in self.known.values() if not q or q.lower() in c["title"].lower()][:limit]

    async def file_prerequisites(self):
        return None if self.down else self.file_edges

    async def card_concepts(self):
        return None if self.down else self.cards


@pytest.fixture
def kg():
    fake = FakeKg()
    with patch.object(ai_service_client, "kg_concepts", autospec=True, side_effect=fake.concepts), patch.object(
        ai_service_client, "kg_file_prerequisites", autospec=True, side_effect=fake.file_prerequisites
    ), patch.object(ai_service_client, "kg_card_concepts", autospec=True, side_effect=fake.card_concepts):
        yield fake


async def _propose(client, headers, pre, dep, rationale=GOOD):
    return await client.post(BASE, headers=headers, json={"prerequisite_id": pre, "dependent_id": dep, "rationale": rationale})


def _reason(response):
    return response.json()["error"]["details"]["reason"]


# -- pure rules ---------------------------------------------------------------

def test_find_cycle_reports_the_loop_path():
    assert find_cycle([(A, B), (B, C)], (C, A)) == [A, B, C, A]
    assert find_cycle([(A, B)], (A, C)) is None
    assert find_cycle([(A, B)], (B, A)) == [A, B, A]


def test_version_changes_exactly_when_the_set_changes():
    assert approved_version([(A, B), (B, C)]) == approved_version([(B, C), (A, B), (A, B)])
    assert approved_version([(A, B)]) != approved_version([(A, B), (B, C)])
    assert approved_version([]) == approved_version([])


def test_catalog_and_client_surface():
    assert PERMISSION_CATALOG["knowledge_graph"] == ["read", "create", "update"]


# -- propose ------------------------------------------------------------------

async def test_propose_happy_path_lists_with_titles_and_names(async_client, admin_headers, kg):
    response = await _propose(async_client, admin_headers, B, C)
    assert response.status_code == 201
    edge = response.json()["data"]
    assert edge["status"] == "proposed"
    assert (edge["prerequisite_title"], edge["dependent_level"]) == ("Beta", "B1")
    assert edge["proposed_by_name"] == "Admin User"
    listing = (await async_client.get(BASE, headers=admin_headers)).json()["data"]
    assert listing["total"] == 1 and listing["counts"] == {"proposed": 1, "approved": 0, "rejected": 0, "retired": 0}
    assert (await async_client.get(BASE, params={"status": "approved"}, headers=admin_headers)).json()["data"]["items"] == []
    assert (await async_client.get(BASE, params={"q": "grammar.c"}, headers=admin_headers)).json()["data"]["total"] == 1


@pytest.mark.parametrize(
    ("pre", "dep", "rationale", "code", "reason"),
    [
        (A, A, GOOD, 422, "self_loop"),
        (A, C, "too short", 422, "rationale_too_short"),
        (A, "concept:nope", GOOD, 422, "unknown_concept"),
        (A, B, GOOD, 422, "duplicate"),
        (B, A, GOOD, 422, "cycle"),
    ],
)
async def test_propose_refusals(async_client, admin_headers, kg, pre, dep, rationale, code, reason):
    response = await _propose(async_client, admin_headers, pre, dep, rationale)
    assert (response.status_code, _reason(response)) == (code, reason)


async def test_cycle_refusal_carries_the_path_over_file_and_approved_edges(async_client, admin_headers, kg):
    edge = (await _propose(async_client, admin_headers, B, C)).json()["data"]
    assert (await async_client.post(f"{BASE}/{edge['id']}/approve", headers=admin_headers, json={})).status_code == 200
    response = await _propose(async_client, admin_headers, C, A)
    assert _reason(response) == "cycle"
    assert response.json()["error"]["details"]["path"] == [A, B, C, A]


async def test_unreachable_ai_service_refuses_instead_of_accepting_unvalidated(async_client, admin_headers, kg):
    kg.down = True
    response = await _propose(async_client, admin_headers, B, C)
    assert (response.status_code, _reason(response)) == (503, "kg_unavailable")
    assert (await async_client.get(f"{BASE}/coverage", headers=admin_headers)).status_code == 503
    assert (await async_client.get(f"{BASE}/file-edges", headers=admin_headers)).status_code == 503
    assert (await async_client.get(f"{BASE}/concepts", headers=admin_headers)).status_code == 503
    listing = await async_client.get(BASE, headers=admin_headers)
    assert listing.status_code == 200


async def test_proposing_twice_is_a_duplicate_but_a_rejected_pair_reopens(async_client, admin_headers, kg, db_session):
    edge = (await _propose(async_client, admin_headers, B, C)).json()["data"]
    assert _reason(await _propose(async_client, admin_headers, B, C)) == "duplicate"
    rejected = await async_client.post(f"{BASE}/{edge['id']}/reject", headers=admin_headers, json={"review_note": "not convinced"})
    assert rejected.json()["data"]["status"] == "rejected"
    reopened = await _propose(async_client, admin_headers, B, C, "New reasoning: C builds directly on B.")
    assert reopened.status_code == 201
    assert reopened.json()["data"]["id"] == edge["id"]
    assert reopened.json()["data"]["status"] == "proposed"
    assert reopened.json()["data"]["review_note"] is None
    rows = (await db_session.execute(select(KgPrerequisiteEdge))).scalars().all()
    assert len(rows) == 1


async def test_a_concurrent_proposal_of_the_same_pair_is_a_duplicate_not_a_500(async_client, admin_headers, kg):
    from app.core.database import get_db
    from app.main import app
    from app.routes import admin_kg_prerequisites as routes

    real_validate = routes._validate_edge

    async def other_admin_wins(db, prerequisite, dependent, exclude=None):
        await real_validate(db, prerequisite, dependent, exclude)
        async for other in app.dependency_overrides.get(get_db, get_db)():
            other.add(KgPrerequisiteEdge(prerequisite_id=prerequisite, dependent_id=dependent, rationale=GOOD, status="proposed"))
            await other.commit()
            break

    with patch.object(routes, "_validate_edge", autospec=True, side_effect=other_admin_wins):
        response = await _propose(async_client, admin_headers, B, C)

    assert response.status_code == 422
    assert _reason(response) == "duplicate"


# -- transitions --------------------------------------------------------------

async def test_approve_reject_retire_record_the_reviewer(async_client, admin_headers, kg):
    first = (await _propose(async_client, admin_headers, B, C)).json()["data"]
    second = (await _propose(async_client, admin_headers, C, D)).json()["data"]
    approved = (await async_client.post(f"{BASE}/{first['id']}/approve", headers=admin_headers, json={"review_note": "ok"})).json()["data"]
    assert (approved["status"], approved["reviewed_by_name"], approved["review_note"]) == ("approved", "Admin User", "ok")
    assert approved["reviewed_at"]
    retired = (await async_client.post(f"{BASE}/{first['id']}/retire", headers=admin_headers, json={"review_note": "no longer true"})).json()["data"]
    assert retired["status"] == "retired"
    rejected = (await async_client.post(f"{BASE}/{second['id']}/reject", headers=admin_headers, json={"review_note": "too vague to teach"})).json()["data"]
    assert rejected["status"] == "rejected"
    counts = (await async_client.get(BASE, headers=admin_headers)).json()["data"]["counts"]
    assert counts == {"proposed": 0, "approved": 0, "rejected": 1, "retired": 1}


async def test_invalid_transitions_and_required_notes(async_client, admin_headers, kg):
    edge = (await _propose(async_client, admin_headers, B, C)).json()["data"]
    url = f"{BASE}/{edge['id']}"
    retire = await async_client.post(f"{url}/retire", headers=admin_headers, json={"review_note": "long enough note"})
    assert (retire.status_code, _reason(retire)) == (409, "invalid_transition")
    short = await async_client.post(f"{url}/reject", headers=admin_headers, json={"review_note": "no"})
    assert (short.status_code, _reason(short)) == (422, "note_too_short")
    assert (await async_client.post(f"{url}/approve", headers=admin_headers)).status_code == 200
    again = await async_client.post(f"{url}/approve", headers=admin_headers, json={})
    assert (again.status_code, _reason(again)) == (409, "invalid_transition")
    reject = await async_client.post(f"{url}/reject", headers=admin_headers, json={"review_note": "long enough note"})
    assert _reason(reject) == "invalid_transition"
    missing = await async_client.post(f"{BASE}/00000000-0000-0000-0000-000000000000/approve", headers=admin_headers, json={})
    assert missing.status_code == 404


async def test_approve_rechecks_the_cycle_against_the_current_approved_set(async_client, admin_headers, kg):
    forward = (await _propose(async_client, admin_headers, B, C)).json()["data"]
    backward = (await _propose(async_client, admin_headers, C, B)).json()["data"]
    assert (await async_client.post(f"{BASE}/{forward['id']}/approve", headers=admin_headers, json={})).status_code == 200
    blocked = await async_client.post(f"{BASE}/{backward['id']}/approve", headers=admin_headers, json={})
    assert (blocked.status_code, _reason(blocked)) == (422, "cycle")
    assert blocked.json()["error"]["details"]["path"] == [B, C, B]


async def test_approve_rechecks_that_the_concept_still_exists(async_client, admin_headers, kg):
    edge = (await _propose(async_client, admin_headers, B, C)).json()["data"]
    del kg.known[C]
    response = await async_client.post(f"{BASE}/{edge['id']}/approve", headers=admin_headers, json={})
    assert _reason(response) == "unknown_concept"



# -- read-only lookups --------------------------------------------------------

async def test_file_edges_concepts_and_coverage(async_client, admin_headers, kg):
    edge = (await _propose(async_client, admin_headers, A, C)).json()["data"]
    await async_client.post(f"{BASE}/{edge['id']}/approve", headers=admin_headers, json={})
    file_edges = (await async_client.get(f"{BASE}/file-edges", headers=admin_headers)).json()["data"]["items"]
    assert [(e["prerequisite_id"], e["dependent_id"], e["status"], e["dependent_title"]) for e in file_edges] == [(A, B, "file", "Beta")]
    found = (await async_client.get(f"{BASE}/concepts", params={"q": "gam"}, headers=admin_headers)).json()["data"]
    assert [c["id"] for c in found] == [C]
    coverage = (await async_client.get(f"{BASE}/coverage", headers=admin_headers)).json()["data"]
    assert coverage == [
        {"id": B, "title": "Beta", "prerequisites_file": 1, "prerequisites_approved": 0},
        {"id": C, "title": "Gamma", "prerequisites_file": 0, "prerequisites_approved": 1},
    ]


async def test_list_survives_an_unreachable_ai_service_with_null_titles(async_client, admin_headers, kg):
    await _propose(async_client, admin_headers, B, C)
    kg.down = True
    items = (await async_client.get(BASE, headers=admin_headers)).json()["data"]["items"]
    assert items[0]["prerequisite_title"] is None and items[0]["dependent_level"] is None


async def test_non_admins_are_refused(async_client, auth_headers, kg):
    assert (await async_client.get(BASE, headers=auth_headers)).status_code in (401, 403)
    assert (await async_client.get(BASE)).status_code in (401, 403)


# -- internal feed ------------------------------------------------------------

SERVICE = {"X-LexiLingo-Service-Token": "s" * 32, "X-LexiLingo-Audience": "lexilingo-backend"}


@pytest.fixture
def service_auth(monkeypatch):
    monkeypatch.setattr(settings, "LEARNER_STATE_ENABLED", True)
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_TOKEN", "s" * 32)
    monkeypatch.setattr(settings, "LEARNER_STATE_INTERNAL_AUDIENCE", "lexilingo-backend")


async def test_internal_feed_needs_the_service_token(async_client, service_auth):
    url = "/api/v1/internal/kg/prerequisite-edges"
    assert (await async_client.get(url)).status_code == 401
    assert (await async_client.get(url, headers={**SERVICE, "X-LexiLingo-Service-Token": "x" * 32})).status_code == 401
    assert (await async_client.get(url, headers={**SERVICE, "X-LexiLingo-Audience": "other"})).status_code == 401
    assert (await async_client.get(url, headers=SERVICE)).json() == {"version": approved_version([]), "edges": []}


async def test_internal_feed_serves_approved_only_with_a_version_that_tracks_the_set(async_client, admin_headers, kg, service_auth):
    url = "/api/v1/internal/kg/prerequisite-edges"
    one = (await _propose(async_client, admin_headers, B, C)).json()["data"]
    two = (await _propose(async_client, admin_headers, C, D)).json()["data"]
    assert (await async_client.get(url, headers=SERVICE)).json()["edges"] == []
    await async_client.post(f"{BASE}/{one['id']}/approve", headers=admin_headers, json={})
    first = (await async_client.get(url, headers=SERVICE)).json()
    assert first["edges"] == [{"prerequisite_id": B, "dependent_id": C}]
    assert first["version"] == (await async_client.get(url, headers=SERVICE)).json()["version"]
    await async_client.post(f"{BASE}/{two['id']}/approve", headers=admin_headers, json={})
    second = (await async_client.get(url, headers=SERVICE)).json()
    assert len(second["edges"]) == 2 and second["version"] != first["version"]
    await async_client.post(f"{BASE}/{two['id']}/retire", headers=admin_headers, json={"review_note": "retired for test"})
    assert (await async_client.get(url, headers=SERVICE)).json() == first


# -- client -------------------------------------------------------------------

async def test_client_sends_the_admin_key_and_returns_none_on_failure(monkeypatch):
    import httpx

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["key"] = str(request.url), request.headers.get("x-admin-api-key")
        return httpx.Response(200, json=[{"id": A, "title": "Alpha", "level": "A1"}])

    real = httpx.AsyncClient
    monkeypatch.setenv("AI_ADMIN_API_KEY", "key")
    monkeypatch.setattr(ai_service_client.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    assert await ai_service_client.kg_concepts(ids=[A, B], limit=5) == [{"id": A, "title": "Alpha", "level": "A1"}]
    assert seen["key"] == "key" and "/internal/kg/concepts" in seen["url"] and "ids=" in seen["url"]
    monkeypatch.delenv("AI_ADMIN_API_KEY")
    assert await ai_service_client.kg_card_concepts() is None


# -- permissions + migration --------------------------------------------------

async def test_seeded_permissions_reach_the_admin_role(db_session, admin_user):
    slugs = (await db_session.execute(select(Permission.slug).where(Permission.resource == "knowledge_graph"))).scalars().all()
    assert sorted(slugs) == ["knowledge_graph:create", "knowledge_graph:read", "knowledge_graph:update"]
