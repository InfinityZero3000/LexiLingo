"""Read an article in a child process that can be killed.

lxml and trafilatura hold a thread for minutes on a page built to be slow (one tag with tens of
thousands of attributes), and a thread cannot be stopped. A process can. Synchronous: call it on a
`BoundedPool`.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TIME_LIMIT_SECONDS = 10
MEMORY_LIMIT_BYTES = 512 * 1024 * 1024
_ROOT = Path(__file__).resolve().parents[2]


class ArticleUnreadable(Exception):
    """The reader was stopped or crashed: nothing is known about the article itself."""


def article_text_isolated(body: bytes, charset: str | None) -> str:
    """The article text, "" when the page has none. Not a sandbox: it bounds time and memory only."""
    try:
        done = subprocess.run(
            [sys.executable, "-m", "app.services.article_process", charset or ""],
            input=body,
            capture_output=True,
            timeout=TIME_LIMIT_SECONDS,
            cwd=_ROOT,
            env={"PYTHONPATH": str(_ROOT), "PYTHONIOENCODING": "utf-8", "HOME": "/tmp"},
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ArticleUnreadable(f"not read within {TIME_LIMIT_SECONDS} s ({len(body)} bytes)") from exc
    if done.returncode != 0:
        raise ArticleUnreadable(f"exit {done.returncode}: {done.stderr[-500:].decode('utf-8', 'replace')}")
    return done.stdout.decode("utf-8", "replace")


def _limit_memory() -> None:
    import resource

    try:  # If the container runs out anyway, the kernel must stop this process and not the API.
        Path("/proc/self/oom_score_adj").write_text("1000")
    except OSError:
        pass
    try:
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    except (ValueError, OSError):  # macOS refuses this limit
        pass


if __name__ == "__main__":
    _limit_memory()
    from app.services.html_text import article_text

    sys.stdout.buffer.write(article_text(sys.stdin.buffer.read(), sys.argv[1] or None).encode("utf-8", "replace"))
