"""A Lexi reply starts reaching the learner while it is generated, and what is kept never changes.

`done.lexi_response` and the stored message are the cleanup of the whole text. The preview may
only release text that cleanup cannot rewrite or remove later.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import time

import pytest

from api.services.lexi_pipeline_helpers import LOST_WORDS_RESPONSE, sanitize_lexi_response
from api.services.lexi_reply_stream import ReplyStreamer

from .test_lexi_stream_metrics import _state, _store, _stream_events, mock_db  # noqa: F401  (fixtures)

LEAK = "Squawk! I couldn't form a safe reply just now. Please try again."

CORPUS: list[tuple[str, str | None]] = [
    ("Great job! Your sentence is almost right.\n\nTry saying it again with *went* instead of go.", "en"),
    ("<think>The learner wrote go. Past tense needed.</think>\n\nYou should say **went** here, not go.", "en"),
    ('</think>\n\nThe correct sentence is: "She doesn\'t like coffee." Nice work today.', "en"),
    (
        "Here is a new word for you:\n```vocab\nword: resolve\npos: verb\nipa: /rɪˈzɒlv/\n"
        "meaning: to find a solution\nvi: giải quyết\nexample: We resolved the issue quickly.\n```\n"
        "Try using it in a sentence today.",
        "en",
    ),
    (
        "Close, but one change.\n```fix\nwrong: I am agree\nright: I agree\nwhy: agree is a verb here\n```\n"
        "Remember: **agree** never takes am.",
        "vi",
    ),
    ("Use **present perfect** for **experiences up to now** like this one, then compare it to past simple.", "en"),
    ("Chào bạn! بالتأكيد, chúng ta có thể luyện nói ngay bây giờ. Bắt đầu nhé!", "vi"),
    ("| Tense | Example |\n|---|---|\n| Past | I went |\n| Perfect | I have gone |\n\nWhich one fits?", "en"),
    ("Escaped \\* star and \\_ underscore stay plain, and   extra   spaces   collapse.", "en"),
    ("Bonjour ! Comment allez-vous , aujourd'hui ? Très bien ; merci .", "fr"),
    ("It is **really important to remember the rule and finish the sentence.", "en"),
    ("Here you go [JIT_SOFT_GRAPH]{\"v\": [1, 2], \"e\": [[1, 2]]} and the rest of the answer follows.", "en"),
    ('Start of the reply.\n{"v": [1, 2], "e": [[1, 2]]}\nThe end of the reply.', "en"),
    ("Use </think> as an example of an XML closing tag in this reply, then keep going for a while.", "en"),
    ("Ellipses... are fine. So are numbered steps:\n1. Read it\n2. Say it\n3. Write it down", "en"),
    ("   ", "en"),
    ("Short.", "en"),
    ("<think>only thinking, never an answer", "en"),
]


def _tokenizations(text: str) -> list[list[str]]:
    by_word = re.findall(r"\s*\S+|\s+", text)
    rng = random.Random(len(text))
    cuts, i = [], 0
    while i < len(text):
        step = rng.randint(1, 6)
        cuts.append(text[i:i + step])
        i += step
    return [by_word, list(text), cuts]


def _run(raw_tokens: list[str], language: str | None) -> tuple[str, list[str], list[str]]:
    streamer = ReplyStreamer(expected_language=language)
    seen: list[str] = []
    steps: list[str] = []
    for token in raw_tokens:
        seen.extend(streamer.feed(token))
        steps.append("".join(seen))
    final, tail = streamer.finish()
    return final, [*seen, *tail], steps


def _squash(text: str) -> str:
    return "".join(text.split())


@pytest.mark.parametrize("raw,language", CORPUS)
def test_the_kept_reply_is_the_cleanup_of_the_whole_text_for_any_tokenization(raw, language):
    expected = sanitize_lexi_response(raw.strip(), expected_language=language) if raw.strip() else ""
    for tokens in _tokenizations(raw):
        assert "".join(tokens) == raw
        final, _, _ = _run(tokens, language)
        assert final == expected


@pytest.mark.parametrize("raw,language", CORPUS)
def test_the_preview_only_ever_shows_a_prefix_of_what_is_kept(raw, language):
    for tokens in _tokenizations(raw):
        final, chunks, steps = _run(tokens, language)
        if final == LEAK:
            continue
        kept = _squash(final)
        for shown in steps:
            assert kept.startswith(_squash(shown)), (tokens, shown)
        assert _squash("".join(chunks)) == kept


@pytest.mark.parametrize("raw,language", CORPUS)
def test_every_chunk_keeps_the_word_by_word_shape(raw, language):
    _, chunks, _ = _run(list(raw), language)
    assert all(chunk.endswith(" ") for chunk in chunks)
    assert all(chunk.count(" ") == 1 for chunk in chunks if "\n" not in chunk and "  " not in chunk)


def test_a_fenced_block_is_never_shown_half_way():
    tokens = ["Here is a word:\n", "``", "`vocab\nword: ", "reso", "lve\npos: verb\n", "``", "`\nUse it ", "today, ok?"]
    final, chunks, steps = _run(tokens, "en")

    assert final.startswith("Here is a word:") and "```vocab" in final
    for shown in steps:
        assert shown.count("```") % 2 == 0
        assert "```vocab" not in shown or shown.count("```") == 2
    assert steps[0] and "```" not in steps[0]
    assert "```" not in steps[1] and "```" not in steps[2]
    assert chunks[0].startswith("Here")


def test_a_reasoning_block_split_across_tokens_never_leaks():
    tokens = ["<th", "ink>plan the ", "secret reply</th", "ink>Hello the", "re friend, how are you", " today?"]
    final, _, steps = _run(tokens, "en")

    assert final == "Hello there friend, how are you today?"
    for shown in steps:
        assert "<th" not in shown and "plan" not in shown and "secret" not in shown
    assert steps[-1]
    assert not steps[2]


def test_an_unclosed_reasoning_block_is_held_and_the_final_text_decides():
    final, chunks, steps = _run(["Sure. ", "<think>working it ", "out slowly here"], "en")

    assert final == "Sure. <think>working it out slowly here"
    assert all("<think" not in shown for shown in steps)
    assert "".join(chunks).startswith("Sure.")


def test_a_bold_phrase_is_held_until_it_closes():
    final, _, steps = _run(["Use ", "**present ", "perfect for ", "experiences** here, ", "please remember."], "en")

    assert final == "Use **present perfect for experiences** here, please remember."
    assert all(shown.count("**") % 2 == 0 for shown in steps)
    assert not any("**" in shown for shown in steps[:3])


def test_an_internal_context_leak_is_never_sent_and_the_apology_replaces_it():
    final, chunks, steps = _run(["Sure thing, ", "the answer is concept:", "grammar_past ", "and more ", "text here."], "en")

    assert final == LEAK
    assert all("concept" not in shown for shown in steps)
    assert "".join(chunks).startswith("Sure thing,")


def test_a_leak_that_arrives_first_still_streams_the_apology_as_before():
    final, chunks, _ = _run(["concept:grammar_past is ", "what I know."], "en")

    assert final == LEAK
    assert "".join(chunks) == LEAK + " "


def test_a_graph_payload_marker_freezes_the_preview_and_the_rest_comes_with_the_final_text():
    tokens = ["Here you go ", "and then ", "[JIT_SOFT_", 'GRAPH]{"v": [1], ', '"e": []} more words ', "follow after it."]
    final, chunks, steps = _run(tokens, "en")

    assert final == "Here you go and then more words follow after it."
    assert all("JIT" not in shown and '"v"' not in shown for shown in steps)
    assert _squash("".join(chunks)) == _squash(final)


def test_the_arabic_greeting_glitch_is_not_previewed_before_its_comma_arrives():
    tokens = ["Chào bạn! ", "بالتأكيد", ", chúng ta ", "có thể luyện nói ngay ", "bây giờ."]
    final, _, steps = _run(tokens, "vi")

    assert final == "Chào bạn! chúng ta có thể luyện nói ngay bây giờ."
    assert all("بالتأكيد" not in shown for shown in steps)


def test_a_preview_that_stops_matching_the_final_text_is_dropped_not_patched():
    streamer = ReplyStreamer(expected_language="en")
    streamer.feed("Hello there my friend, ")
    streamer.feed("how are you doing today? ")
    sent = streamer._sent
    assert sent
    streamer._sent = "Something else entirely"

    final, tail = streamer.finish()

    assert final == "Hello there my friend, how are you doing today?"
    assert tail == []


def test_blank_and_thinking_only_streams_send_nothing():
    for tokens in (["   ", " ", "\n"], ["<think>", "plan", "</think>", "  "]):
        streamer = ReplyStreamer(expected_language="en")
        assert [chunk for token in tokens for chunk in streamer.feed(token)] == []
        final, tail = streamer.finish()
        assert final in ("", LOST_WORDS_RESPONSE)
        assert "".join(tail).strip() == final


def test_small_steps_are_batched_after_the_first_chunk():
    streamer = ReplyStreamer(expected_language="en")
    assert streamer.feed("Hello there, ") == ["Hello "]
    assert streamer.feed("my ") == []
    assert streamer.feed("friend") == []
    assert streamer.feed(" and how are you ") == ["there, ", "my ", "friend ", "and ", "how ", "are "]


SNIPPETS = [
    "Great", "job", "the", "past simple", "**bold**", "**two words**", "*it*", "<think>plan it out</think>", "\n\n",
    "```fix\nwrong: a b\nright: c d\n```", "```vocab\nword: go\n```", " , ", "...", "Bonjour !", "hello", "مرحبا,",
    "\\*", "1.", "- item", "| a | b |", "ok?", "x  y", "(see)", "don't",
]


def test_random_replies_cut_at_random_places_never_show_more_than_the_cleanup_keeps():
    rng = random.Random(20261130)
    unchanged = 0
    for _ in range(400):
        raw = " ".join(rng.choice(SNIPPETS) for _ in range(rng.randint(3, 30)))
        language = rng.choice(["en", "vi", "fr", None])
        tokens, i = [], 0
        while i < len(raw):
            step = rng.choice([1, 2, 3, 5, 9])
            tokens.append(raw[i:i + step])
            i += step
        final, chunks, steps = _run(tokens, language)
        expected = sanitize_lexi_response(raw.strip(), expected_language=language) if raw.strip() else ""
        assert final == expected
        if final in (LEAK, LOST_WORDS_RESPONSE):
            continue
        kept = _squash(final)
        assert all(kept.startswith(_squash(shown)) for shown in steps), raw
        assert _squash("".join(chunks)) in kept
        unchanged += _squash("".join(chunks)) == kept
    assert unchanged >= 380


@pytest.mark.asyncio
async def test_the_first_chunk_goes_out_while_the_model_is_still_generating(mock_db, monkeypatch):  # noqa: F811
    order: list[str] = []
    words = "Great question! Let us look at the past simple and the present perfect together today.".split(" ")

    async def slow_tokens():
        for i, word in enumerate(words):
            order.append(f"token:{i}")
            yield word + (" " if i < len(words) - 1 else "")
            await asyncio.sleep(0.01)

    started = time.perf_counter()
    first_chunk_at = last_token_at = None
    events = []
    async for event in _stream_events(_state(), mock_db, monkeypatch, [], tokens=slow_tokens()):
        events.append(event)
        if event.startswith("event: chunk") and first_chunk_at is None:
            first_chunk_at = time.perf_counter() - started
            order.append("first_chunk")
        if event.startswith("event: done"):
            last_token_at = time.perf_counter() - started

    assert order.index("first_chunk") < order.index(f"token:{len(words) - 1}")
    assert first_chunk_at < last_token_at - 0.05
    done = json.loads(next(e for e in events if e.startswith("event: done")).split("data: ", 1)[1])
    assert done["lexi_response"] == " ".join(words)
    chunks = [json.loads(e.split("data: ", 1)[1])["text"] for e in events if e.startswith("event: chunk")]
    assert "".join(chunks).strip() == done["lexi_response"]
    assert done["metadata"]["first_chunk_ms"] < done["metadata"]["reply_ms"]
    assert done["metadata"]["ttft_ms"] <= done["metadata"]["first_chunk_ms"]


@pytest.mark.asyncio
async def test_the_miss_path_adds_no_pause_between_chunks(mock_db, monkeypatch):  # noqa: F811
    tokens = ["word%d " % i for i in range(60)]
    started = time.perf_counter()
    count = 0
    async for event in _stream_events(_state(), mock_db, monkeypatch, [], tokens=tokens):
        count += event.startswith("event: chunk")
    assert count == 60
    assert time.perf_counter() - started < 0.012 * 60


@pytest.mark.asyncio
async def test_a_failure_mid_generation_still_ends_in_the_safe_reply(mock_db, monkeypatch):  # noqa: F811
    async def broken():
        yield "Hello there my friend, "
        yield "how are you "
        raise RuntimeError("provider died")

    events = [event async for event in _stream_events(_state(), mock_db, monkeypatch, [], tokens=broken())]
    done = json.loads(next(e for e in events if e.startswith("event: done")).split("data: ", 1)[1])

    assert done["lexi_response"].startswith("Squawk! I'm temporarily unavailable")
    assert done["metadata"]["model_used"] == "trace-cag_safe_response"
