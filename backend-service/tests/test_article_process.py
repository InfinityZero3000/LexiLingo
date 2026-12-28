"""A page built to be slow is stopped, not waited for."""

import subprocess
import time

from app.services import article_process
from app.services.article_process import article_text_isolated

SENTENCES = " ".join(f"Sentence number {n} tells the reader something new." for n in range(40))


def test_reads_an_article_like_the_in_process_version():
    page = f"<html><body><article><h1>Título</h1><p>{SENTENCES} Café.</p></article></body></html>"
    text = article_text_isolated(page.encode(), "utf-8")
    assert "Sentence number 39" in text and "Café" in text


def test_a_tag_with_very_many_attributes_is_killed(monkeypatch):
    monkeypatch.setattr(article_process, "TIME_LIMIT_SECONDS", 3)
    attributes = " ".join(f"a{n}=1" for n in range(120_000))
    started = time.monotonic()
    article_text_isolated(f"<html><body><p {attributes}>{SENTENCES}</p></body></html>".encode(), "utf-8")
    assert time.monotonic() - started < 6


def test_a_timeout_and_a_crash_both_leave_the_excerpt(monkeypatch):
    def too_slow(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("python", 10)

    monkeypatch.setattr(article_process.subprocess, "run", too_slow)
    assert article_text_isolated(b"<p>x</p>", None) == ""
    failed = subprocess.CompletedProcess([], 1, b"half", b"MemoryError")
    monkeypatch.setattr(article_process.subprocess, "run", lambda *_a, **_k: failed)
    assert article_text_isolated(b"<p>x</p>", None) == ""


def test_the_child_gets_no_secrets(monkeypatch):
    seen = {}

    def record(*_args, **kwargs):
        seen.update(kwargs["env"])
        return subprocess.CompletedProcess([], 0, b"", b"")

    monkeypatch.setenv("SECRET_KEY", "top")
    monkeypatch.setattr(article_process.subprocess, "run", record)
    article_text_isolated(b"<p>x</p>", None)
    assert "SECRET_KEY" not in seen
