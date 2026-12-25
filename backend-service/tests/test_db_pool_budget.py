"""Per-worker pools times workers must leave postgres room for the reminder worker, beat and admin sessions."""

import re
from pathlib import Path

from app.core.config import Settings

POSTGRES_MAX_CONNECTIONS = 100
RESERVE = 20
COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def test_default_pools_fit_the_compose_worker_count():
    containers = COMPOSE.read_text().count("container_name: lexilingo-backend-service")
    workers = containers * int(re.search(r"UVICORN_WORKERS: \$\{UVICORN_WORKERS:-(\d+)\}", COMPOSE.read_text()).group(1))
    per_worker = Settings.model_fields["DB_POOL_SIZE"].default + Settings.model_fields["DB_MAX_OVERFLOW"].default

    assert workers * per_worker <= POSTGRES_MAX_CONNECTIONS - RESERVE


def test_pool_is_not_smaller_than_the_idle_in_transaction_peak_seen_at_250_vu():
    # 20 sessions were idle in transaction across two workers at 250 VU; one worker's share must still be served
    per_worker = Settings.model_fields["DB_POOL_SIZE"].default + Settings.model_fields["DB_MAX_OVERFLOW"].default
    assert per_worker >= 20
