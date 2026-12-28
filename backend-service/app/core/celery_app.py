"""Celery configuration for background workers."""

from __future__ import annotations

from types import SimpleNamespace

from app.core.config import settings
from app.core.error_text import error_message, install_safe_log_records
from app.core.logging_config import set_request_id

try:  # pragma: no cover - exercised only when dependency is installed
    from celery import Celery
    from celery.schedules import crontab
    from celery.signals import task_failure, task_postrun, task_prerun, worker_ready
except ImportError:  # pragma: no cover - local test env may not install Celery yet
    Celery = None  # type: ignore[assignment]
    crontab = None  # type: ignore[assignment]
    task_prerun = None  # type: ignore[assignment]
    task_postrun = None  # type: ignore[assignment]
    task_failure = None  # type: ignore[assignment]

install_safe_log_records()

# Minutes of model calls or a whole audience: they get their own worker, so reminders, beat and
# league settlement never wait behind one. Each is safe to run twice (it checks its job's status).
LONG_QUEUE = "long"
LONG_TASKS = (
    "app.tasks.content_agent.run_content_agent",
    "app.tasks.notification_campaign.deliver_campaign",
    "app.tasks.notification_campaign.run_notification_campaign_job",
    "app.tasks.ranking_agent.run_ranking_agent_job",
    "app.tasks.retention.prune_old_rows",
)
# Below Redis' one-hour visibility timeout, after which an unacknowledged task is delivered again,
# and below JOB_STALE_AFTER, which fails the job. Enforced by the long worker's prefork pool.
LONG_SOFT_LIMIT_SECONDS = 50 * 60
LONG_HARD_LIMIT_SECONDS = 55 * 60


def long_task_routes(enabled: bool) -> dict[str, dict[str, str]]:
    return {name: {"queue": LONG_QUEUE} for name in LONG_TASKS} if enabled else {}


if Celery is not None:
    celery_app = Celery(
        "lexilingo",
        broker=settings.effective_celery_broker_url,
        backend=settings.effective_celery_result_backend,
        include=[
            "app.tasks.account_purge",
            "app.tasks.auth_tokens",
            "app.tasks.content_agent",
            "app.tasks.content_prefetch_schedule",
            "app.tasks.entitlements",
            "app.tasks.event_worker",
            "app.tasks.learner_state",
            "app.tasks.notification_campaign",
            "app.tasks.nurture",
            "app.tasks.ops_errors",
            "app.tasks.productive_grading",
            "app.tasks.ranking_agent",
            "app.tasks.recovery",
            "app.tasks.reminders",
            "app.tasks.retention",
            "app.tasks.skill_history",
            "app.tasks.streak_reminders",
            "app.tasks.vocabulary_enrichment",
            "app.tasks.wallet_history",
            "app.tasks.word_of_day",
        ],
    )
    celery_app.conf.timezone = "UTC"
    celery_app.conf.enable_utc = True
    celery_app.conf.task_acks_late = True
    celery_app.conf.worker_prefetch_multiplier = 1
    celery_app.conf.task_routes = long_task_routes(settings.CELERY_LONG_QUEUE_ENABLED)
    celery_app.conf.task_annotations = {
        name: {"soft_time_limit": LONG_SOFT_LIMIT_SECONDS, "time_limit": LONG_HARD_LIMIT_SECONDS}
        for name in LONG_TASKS
    }
    # Nothing reads a task's return value (routes keep only `.id`, for revoke), yet every run stored
    # a celery-task-meta key for a day: ~11k keys, 95% of prod Redis. A task that needs its result
    # must say so with @celery_app.task(ignore_result=False); results that are stored live an hour.
    celery_app.conf.task_ignore_result = True
    celery_app.conf.result_expires = 3600
    # In memory, not the default SQLite file: `worker --beat` forks and closes inherited
    # descriptors, then a leftover object closes one again. When that number had gone to the
    # schedule file, beat died at start with "locking protocol". The file was lost on every deploy anyway.
    celery_app.conf.beat_scheduler = "app.core.beat_scheduler:HeartbeatScheduler"

    @worker_ready.connect
    def _warm_video_pool(**_kwargs) -> None:
        # Bootstrap new deployments without waiting for the next hourly beat.
        # A DB lock and per-channel freshness check deduplicate worker starts.
        if settings.YOUTUBE_API_KEY:
            celery_app.send_task("app.tasks.content_prefetch_schedule.prefetch_youtube")

    @task_prerun.connect
    def _tag_task_with_request_id(task_id: str | None = None, **_kwargs) -> None:
        """Give every task run its own correlation ID so its log lines —
        and any outbound safe_http calls it makes — can be traced as one
        unit, the same way an inbound HTTP request's ID ties its logs
        together (see RequestIDMiddleware)."""
        set_request_id(f"task:{task_id}" if task_id else "-")

    @task_postrun.connect
    def _record_task_run(sender=None, state=None, **_kwargs) -> None:
        """Last-run time per task, for the admin Operations Center."""
        from app.core.celery_status import record_run

        if state != "FAILURE":  # already recorded by task_failure, with its message
            record_run(getattr(sender, "name", None), state or "SUCCESS")

    @task_failure.connect
    def _record_task_failure(sender=None, exception=None, **_kwargs) -> None:
        from app.core.celery_status import record_run
        from app.services.ops_errors import location_from_exc, record_error_sync

        message = error_message(exception)
        record_run(getattr(sender, "name", None), "FAILURE", error=f"{type(exception).__name__}: {message}")

        record_error_sync(
            service="worker", kind="error", method="TASK", route=getattr(sender, "name", None) or "<unknown>",
            status=500, error_type=type(exception).__name__, location=location_from_exc(exception),
            message=message,
        )

    celery_app.conf.beat_schedule = {
        "scan-fsrs-reminders": {
            "task": "app.tasks.reminders.scan_fsrs_reminders",
            "schedule": settings.REMINDER_SCAN_INTERVAL_SECONDS,
        },
        "drain-content-interaction-stream": {
            "task": "app.tasks.event_worker.drain_content_interaction_stream",
            "schedule": settings.EVENT_WORKER_DRAIN_INTERVAL_SECONDS,
        },
        "send-streak-alerts": {
            "task": "app.tasks.streak_reminders.send_streak_alerts",
            # Hourly: each learner is caught in their own evening, once per local date.
            "schedule": crontab(minute=0),
        },
        "send-activation-nudges": {
            "task": "app.tasks.nurture.send_activation_nudges",
            "schedule": crontab(minute=10),
        },
        # Hourly so each learner is caught in their own evening; dedupe is per local date.
        "send-streak-risk-emails": {
            "task": "app.tasks.nurture.send_streak_risk_emails",
            "schedule": crontab(minute=20),
        },
        "recover-interrupted-work": {
            "task": "app.tasks.recovery.recover_interrupted_work",
            "schedule": crontab(minute="*/15"),
        },
        # Hourly; each participant gets at most one reminder per kind (dedupe on the enrolment).
        "send-learning-eval-reminders": {
            "task": "app.tasks.nurture.send_learning_eval_reminders",
            "schedule": crontab(minute=40),
        },
        # Hourly from the first learner's Sunday evening (UTC+14) to the last one's Monday (UTC-12);
        # one mail per learner and week, and the hours spread the daily mail budget.
        "send-weekly-summaries": {
            "task": "app.tasks.nurture.send_weekly_summaries",
            "schedule": crontab(minute=50, day_of_week="0,1,2"),
        },
        # Hourly: each learner is caught in their own morning, once per learner day.
        "send-word-of-day": {
            "task": "app.tasks.word_of_day.send_word_of_day",
            "schedule": crontab(minute=0),
        },
        "dispatch-due-campaigns": {
            "task": "app.tasks.notification_campaign.dispatch_due_campaigns",
            "schedule": crontab(),
            "options": {"expires": 55},
        },
        "prune-campaign-recipients": {
            "task": "app.tasks.notification_campaign.prune_campaign_recipients",
            "schedule": crontab(hour=4, minute=0),
        },
        "cleanup-expired-content-agent-uploads": {
            "task": "app.tasks.content_agent.cleanup_expired_content_agent_uploads",
            "schedule": crontab(hour=3, minute=15),
        },
        "cleanup-learner-observations": {
            "task": "app.tasks.learner_state.cleanup_learner_observations",
            "schedule": crontab(hour=2, minute=30),
        },
        # Rotation writes a row per refresh, so the table only ever grew.
        "prune-refresh-tokens": {
            "task": "app.tasks.auth_tokens.prune_refresh_tokens",
            "schedule": crontab(hour=2, minute=15),
        },
        # Catches purge jobs that were lost, and chat turns that finished after the account was deleted.
        "sweep-deleted-accounts": {
            "task": "app.tasks.account_purge.sweep_deleted_accounts",
            "schedule": crontab(hour=4, minute=10),
        },
        # Answer-level rows are only kept while they can still explain a
        # recent score; skill_daily_stats carries the long term.
        "prune-exercise-attempts": {
            "task": "app.tasks.skill_history.prune_exercise_attempts",
            "schedule": crontab(hour=2, minute=45),
        },
        # Gem history older than a year; balance and totals live on the wallet.
        # Raw shadow grades are kept 180 days; productive_grade_daily_stats carries the long term.
        "prune-productive-grades": {
            "task": "app.tasks.productive_grading.prune_productive_grades",
            "schedule": crontab(hour=3, minute=20),
        },
        "check-productive-grading-health": {
            "task": "app.tasks.productive_grading.check_productive_grading_health",
            "schedule": crontab(minute=35),
        },
        # RevenueCat stops retrying within hours; 90 days of event ids is ample dedup.
        "prune-revenuecat-webhook-events": {
            "task": "app.tasks.entitlements.prune_revenuecat_webhook_events",
            "schedule": crontab(hour=3, minute=55),
        },
        # Every other table that grows with use: one rule each in services/retention_service.py.
        "prune-old-rows": {
            "task": "app.tasks.retention.prune_old_rows",
            "schedule": crontab(hour=4, minute=30),
        },
        "prune-wallet-transactions": {
            "task": "app.tasks.wallet_history.prune_wallet_transactions",
            "schedule": crontab(hour=3, minute=5),
        },
        # Append-only and the highest-volume table here; the recommender only
        # ever reads its newest 60 days.
        "prune-product-events": {
            "task": "app.tasks.event_worker.prune_product_events",
            "schedule": crontab(hour=3, minute=45),
        },
        # Feeds UserSkillScore.trend, which read two columns nothing wrote.
        "snapshot-skill-scores": {
            "task": "app.tasks.skill_history.snapshot_skill_scores",
            "schedule": crontab(hour=3, minute=0, day_of_week=1),
        },
        # Hourly so a week the worker missed is still settled (each settles once).
        "settle-weekly-leagues": {
            "task": "app.tasks.ranking_agent.settle_weekly_leagues",
            "schedule": crontab(minute=5),
        },
        "prefetch-news": {
            "task": "app.tasks.content_prefetch_schedule.prefetch_news",
            "schedule": crontab(minute=0, hour="*/6"),
        },
        "prefetch-youtube": {
            "task": "app.tasks.content_prefetch_schedule.prefetch_youtube",
            "schedule": crontab(minute=0, hour="*"),
        },
        "prefetch-podcasts": {
            "task": "app.tasks.content_prefetch_schedule.prefetch_podcasts",
            "schedule": crontab(minute=0, hour=0),
        },
        # Safety net for words saved while Groq was down or the broker was unreachable.
        "vocabulary-audio": {
            "task": "app.tasks.vocabulary_enrichment.fetch_missing_audio",
            "schedule": crontab(minute="*/5"),
            "options": {"expires": 240},
        },
        "enrich-incomplete-vocabulary": {
            "task": "app.tasks.vocabulary_enrichment.enrich_incomplete_vocabulary",
            "schedule": crontab(minute="*/30"),
        },
        "export-reference-corpus": {
            "task": "app.tasks.vocabulary_enrichment.export_reference_corpus",
            "schedule": crontab(hour=3, minute=15),
        },
        "flush-error-buffer": {
            "task": "app.tasks.ops_errors.flush_error_buffer",
            "schedule": crontab(),
        },
        "send-error-digest": {
            "task": "app.tasks.ops_errors.send_error_digest",
            "schedule": crontab(minute="*/5"),
        },
        "prune-error-counts": {
            "task": "app.tasks.ops_errors.prune_error_counts",
            "schedule": crontab(hour=3, minute=30),
        },
    }
else:
    class _FallbackCelery:
        """Tiny import-time fallback so tests can run before dependencies install."""

        def __init__(self) -> None:
            self.conf = SimpleNamespace(
                timezone="UTC",
                enable_utc=True,
                task_acks_late=True,
                worker_prefetch_multiplier=1,
                beat_schedule={
                    "scan-fsrs-reminders": {
                        "task": "app.tasks.reminders.scan_fsrs_reminders",
                        "schedule": settings.REMINDER_SCAN_INTERVAL_SECONDS,
                    },
                    "send-streak-alerts": {
                        "task": "app.tasks.streak_reminders.send_streak_alerts",
                        "schedule": 3600,
                    },
                    "cleanup-expired-content-agent-uploads": {
                        "task": (
                            "app.tasks.content_agent."
                            "cleanup_expired_content_agent_uploads"
                        ),
                        "schedule": 86400,
                    },
                    "cleanup-learner-observations": {
                        "task": "app.tasks.learner_state.cleanup_learner_observations",
                        "schedule": 86400,
                    },
                    "prune-refresh-tokens": {
                        "task": "app.tasks.auth_tokens.prune_refresh_tokens",
                        "schedule": 86400,
                    },
                    "settle-weekly-leagues": {
                        "task": "app.tasks.ranking_agent.settle_weekly_leagues",
                        "schedule": 3600,
                    },
                },
            )

        def task(self, *args, **kwargs):
            def decorator(func):
                return func

            return decorator

    celery_app = _FallbackCelery()
