#!/usr/bin/env python3
"""Read-only production campaign snapshots. Run on the Docker host, never generate traffic."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
import hashlib
import json
import math
import os
import re
import shutil
from pathlib import Path
import subprocess
import tempfile

COLLECTIONS = ("tracecag_turn_metrics", "production_request_metrics", "production_voice_metrics")
MAX_ROWS = 200_000

IDENTITY_QUERY = '''
import asyncio, hashlib, json
from sqlalchemy import select
from app.core.database import AsyncSessionLocal, engine
from app.models.user import User
from app.models.rbac import Role
async def main():
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(User.id, User.email, User.is_active, Role.slug).outerjoin(Role, User.role_id == Role.id))).all()
        result = {}
        for uid, email, active, role in rows:
            email = (email or '').lower()
            excluded = role == 'test' or email.endswith(('.invalid', '@loadtest.local')) or email.startswith(('perf-load-', 'loadtest-', 'perf-test-'))
            result[hashlib.sha256(str(uid).encode()).hexdigest()] = 'excluded_test' if excluded else ('learner_account' if active and role == 'user' else 'staff_or_inactive')
        print('CAMPAIGN_JSON:' + json.dumps(result))
    await engine.dispose()
asyncio.run(main())
'''

TELEMETRY_QUERY = '''
import asyncio, json, sys
from datetime import datetime, timezone
from api.core.database import mongodb_manager
from api.services.production_telemetry import MAX_PENDING
import os
FIELDS = ['ts','environment','actor_hash','traffic_class','event_type','endpoint','outcome','status_code','latency_ms','ttft_ms','first_chunk_ms','first_audio_ms','speech_end_to_final_ms','cache_hit','cache_layer','cache_bypass','models','model','provider','prompt_tokens','completion_tokens','cached_tokens','usage_source','process_instance','writer_health','server_scope','accepted','session_started','close_code']
async def main():
    await mongodb_manager.connect()
    start, end = [datetime.fromisoformat(v) for v in sys.argv[1:3]]
    result = {'runtime': {'environment': os.getenv('ENVIRONMENT', 'unknown'), 'telemetry_installed': True, 'max_pending': MAX_PENDING}}
    for name in ['tracecag_turn_metrics','production_request_metrics','production_voice_metrics']:
        collection = mongodb_manager.db[name]
        query = {'ts': {'$gte': start, '$lt': end}}
        count = await collection.count_documents(query)
        if count > 200000:
            raise RuntimeError('Collection exceeds snapshot safety cap; partition the window before reporting')
        rows = await collection.find(query, {**{k:1 for k in FIELDS}, '_id':0}).sort('ts',1).to_list(length=200000)
        result[name] = {'count': count, 'rows': rows}
    print('CAMPAIGN_JSON:' + json.dumps(result, default=str))
    await mongodb_manager.disconnect()
asyncio.run(main())
'''

PROMETHEUS_QUERY = '''
import json, sys, urllib.request, urllib.parse
start, end = sys.argv[1:3]
duration = max(60, int(float(end) - float(start)))
queries = {
    'scrape_up': 'up{job=~"lexilingo-backend|lexilingo-ai-service"}',
    'request_rate_5m': 'sum by(job)(rate(http_requests_total{job=~"lexilingo-backend|lexilingo-ai-service"}[5m]))',
    'http_requests_in_window': 'sum by(job)(increase(http_requests_total{job=~"lexilingo-backend|lexilingo-ai-service"}[' + str(duration) + 's]))',
    'http_5xx_in_window': '(sum by(job)(increase(http_requests_total{job=~"lexilingo-backend|lexilingo-ai-service",status=~"5..|5xx"}[' + str(duration) + 's]))) or on(job) (0 * sum by(job)(increase(http_requests_total{job=~"lexilingo-backend|lexilingo-ai-service"}[' + str(duration) + 's])))',
}
result = {}
for name, expression in queries.items():
    range_query = name in ('scrape_up', 'request_rate_5m')
    params = {'query': expression, **({'start': start, 'end': end, 'step': '300'} if range_query else {'time': end})}
    url = 'http://prometheus:9090/api/v1/' + ('query_range' if range_query else 'query') + '?' + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=15) as response:
        body = json.load(response)
    if body.get('status') != 'success':
        raise RuntimeError('Prometheus query failed')
    result[name] = body['data']['result']
with urllib.request.urlopen('http://prometheus:9090/api/v1/status/flags', timeout=15) as response:
    flags = json.load(response)
result['retention_time'] = flags.get('data', {}).get('storage.tsdb.retention.time')
print('CAMPAIGN_JSON:' + json.dumps(result))
'''

STUDY_QUERY = '''
import asyncio, json, sys
from datetime import datetime
from app.core.config import settings
from app.core.database import engine
from scripts.learning_eval_campaign import snapshot
async def main():
    try:
        start, end = [datetime.fromisoformat(v) for v in sys.argv[1:3]]
        result = await snapshot(start, end, final=sys.argv[3] == 'final', as_of=datetime.fromisoformat(sys.argv[4]))
        result['configured_campaign'] = {
            'id': settings.LEARNING_EVAL_CAMPAIGN_ID,
            'start': settings.LEARNING_EVAL_ENROLLMENT_OPENS_AT,
            'end': settings.LEARNING_EVAL_ENROLLMENT_CLOSES_AT,
        }
        print('CAMPAIGN_JSON:' + json.dumps(result, default=str))
    finally:
        await engine.dispose()
asyncio.run(main())
'''


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return parsed.astimezone(UTC)


def run(command: list[str], source: str | None = None, timeout: int = 120) -> str:
    completed = subprocess.run(command, input=source, capture_output=True, text=True, timeout=timeout)
    if completed.returncode:
        # Container stderr may contain connection strings. Persist only a bounded error category.
        raise RuntimeError(f"{command[0]} failed with exit {completed.returncode}")
    return completed.stdout


def container_json(container: str, source: str, *args: str) -> dict:
    output = run(["docker", "exec", "-i", container, "python", "-", *args], source)
    lines = [line.removeprefix("CAMPAIGN_JSON:") for line in output.splitlines() if line.startswith("CAMPAIGN_JSON:")]
    if len(lines) != 1:
        raise RuntimeError("Container did not return exactly one structured result")
    return json.loads(lines[0])


def distribution(values) -> dict:
    valid = sorted(float(v) for v in values if isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0)
    def percentile(q):
        if not valid:
            return None
        index = (len(valid) - 1) * q
        low, high = math.floor(index), math.ceil(index)
        return round(valid[low] + (valid[high] - valid[low]) * (index - low), 2)
    return {"n": len(valid), "p50": percentile(.5), "p95": percentile(.95), "p99": percentile(.99)}


def duration_seconds(value: str) -> float:
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d|w|y)", value or "")
    if "".join(number + unit for number, unit in parts) != value or not parts:
        return 0
    units = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "y": 31536000}
    return sum(float(number) * units[unit] for number, unit in parts)


def classify(row: dict, identities: dict) -> str:
    if row.get("environment") != "production":
        return "unknown_or_nonproduction"
    if row.get("traffic_class") in {"synthetic", "test"}:
        return "excluded_synthetic"
    return identities.get(row.get("actor_hash"), "unclassified")


def aggregate(rows: list[dict]) -> dict:
    outcomes = Counter(str(row.get("outcome") or "unknown") for row in rows)
    measured = sum(outcomes.get(key, 0) for key in ("success", "error", "cancelled", "busy", "quota_rejected", "no_speech"))
    success = [row for row in rows if row.get("outcome") == "success"]
    result = {
        "events": len(rows), "outcomes": dict(outcomes), "known_outcomes": measured,
        "non_success_share": (measured - outcomes["success"]) / measured if measured else None,
        "successful_latency_ms": {field: distribution(row.get(field) for row in success)
            for field in ("latency_ms", "ttft_ms", "first_chunk_ms", "first_audio_ms", "speech_end_to_final_ms")},
        "server_scopes": dict(Counter(str(row.get("server_scope") or "legacy_unspecified") for row in rows)),
        "websocket_close_codes": dict(Counter(str(row["close_code"]) for row in rows if row.get("close_code") is not None)),
    }
    return result


def summarize(data: dict, identities: dict) -> dict:
    result = {"collections": {}, "writer_health": {}}
    process_health = {}
    for collection in COLLECTIONS:
        bundle = data.get(collection, {"count": 0, "rows": []})
        rows = bundle["rows"]
        if len(rows) != bundle["count"]:
            raise ValueError("Incomplete query cannot be reported as full data")
        groups = defaultdict(list)
        for row in rows:
            groups[classify(row, identities)].append(row)
            process = row.get("process_instance")
            if process and isinstance(row.get("writer_health"), dict):
                previous = process_health.setdefault(process, {})
                for key, value in row["writer_health"].items():
                    if isinstance(value, int) and value >= 0:
                        previous[key] = max(previous.get(key, 0), value)
        eligible = groups.get("learner_account", [])
        events = defaultdict(list)
        for row in eligible:
            events[row.get("endpoint") or row.get("event_type") or "legacy_chat_turn"].append(row)
        summary = {
            "observed_events": len(rows),
            "classification_counts": {key: len(value) for key, value in groups.items()},
            "eligible_account_events": len(eligible),
            "eligible_accounts_observed": len({r["actor_hash"] for r in eligible if r.get("actor_hash")}),
            "by_event": {key: aggregate(value) for key, value in events.items()},
            "first_observed_at": min((str(r["ts"]) for r in rows if r.get("ts")), default=None),
            "last_observed_at": max((str(r["ts"]) for r in rows if r.get("ts")), default=None),
        }
        if collection == "tracecag_turn_metrics":
            known = [row for row in eligible if isinstance(row.get("cache_hit"), bool)]
            hits = [row for row in known if row["cache_hit"]]
            misses = [row for row in known if not row["cache_hit"]]
            summary["cache"] = {
                "known": len(known), "unknown": len(eligible) - len(known), "hits": len(hits),
                "hit_share": len(hits) / len(known) if known else None,
                "hit_latency_ms": distribution(r.get("latency_ms") for r in hits if r.get("outcome") == "success"),
                "miss_latency_ms": distribution(r.get("latency_ms") for r in misses if r.get("outcome") == "success"),
            }
        # Token availability is reported separately from cost; never impute missing usage.
        summary["usage"] = {
            field: {
                "complete_events": sum(r.get("usage_source") in {"provider", "none"} and isinstance(r.get(field), int) and r[field] >= 0 for r in eligible),
                "complete_total": sum(r[field] for r in eligible if r.get("usage_source") in {"provider", "none"} and isinstance(r.get(field), int) and r[field] >= 0),
                "partial_events": sum(r.get("usage_source") == "partial" and isinstance(r.get(field), int) and r[field] >= 0 for r in eligible),
                "partial_lower_bound": sum(r[field] for r in eligible if r.get("usage_source") == "partial" and isinstance(r.get(field), int) and r[field] >= 0),
                "unknown_events": sum(r.get("usage_source") not in {"provider", "none", "partial"} or not isinstance(r.get(field), int) or r[field] < 0 for r in eligible),
            }
            for field in ("prompt_tokens", "completion_tokens", "cached_tokens")
        }
        summary["usage_sources"] = dict(Counter(str(r.get("usage_source") or "unknown") for r in eligible))
        summary["model_observations"] = dict(Counter(str(model) for row in eligible
            for model in (row.get("models") if isinstance(row.get("models"), list)
                          else [row.get("model") or "unknown"])))
        result["collections"][collection] = summary
    result["writer_health"] = {"processes_observed": len(process_health), "cumulative_counters_at_last_observation": dict(sum((Counter(v) for v in process_health.values()), Counter()))}
    result["interpretation"] = [
        "learner_account means active production role=user, excluding known test identities; it cannot prove a human used the account.",
        "Production service metrics cover all eligible accounts, not just study participants. No chat text or audio is exported.",
        "HTTP request and chat turn events overlap: never add their counts. Ingress errors include failed auth, whose actor may be unclassified.",
        "Successful timing percentiles exclude failed/cancelled events; report non-success denominators alongside them.",
        "Voice first audio ends at server PCM send, not client playback. Upload STT and streaming STT are distinct event groups.",
        "Writer counters are cumulative per process, not campaign deltas. Crash losses and failures after the last successful write remain unobservable.",
        "Cache hit/miss timing is observational, not a controlled causal speedup estimate. Unknown metadata stays outside the known denominator.",
    ]
    return result


def atomic_json(path: Path, value: dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode() + b"\n"
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return hashlib.sha256(payload).hexdigest()


def collect(config: dict, output: Path, final: bool = False, operations_only: bool = False) -> dict:
    now = datetime.now(UTC)
    start, end, stop = (timestamp(config[k]) for k in ("enrollment_start", "enrollment_end", "observation_end"))
    if not start < end < stop:
        raise ValueError("Require start < enrollment end < observation end")
    if now >= stop and not final:
        return {"campaign_id": config["campaign_id"], "collected_at": now.isoformat(),
                "collection_status": "observation_window_closed", "collection_errors": {}}
    window_end = min(now, stop)
    query_start = min(start, window_end)
    report = {"schema_version": 1, "campaign_id": config["campaign_id"], "collected_at": now.isoformat(),
              "window_start": query_start.isoformat(), "window_end_exclusive": window_end.isoformat(),
              "data_source": "production_observed", "collection_errors": {},
              "config_sha256": hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()}
    try:
        if operations_only:
            raise StopIteration
        identities = container_json("lexilingo-backend-service", IDENTITY_QUERY)
        data = container_json("lexilingo-ai-service", TELEMETRY_QUERY, query_start.isoformat(), window_end.isoformat())
        if data.get("runtime", {}).get("environment") != "production":
            raise ValueError("AI telemetry environment is not production")
        report["ai_runtime"] = data["runtime"]
        report["telemetry"] = summarize(data, identities)
    except StopIteration:
        pass
    except Exception as exc:
        report["collection_errors"]["telemetry"] = type(exc).__name__
    try:
        if operations_only:
            raise StopIteration
        study = container_json("lexilingo-backend-service", STUDY_QUERY, start.isoformat(), end.isoformat(), "final" if final else "daily", window_end.isoformat())
        report["study"] = study
        configured = study["configured_campaign"]
        if (configured["id"] != config["campaign_id"] or not configured["start"] or not configured["end"]
            or timestamp(configured["start"]) != start or timestamp(configured["end"]) != end):
            report["collection_errors"]["study_config"] = "CampaignConfigurationMismatch"
        if not study.get("papers_ready"):
            report["collection_errors"]["study_readiness"] = "MissingPapers"
        if study.get("data_source") != "production_observed":
            report["collection_errors"]["study_environment"] = "NotProduction"
    except StopIteration:
        pass
    except Exception as exc:
        report["collection_errors"]["study"] = type(exc).__name__
    try:
        stats = run(["docker", "stats", "--no-stream", "--format", "{{json .}}"])
        report["operations"] = {"sampled_at": datetime.now(UTC).isoformat(), "containers": [
            {key: row.get(key) for key in ("Name", "CPUPerc", "MemUsage", "MemPerc", "PIDs", "NetIO", "BlockIO")}
            for row in map(json.loads, stats.splitlines()) if row.get("Name", "").startswith("lexilingo-")]}
        raw = run(["docker", "inspect", "--format", '{{json .State.Status}} {{json .State.StartedAt}} {{.RestartCount}} {{.Image}}',
                   "lexilingo-backend-service", "lexilingo-ai-service", "lexilingo-gateway"])
        report["operations"]["runtime_states"] = raw.splitlines()
        pg = run(["docker", "exec", "lexilingo-postgres", "sh", "-c",
                  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select json_build_object(\'connections\', count(*), \'active\', count(*) filter (where state=\'active\'), \'idle_in_transaction\', count(*) filter (where state=\'idle in transaction\')) from pg_stat_activity"'])
        report["operations"]["postgres"] = json.loads(pg)
        report["operations"]["host_load_average"] = os.getloadavg()
        report["operations"]["disk_free_bytes"] = shutil.disk_usage(output.parent).free
        if Path("/proc/meminfo").exists():
            memory = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            report["operations"]["host_memory_kib"] = {key: int(memory[key].split()[0])
                for key in ("MemAvailable", "SwapTotal", "SwapFree")}
    except Exception as exc:
        report["collection_errors"]["operations"] = type(exc).__name__
    if not operations_only:
        try:
            prom_start = start if now >= start else now - timedelta(minutes=5)
            report["prometheus_scope"] = "campaign" if now >= start else "preflight_last_5m"
            report["prometheus"] = container_json("lexilingo-ai-service", PROMETHEUS_QUERY,
                str(prom_start.timestamp()), str(window_end.timestamp()))
            jobs = {series["metric"].get("job") for series in report["prometheus"].get("scrape_up", [])}
            if not {"lexilingo-backend", "lexilingo-ai-service"} <= jobs:
                report["collection_errors"]["prometheus"] = "MissingScrapeJobs"
            for series in report["prometheus"].get("scrape_up", []):
                samples = series.get("values", [])
                if not samples or float(samples[-1][1]) != 1 or float(samples[-1][0]) < window_end.timestamp() - 90:
                    report["collection_errors"]["prometheus_target_health"] = "TargetDownOrStale"
            metric_jobs = {series["metric"].get("job") for series in report["prometheus"].get("http_requests_in_window", [])}
            if not {"lexilingo-backend", "lexilingo-ai-service"} <= metric_jobs:
                report["collection_errors"]["prometheus_http_coverage"] = "MissingHttpCounterSeries"
            if duration_seconds(report["prometheus"].get("retention_time")) < (stop - start).total_seconds():
                report["collection_errors"]["prometheus_retention"] = "RetentionShorterThanCampaign"
        except Exception as exc:
            report["collection_errors"]["prometheus"] = type(exc).__name__
    report["collection_kind"] = "operations" if operations_only else "campaign"
    if now < start:
        report["recruitment_status"] = "scheduled_not_open"
    report["collection_status"] = "failed" if report["collection_errors"] else "ok"
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    folder = output / config["campaign_id"] / report["collection_kind"]
    digest = atomic_json(folder / f"{stamp}.json", report)
    atomic_json(folder / "latest.json", report)
    atomic_json(folder / f"{stamp}.manifest.json", {"sha256": digest, "file": f"{stamp}.json"})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("/var/lib/lexilingo/research"))
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--operations-only", action="store_true")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    campaign_id = config.get("campaign_id", "")
    if not campaign_id or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in campaign_id):
        parser.error("Campaign id must use lowercase letters, digits, hyphen or underscore")
    report = collect(config, args.output, args.final, args.operations_only)
    print(json.dumps({key: report[key] for key in ("campaign_id", "collected_at", "collection_status", "collection_errors")}))
    return 1 if report["collection_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
