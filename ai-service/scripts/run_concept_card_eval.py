"""Resume RQ6 from local cards/KG/checkpoints. Dry-run by default; never reads prod stores.

Example (validates inputs without spending quota)::

    python scripts/run_concept_card_eval.py --run-dir /private/rq6-run

Add --write --resume --env-file /private/benchmark.env to spend the explicitly
bounded token budget. --report-only writes a separate report without API calls.
Exit 3 means evaluation is valid but still below the required sample count.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SERVICE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_ROOT))
sys.path.insert(0, str(SERVICE_ROOT / "scripts"))
INCOMPLETE = 3


class PreflightError(ValueError):
    """A controlled input error whose message cannot contain provider secrets."""


def read_rows(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PreflightError(f"Missing input file: {path.name}")
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            raise PreflightError(f"Invalid JSON in {path.name}, line {number}") from None
        if not isinstance(row, dict):
            raise PreflightError(f"Expected object in {path.name}, line {number}")
        rows.append(row)
    return rows


def inspect_snapshot(run_dir: Path, cards_file: Path, kg_snapshot: Path, *, seed: int = 42) -> dict[str, Any]:
    """Verify the actual copied source fingerprint, card keys and resumed rows."""
    # api.services imports Settings eagerly. Set all store/provider guards first.
    isolate_stores(str(Path(os.devnull) / "rq6-preflight"))
    from api.services.trace_cag.concept_cards import CARD_POLICY_VERSION, SERVABLE_SOURCES, card_key
    from eval_concept_cards import first_order_on_first

    if not run_dir.is_dir() or not kg_snapshot.exists():
        raise PreflightError("Run directory and KG snapshot must already exist")
    sidecar = Path(str(kg_snapshot) + "_synced_files.json")
    if not sidecar.is_file():
        raise PreflightError("KG snapshot is missing its synced-files fingerprint")
    try:
        sources = json.loads(sidecar.read_bytes())
    except ValueError:
        raise PreflightError("Invalid KG fingerprint JSON") from None
    if not isinstance(sources, dict) or not sources:
        raise PreflightError("KG fingerprint must contain source metadata")
    kg_version = "kg_content_v" + hashlib.sha256(sidecar.read_bytes()).hexdigest()[:16]
    cards = {}
    for row in read_rows(cards_file):
        required = ["_id", "concept_id", "level", "lang", "band", "kg_version", "policy_version", "status"]
        if any(not isinstance(row.get(k), str) or not row[k] for k in required):
            raise PreflightError("Card snapshot is missing identity/version fields")
        if row["kg_version"] != kg_version or row["policy_version"] != CARD_POLICY_VERSION:
            raise PreflightError("Card snapshot does not match the KG fingerprint or current card policy")
        key = card_key(row["concept_id"], row["level"], row["lang"], row["band"], kg_version, CARD_POLICY_VERSION)
        if row["_id"] != key or key in cards:
            raise PreflightError("Card snapshot contains an invalid or duplicate card key")
        if row["status"] != "approved":
            raise PreflightError("RQ6 requires approved cards")
        cards[key] = row
    if not cards:
        raise PreflightError("Card snapshot is empty")
    samples_path, checkpoint_path = run_dir / "eval_cards/samples.jsonl", run_dir / "eval_cards/results.jsonl"
    samples = read_rows(samples_path)
    by_id = {x.get("id"): x for x in samples}
    if len(by_id) != len(samples) or None in by_id:
        raise PreflightError("Sample IDs are missing or duplicated")
    checkpoint = read_rows(checkpoint_path) if checkpoint_path.exists() else []
    seen = set()
    for row in checkpoint:
        sid = row.get("id")
        sample = by_id.get(sid)
        if not sample or sid in seen or any(row.get(k) != sample.get(k) for k in ["level", "band", "kind"]):
            raise PreflightError("Checkpoint rows do not match the sample set")
        seen.add(sid)
        if row.get("status") == "done":
            if row.get("card_key") not in cards or row.get("concept_source") not in SERVABLE_SOURCES:
                raise PreflightError("Checkpoint contains an incompatible card or serving source")
            if row.get("on_first_in_pass1") is not first_order_on_first(seed, sid):
                raise PreflightError("Checkpoint judge ordering does not match the requested seed")
    report_path = run_dir / "eval_cards/report.json"
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        for name, expected in [("seed", seed), ("kg_version", kg_version), ("card_status", "approved")]:
            if name in report and report[name] != expected:
                raise PreflightError(f"Saved report has an incompatible {name}")
        if "kg_diagnosis_bridge" in report and report["kg_diagnosis_bridge"] != "closed":
            raise PreflightError("Saved report uses a different diagnosis bridge protocol")
    return {"kg_version": kg_version, "cards": cards, "samples": samples, "checkpoint": checkpoint}


def configure_credentials(env_file: Path | None) -> int:
    """Only load provider settings; never import production DB/JWT configuration."""
    if env_file is not None:
        if not env_file.is_file():
            raise PreflightError("The explicit env file does not exist")
        from dotenv import dotenv_values
        values = dotenv_values(env_file)
        process_credentials = any(name in os.environ for name in ("GROQ_API_KEYS", "GROQ_API_KEY"))
        for name in ("GROQ_API_KEYS", "GROQ_API_KEY", "GROQ_MODEL"):
            if process_credentials and name != "GROQ_MODEL":
                continue
            if name not in os.environ and values.get(name) is not None:
                os.environ[name] = values[name]
    isolate_stores(str(Path(os.devnull) / "rq6-preflight"))
    from api.core.groq_key_pool import parse_groq_keys
    raw = os.getenv("GROQ_API_KEYS", "").strip() or os.getenv("GROQ_API_KEY", "").strip()
    try:
        keys = parse_groq_keys(raw)
    except ValueError:
        raise PreflightError("Groq key configuration contains blank or duplicate entries") from None
    if not keys:
        raise PreflightError("No Groq keys configured; supply process environment or --env-file")
    return len(keys)


def isolate_stores(kg_copy: str) -> None:
    """Set before importing settings/pipeline; credentials cannot select prod storage."""
    os.environ.update({
        "ENVIRONMENT": "development", "MONGODB_URI": "mongodb://127.0.0.1:1", "MONGODB_ATLAS_URI": "",
        "REDIS_URL": "redis://127.0.0.1:1/0", "REDIS_HOST": "127.0.0.1", "REDIS_PORT": "1",
        "KUZU_DB_PATH": kg_copy, "TRACECAG_KG_SKIP_SYNC": "1", "TRACECAG_KG_STRICT_SNAPSHOT": "1",
        "BENCHMARK_REDIS_DISABLED": "1", "BENCHMARK_REDIS_FAIL_FAST": "1", "HF_HUB_OFFLINE": "1",
        "LEARNER_STATE_MODE": "off", "LEARNER_STATE_API_URL": "http://127.0.0.1:1",
        "KUZU_USER_MASTERY_WRITES_ENABLED": "false", "KG_DIAGNOSIS_BRIDGE": "closed",
        "TRACECAG_L1_MODE": "off", "TRACECAG_CONCEPT_CARD_MODE": "off",
        "GEMINI_API_KEY": "", "USE_OLLAMA": "false", "OLLAMA_ENABLED": "false",
        "OLLAMA_BASE_URL": "http://127.0.0.1:1", "AI_MODEL_API_URL": "",
        "OPS_ERROR_REPORTING_ENABLED": "false",
    })


def parse_start_at(value: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError("--start-at requires an ISO timestamp with timezone") from None
    if timestamp.tzinfo is None:
        raise argparse.ArgumentTypeError("--start-at requires a timezone")
    return timestamp.astimezone(timezone.utc)


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--cards-file", type=Path)
    parser.add_argument("--kg-snapshot", type=Path)
    parser.add_argument("--env-file", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="explicitly spend provider quota")
    mode.add_argument("--report-only", action="store_true", help="write report.offline.json, without provider calls")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--max-tokens-total", type=int, default=550000)
    parser.add_argument("--target-servable", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--start-at", type=parse_start_at)
    parser.add_argument("--keep-awake", action="store_true")
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> int:
    run_dir = args.run_dir.expanduser().resolve()
    cards_file = (args.cards_file or run_dir / "approved_cards.jsonl").expanduser().resolve()
    kg_snapshot = (args.kg_snapshot or run_dir / "kg/kuzu_runtime.db").expanduser().resolve()
    if args.seed != 42 or args.target_servable < 200 or args.max_tokens_total <= 0 or args.limit < 0:
        raise PreflightError("Preserve seed=42, target>=200, positive token budget and nonnegative limit")
    snapshot = inspect_snapshot(run_dir, cards_file, kg_snapshot, seed=args.seed)
    from eval_concept_cards import build_report
    report = build_report(snapshot["checkpoint"], {"mode": "report-only", "kg_version": snapshot["kg_version"],
                                                 "seed": args.seed, "card_status": "approved", "kg_diagnosis_bridge": "closed"})
    print(json.dumps({"mode": "write" if args.write else "report-only" if args.report_only else "dry-run",
                      "kg_version": snapshot["kg_version"], "cards": len(snapshot["cards"]),
                      "checkpoint_rows": len(snapshot["checkpoint"]), "n_servable": report["n_servable"],
                      "meets_min_n": report["meets_min_n"]}))
    if args.report_only:
        (run_dir / "eval_cards/report.offline.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return 0 if report["meets_min_n"] else INCOMPLETE
    if not args.write:
        return 0
    if snapshot["checkpoint"] and not args.resume:
        raise PreflightError("Existing checkpoint requires --resume; no files were changed")
    count = configure_credentials(args.env_file)
    print(json.dumps({"configured_key_count": count}))
    if args.start_at:
        while (delay := (args.start_at - datetime.now(timezone.utc)).total_seconds()) > 0:
            await asyncio.sleep(min(delay, 60))
    # Never open the preserved KG directly: Kuzu can change schema/WAL even without sync.
    import tempfile
    with tempfile.TemporaryDirectory(prefix="rq6-kg-") as temporary:
        copy = Path(temporary) / kg_snapshot.name
        if kg_snapshot.is_dir():
            shutil.copytree(kg_snapshot, copy)
        else:
            shutil.copy2(kg_snapshot, copy)
        for suffix in (".wal", "_synced_files.json"):
            source = Path(str(kg_snapshot) + suffix)
            if source.exists():
                shutil.copy2(source, Path(str(copy) + suffix))
        isolate_stores(str(copy))
        from api.core.config import settings
        # Settings was intentionally initialized against a non-openable preflight
        # sentinel. Only now point it at the disposable, verified KG copy.
        settings.KUZU_DB_PATH = str(copy)
        from eval_concept_cards import main as evaluate
        async def fetch_card(key: str) -> dict[str, Any] | None:
            return snapshot["cards"].get(key)
        result = await evaluate([
            "--write", "--resume", "--samples-file", str(run_dir / "eval_cards/samples.jsonl"),
            "--checkpoint", str(run_dir / "eval_cards/results.jsonl"), "--report", str(run_dir / "eval_cards/report.json"),
            "--seed", str(args.seed), "--target-servable", str(args.target_servable),
            "--max-tokens-total", str(args.max_tokens_total), "--limit", str(args.limit),
        ], fetch_card=fetch_card, snapshot_kg_version=snapshot["kg_version"], manage_mongodb=False)
        if result:
            return result
    final = json.loads((run_dir / "eval_cards/report.json").read_text(encoding="utf-8"))
    complete = final.get("n_servable", 0) >= args.target_servable and final.get("meets_min_n") is True
    print(json.dumps({"evaluation_complete": complete, "rq6_pass": final.get("rq6_pass", False)}))
    return 0 if complete else INCOMPLETE


def main(argv: list[str] | None = None) -> int:
    args = arguments(argv)
    keeper = None
    try:
        if args.keep_awake and args.write and sys.platform == "darwin" and shutil.which("caffeinate"):
            # Monitor this Python PID; never use caffeinate's exit code as the result.
            keeper = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return asyncio.run(run(args))
    except PreflightError as exc:
        print(f"RQ6 preflight failed: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        # Provider exceptions may contain URLs, headers or credentials.
        print(f"RQ6 failed: {type(exc).__name__}; checkpoint preserved", file=sys.stderr)
        return 1
    finally:
        if keeper is not None:
            keeper.terminate()
            keeper.wait()


if __name__ == "__main__":
    raise SystemExit(main())
