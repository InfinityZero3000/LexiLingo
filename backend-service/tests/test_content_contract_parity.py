import json
import re
from pathlib import Path
from typing import get_args

from app.schemas.content_agent import (
    CEFRLevel,
    ContentAgentArtifact,
    NormalizedVocabularyRecord,
    PartOfSpeech,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_ROOT = REPO_ROOT / "contracts" / "content-agent"


def _contract(filename: str) -> dict:
    return json.loads((CONTRACT_ROOT / filename).read_text(encoding="utf-8"))


def test_shared_source_contract_matches_backend_enums_and_strictness():
    contract = _contract("source-record-v2.schema.json")

    assert set(contract["$defs"]["cefrLevel"]["enum"]) == set(get_args(CEFRLevel))
    assert set(contract["$defs"]["partOfSpeech"]["enum"]) == set(
        get_args(PartOfSpeech)
    )
    assert contract["additionalProperties"] is False
    assert {
        "schema_version",
        "record_id",
        "source_name",
        "source_version",
        "source_record_id",
        "source_url",
        "license_id",
        "license_url",
        "attribution_text",
        "content_usage",
        "language",
        "retrieved_at",
        "raw_checksum",
        "record_checksum",
        "lineage",
    }.issubset(contract["required"])
    assert NormalizedVocabularyRecord.model_config["extra"] == "forbid"


def test_shared_course_artifact_contract_matches_backend_version():
    contract = _contract("course-artifact-v2.schema.json")

    assert contract["properties"]["schema_version"]["const"] == 2
    assert contract["properties"]["prompt_version"]["const"] == "cefr-course-v2"
    assert ContentAgentArtifact.model_fields["schema_version"].default == 2
    assert (
        ContentAgentArtifact.model_fields["prompt_version"].default
        == "cefr-course-v2"
    )
    assert ContentAgentArtifact.model_config["extra"] == "forbid"
    manifest = contract["properties"]["source_manifest"]
    assert manifest["minItems"] == 1
    assert manifest["items"]["$ref"] == "#/$defs/sourceManifest"
    assert contract["$defs"]["sourceManifest"]["additionalProperties"] is False
    assert {
        "raw_checksum",
        "normalized_sha256",
        "normalized_bytes",
        "record_checksum_root",
    }.issubset(contract["$defs"]["sourceManifest"]["required"])


def test_shared_exercise_mapping_contains_every_supported_base_type():
    exercise_contract = _contract("exercise-types-v1.json")
    artifact_contract = _contract("course-artifact-v2.schema.json")

    assert set(exercise_contract["base_types"]) == set(
        artifact_contract["$defs"]["exercise"]["properties"]["type"]["enum"]
    )


def test_backend_ui_type_mapping_matches_the_contract():
    """The mapping is duplicated in app/models/course.py because the contract
    file is not shipped in the backend image."""
    from app.models.course import UI_TYPE_TO_BASE_TYPE

    contract = _contract("exercise-types-v1.json")

    assert UI_TYPE_TO_BASE_TYPE == contract["ui_type_to_type"]
    assert set(UI_TYPE_TO_BASE_TYPE.values()) <= set(contract["base_types"])


def test_backend_code_reads_nothing_outside_its_image():
    """The image holds backend-service/ only (CI builds with context: backend-service),
    so a path climbing to the repo root works in tests and is missing in production:
    content_agent_validation read contracts/ that way and every apply returned 500."""
    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = [
        f"{path.relative_to(app_dir.parent)}:{number}"
        for path in app_dir.rglob("*.py")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"parents\[(?:[3-9]|\d{2,})\]", line) or re.search(r"[\"']contracts[\"']", line)
    ]
    assert offenders == []
