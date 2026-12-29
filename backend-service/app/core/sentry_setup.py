"""Sentry with everything a learner may have typed switched off. Active only with a DSN."""
from __future__ import annotations

from typing import Any

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

from app.core.error_text import clean_sentry_event

_OFF = {"mode": "off"}
# Options of sentry-sdk 3: an unknown one raises, so a DSN would stop the service from starting.
SENTRY_OPTIONS: dict[str, Any] = {
    "traces_sample_rate": 0.2,
    "max_request_body_size": "never",
    "before_send": clean_sentry_event,
    "data_collection": {
        "user_info": False,
        "cookies": _OFF,
        "http_headers": {"request": _OFF},
        "http_bodies": [],
        "url_query_params": _OFF,
        "gen_ai": {"inputs": False, "outputs": False},
        "database_query_data": False,
        "stack_frame_variables": False,
    },
}


def init_sentry(dsn: str, environment: str, **more: Any) -> None:
    sentry_sdk.init(
        dsn=dsn, environment=environment, integrations=[FastApiIntegration(), SqlalchemyIntegration()], **SENTRY_OPTIONS, **more
    )
