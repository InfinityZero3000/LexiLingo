"""Loads what the API and the Celery workers load at start, to prove requirements.lock is enough on its own."""

import importlib
import pkgutil

STARTUP_MODULES = (
    "alembic.command",
    "celery.apps.worker",
    "celery.backends.redis",
    "celery.beat",
    "celery.bin.celery",
    "celery.concurrency.prefork",
    "celery.concurrency.thread",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
)


def main() -> None:
    from kombu import Connection

    from app.core.celery_app import celery_app

    celery_app.loader.import_default_modules()
    for module in STARTUP_MODULES:
        importlib.import_module(module)
    # The transport is imported on first use, so importing Celery alone does not reach it.
    Connection("redis://127.0.0.1:6379/0").transport

    import app

    names = [m.name for m in pkgutil.walk_packages(app.__path__, "app.")]
    for name in names:
        importlib.import_module(name)
    print(f"{len(celery_app.tasks)} tasks, {len(names)} modules loaded")


if __name__ == "__main__":
    main()
