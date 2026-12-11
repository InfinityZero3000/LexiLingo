"""nginx reuses idle upstream connections for 60 s; a server that closes them sooner makes it hit a dead socket
("Connection reset by peer" while reading the response header), which surfaces as a 502 on POSTs."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NGINX_UPSTREAM_IDLE_SECONDS = 60


def _keep_alive(path: str, pattern: str) -> int:
    text = (ROOT / path).read_text()
    match = re.search(pattern, text)
    assert match, f"{path} does not set --timeout-keep-alive"
    return int(match.group(1))


def test_backend_outlives_nginx_upstream_idle() -> None:
    assert _keep_alive("backend-service/scripts/entrypoint.sh", r"--timeout-keep-alive (\d+)") > NGINX_UPSTREAM_IDLE_SECONDS


def test_ai_service_images_outlive_nginx_upstream_idle() -> None:
    # CI builds Dockerfile.prod; the plain Dockerfile is the local one. Both must agree.
    for name in ("Dockerfile", "Dockerfile.prod"):
        assert _keep_alive(f"ai-service/{name}", r'"--timeout-keep-alive", "(\d+)"') > NGINX_UPSTREAM_IDLE_SECONDS
