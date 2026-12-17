"""Orders a level's words by how close they are to the course topic."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence

from api.models.content_agent import NormalizedSourceRecord, PartOfSpeech

# (topic, words) -> one similarity per word, higher is closer.
Scorer = Callable[[str, Sequence[str]], Sequence[float]]

_FUNCTION_WORDS = frozenset(
    {
        PartOfSpeech.PRONOUN,
        PartOfSpeech.PREPOSITION,
        PartOfSpeech.CONJUNCTION,
        PartOfSpeech.INTERJECTION,
    }
)


class TopicModelUnavailable(RuntimeError):
    """No real embedding model, so words cannot be matched to a topic."""


def one_per_word(
    records: Sequence[NormalizedSourceRecord],
) -> list[NormalizedSourceRecord]:
    first: dict[str, NormalizedSourceRecord] = {}
    for record in records:
        first.setdefault((record.word or "").casefold(), record)
    return list(first.values())


def rank_words(
    records: Sequence[NormalizedSourceRecord],
    topic: str,
    scorer: Scorer,
) -> list[NormalizedSourceRecord]:
    """Content words, those the seed itself files under the topic first, then by similarity."""
    candidates = [r for r in records if r.part_of_speech not in _FUNCTION_WORDS]
    filed = [r for r in candidates if r.declared_topic == topic]
    rest = [r for r in candidates if r.declared_topic != topic]
    scores = scorer(topic.replace("_", " "), [r.word or "" for r in rest]) if rest else []
    ranked = sorted(
        zip(scores, rest, strict=True),
        key=lambda pair: (-pair[0], pair[1].word or "", pair[1].record_id),
    )
    return one_per_word([*filed, *(record for _, record in ranked)])


async def live_scorer() -> Scorer:
    """The embedding model chat retrieval already uses; never a second copy."""
    try:
        from api.services.trace_cag.retrieve import _get_retrieval_v3

        embedder = (await _get_retrieval_v3()).embedder
        # `_load_model`, not `embed_texts`: the latter may call a cloud API once per word.
        model = await asyncio.to_thread(embedder._load_model)
    except Exception as exc:
        raise TopicModelUnavailable(f"embedding model unavailable: {exc}") from exc
    if model is None:
        raise TopicModelUnavailable("embedding model unavailable (hash fallback)")

    def score(topic: str, words: Sequence[str]) -> list[float]:
        vectors = model.encode([topic, *words], normalize_embeddings=True, batch_size=128)
        return (vectors[1:] @ vectors[0]).tolist()

    return score
