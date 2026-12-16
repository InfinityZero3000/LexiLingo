"""Lexi must never open a reply with a reasoning tag.

Qwen3 answers a `/no_think` prompt by emitting an *empty* reasoning block, so
only the closing tag reaches the response. The paired `<think>…</think>` pattern
cannot match an unpaired closing tag — measured on `lexilingo-qwen3-1.7b`, the
model `OLLAMA_MODEL` names as the fallback provider when Groq is unavailable.
"""

from api.services.lexi_pipeline_helpers import (
    sanitize_lexi_response,
    strip_rich_fences_for_tts,
)


def test_unpaired_closing_tag_is_stripped():
    raw = '</think>\n\nThe correct sentence is: "She doesn\'t like coffee."'
    assert sanitize_lexi_response(raw).startswith("The correct sentence")


def test_paired_reasoning_block_is_still_removed():
    cleaned = sanitize_lexi_response("<think>long ramble</think>\n\nHello there friend.")
    assert "ramble" not in cleaned
    assert cleaned.startswith("Hello there")


def test_ordinary_reply_is_untouched():
    reply = 'Great job! Try "She doesn\'t like coffee." next time.'
    assert sanitize_lexi_response(reply).startswith("Great job")


def test_closing_tag_mid_reply_is_left_alone():
    """Only a leading orphan is an artifact; anything else is the model's text."""
    reply = "Use </think> as an example of an XML closing tag."
    assert "</think>" in sanitize_lexi_response(reply)


def test_vietnamese_reply_drops_accidental_arabic_name_token():
    reply = "Chào bạn! بالتأكيد, chúng ta có thể luyện nói ngay bây giờ."

    assert sanitize_lexi_response(reply, expected_language="vi") == (
        "Chào bạn! chúng ta có thể luyện nói ngay bây giờ."
    )


def test_non_latin_reply_is_preserved_outside_latin_ui_languages():
    reply = "مرحباً! كيف يمكنني مساعدتك؟"

    assert sanitize_lexi_response(reply, expected_language="ar") == reply


def test_requested_arabic_is_preserved_for_a_vietnamese_learner():
    reply = "Từ مرحباً có nghĩa là xin chào."

    assert sanitize_lexi_response(
        reply,
        expected_language="vi",
    ) == reply


def test_strip_rich_fences_for_tts_keeps_natural_prose_only():
    reply = (
        "Here is the **Present Simple** rule:\n"
        "```grammar\n"
        "title: Present Simple\n"
        "formula: [I / You / We / They] + [like]\n"
        "formula2: [He / She / It] + [likes]\n"
        "```\n"
        "Try making your own sentence!"
    )
    spoken = strip_rich_fences_for_tts(reply)
    assert "formula2" not in spoken
    assert "Here is the **Present Simple** rule:" in spoken
    assert "Try making your own sentence!" in spoken


def test_strip_rich_fences_for_tts_drops_chart_json_even_without_prose():
    only_chart = '```chart\n{"type":"bar","labels":["A"],"series":[{"name":"XP","values":[5]}]}\n```'
    assert strip_rich_fences_for_tts(only_chart) == ""


def test_tts_fix_card_speaks_only_correction_and_explanation():
    spoken = strip_rich_fences_for_tts(
        "```fix\nwrong: She go to work\nright: She goes to work\nwhy: Third person singular\n```"
    )
    assert "She go to work" not in spoken
    assert "She goes to work" in spoken
    assert "Third person singular" in spoken
    assert "right:" not in spoken


def test_tts_grammar_skips_formulas_and_wrong_examples_but_keeps_repeated_rights():
    spoken = strip_rich_fences_for_tts(
        "```grammar\ntitle: Thì hiện tại\nformula: [Verb + s]\nformula2: [V3]\n"
        "right: She sings\nright: He sings\nwrong: She sing badly\n"
        "example: It rains\ntip: Add s\n```"
    )
    for phrase in ("Thì hiện tại", "She sings", "He sings", "It rains", "Add s"):
        assert phrase in spoken
    for hidden in ("She sing badly", "Verb", "V3", "formula"):
        assert hidden not in spoken


def test_tts_unsafe_or_unfinished_card_never_leaks_into_speech():
    assert strip_rich_fences_for_tts("```fix\nwrong: He like music\n```") == ""
    assert strip_rich_fences_for_tts("Try again.\n```fix\nwrong: He like music") == "Try again."
    assert strip_rich_fences_for_tts("```grammar\nwrong: He like music") == ""


def test_tts_multiple_cards_keep_useful_values_but_skip_technical_fields():
    spoken = strip_rich_fences_for_tts(
        "```vocab\nword: apple\npos: noun\nipa: /æpəl/\nmeaning: a fruit\n```\n"
        "```compare\nleft: Make | create | make tea\nright: Do | perform | do work\n```\n"
        "```steps\nRead | Read slowly\n```\n"
        "```callout\nwarning\nRemember this rule.\n```"
    )
    for phrase in ("apple", "a fruit", "make tea", "do work", "Read slowly", "Remember this rule"):
        assert phrase in spoken
    for hidden in ("noun", "/æpəl/", "warning", "|", "```"):
        assert hidden not in spoken


def test_tts_numbered_examples_match_the_grammar_card():
    text = "```Grammar\r\nright1: I go\r\nexample2: She goes\r\nwrong1: She go\r\n```"
    assert strip_rich_fences_for_tts(text) == "I go. She goes"
