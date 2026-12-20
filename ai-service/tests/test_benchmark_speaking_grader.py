import importlib.util
import json
from pathlib import Path

_SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "benchmark_speaking_grader.py"
)
_spec = importlib.util.spec_from_file_location("benchmark_speaking_grader", _SCRIPT)
benchmark = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(benchmark)


def _corpus(root: Path) -> None:
    (root / "resource").mkdir()
    (root / "test").mkdir()
    (root / "WAVE" / "SPEAKER0003").mkdir(parents=True)
    scores = {
        "000030012": {
            "accuracy": 8,
            "fluency": 9,
            "prosodic": 9,
            "total": 8,
            "text": "WE CALL IT BEAR",
        },
        "000030024": {
            "accuracy": 3,
            "fluency": 3,
            "prosodic": 3,
            "total": 3,
            "text": "NO FILE",
        },
    }
    (root / "resource" / "scores.json").write_text(json.dumps(scores))
    (root / "test" / "wav.scp").write_text(
        "000030012\tWAVE/SPEAKER0003/000030012.WAV\n000030024\tWAVE/SPEAKER0003/000030024.WAV\n"
    )
    (root / "test" / "utt2spk").write_text("000030012 0003\n000030024 0003\n")
    (root / "test" / "spk2age").write_text("0003\t11\n")
    (root / "WAVE" / "SPEAKER0003" / "000030012.WAV").write_bytes(b"RIFF")


def test_load_rows_joins_scores_split_and_age_and_skips_missing_audio(
    tmp_path: Path,
) -> None:
    _corpus(tmp_path)
    rows = benchmark.load_rows(tmp_path, "test")
    assert [r["id"] for r in rows] == ["000030012"]
    assert rows[0]["text"] == "WE CALL IT BEAR" and rows[0]["age_group"] == "child"


def test_read_pairs_handles_tabs_spaces_and_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "pairs"
    path.write_text("a\t1\nb 2\n\nc\n")
    assert benchmark.read_pairs(path) == {"a": "1", "b": "2", "c": ""}
    assert benchmark.read_pairs(tmp_path / "nope") == {}
