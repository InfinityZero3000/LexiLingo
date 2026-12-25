"""The in-memory graph answers what the Kuzu engine answers."""
import json

import pytest

from api.services import kg_service_v3
from api.services.kg_data_loader import RuntimeKnowledgeIsolationError
from api.services.kg_store import MemoryGraph

FILES = {
    "01_grammar_gaps.json": {
        "concepts": [
            {"id": "topic:travel", "title": "Travel", "keywords": "trip", "level": "A2"},
            {"id": "concept:grammar.past", "title": "Past simple", "keywords": "went", "level": "A2"},
            {"id": "concept:grammar.perfect", "title": "Present perfect", "keywords": None, "level": ""},
            {"title": "no id"},
        ],
        "edges": [
            {"from": "topic:travel", "to": "concept:grammar.past", "relation": "contains"},
            {"from": "topic:travel", "to": "concept:grammar.past", "relation": "contains"},
            {"from": "concept:grammar.past", "to": "concept:grammar.perfect", "relation": "prerequisite_of"},
        ],
    },
    "12_lexical_relations.json": {
        "concepts": [{"id": "concept:grammar.past", "title": "Past simple tense", "keywords": "went", "level": "B1"}],
        "edges": [{"from": "topic:travel", "to": "concept:grammar.perfect", "relation": "related_to"}],
    },
}


@pytest.fixture
def build(tmp_path, monkeypatch):
    data = tmp_path / "kg"
    data.mkdir()
    for name, payload in FILES.items():
        (data / name).write_text(json.dumps(payload))
    monkeypatch.setenv("KG_DATA_DIR", str(data))
    monkeypatch.setenv("KG_EXTENDED_KNOWLEDGE_PATH", str(tmp_path / "none.json"))
    for name in ("TRACECAG_KG_STRICT_SNAPSHOT", "TRACECAG_KG_SKIP_SYNC", "TRACECAG_KG_ALLOW_BENCHMARK"):
        monkeypatch.delenv(name, raising=False)

    def make(engine: str):
        monkeypatch.setenv("TRACECAG_KG_ENGINE", engine)
        monkeypatch.setattr(kg_service_v3.settings, "KUZU_DB_PATH", str(tmp_path / engine / "graph.db"))
        return kg_service_v3.KnowledgeGraphServiceV3()

    make.data = data
    return make


@pytest.mark.asyncio
async def test_both_engines_answer_alike(build):
    memory, kuzu = build("memory"), build("kuzu")
    assert memory.get_concepts() == kuzu.get_concepts()
    assert memory.get_concepts()["concept:grammar.past"]["title"] == "Past simple tense"
    assert sorted(memory.edge_rows()) == sorted(tuple(row) for row in kuzu.edge_rows())
    assert memory.get_topic_members()["topic:travel"] == ["concept:grammar.past"]
    assert memory.get_file_prerequisites() == kuzu.get_file_prerequisites()
    assert memory.get_concept_count() == kuzu.get_concept_count()
    assert await memory.get_next_concepts("concept:grammar.past") == ["concept:grammar.perfect"]
    for service in (memory, kuzu):
        hits = await service.expand_best_first(["topic:travel"], mastery={"-": 0.5})
        assert [n.id for n in hits.expanded_nodes] == ["concept:grammar.past", "concept:grammar.perfect"]


def test_the_content_version_survives_a_switch_and_a_restart(build):
    """Concept cards are keyed by it, so changing engine must not make every card miss."""
    version = build("kuzu").get_kg_content_version()
    assert build("memory").get_kg_content_version() == version
    assert build("memory").get_kg_content_version() == version
    path = build.data / "01_grammar_gaps.json"
    path.write_text(path.read_text().replace("Travel", "Trips"))
    changed = build("memory")
    assert changed.get_kg_content_version() != version
    assert changed.get_concepts()["topic:travel"]["title"] == "Trips"


def test_a_benchmark_concept_is_refused(build):
    (build.data / "02_functional_language.json").write_text(
        json.dumps({"concepts": [{"id": "concept:benchmark.x", "title": "x"}]})
    )
    with pytest.raises(RuntimeKnowledgeIsolationError):
        build("memory")


def test_kuzu_stays_the_default_and_serves_strict_snapshots(monkeypatch):
    monkeypatch.delenv("TRACECAG_KG_ENGINE", raising=False)
    assert not kg_service_v3.memory_engine_enabled()
    monkeypatch.setenv("TRACECAG_KG_ENGINE", "memory")
    monkeypatch.delenv("TRACECAG_KG_STRICT_SNAPSHOT", raising=False)
    assert kg_service_v3.memory_engine_enabled()
    monkeypatch.setenv("TRACECAG_KG_STRICT_SNAPSHOT", "1")
    assert not kg_service_v3.memory_engine_enabled()


def test_edges_may_point_forward_and_dangling_ones_are_dropped():
    graph = MemoryGraph()
    graph.merge(
        {"concepts": [{"id": "a"}], "edges": [{"from": "a", "to": "b"}, {"from": "a", "to": "nowhere"}]},
        {"concepts": [{"id": "b"}]},
    )
    assert list(graph.edge_rows()) == [("a", "b", "related_to")]


def test_a_hub_is_cut_the_same_way_every_time_and_keeps_its_meaningful_edges():
    graph = MemoryGraph()
    graph.merge({
        "concepts": [{"id": f"c{i}"} for i in range(60)],
        "edges": [{"from": "c0", "to": f"c{i}"} for i in range(1, 60)]
        + [{"from": "c0", "to": "c59", "relation": "is_a"}],
    })
    rows = graph.neighbors("c0", 50, frozenset({"related_to"}))
    assert len(rows) == 50
    assert rows[0][:3] == ("c59", "is_a", "B1")
    assert [row[0] for row in rows[1:]] == sorted(f"c{i}" for i in range(1, 60))[:49]
    assert graph.neighbors("nowhere", 50) == []
