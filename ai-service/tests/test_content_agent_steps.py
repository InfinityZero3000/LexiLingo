"""One lesson per generate call, and word suggestions."""

import pytest

from api.models.content_agent import (
    ContentAgentArtifact,
    GenerationProgress,
    GenerationRequest,
    SuggestWordsRequest,
)
from api.services.content_agent.adapters import normalize_source_records
from api.services.content_agent.generator import DeterministicCourseGenerator
from api.services.content_agent.service import ContentAgentService
from api.services.content_agent.store import ContentAgentStore, JobBusy


def _rows(count=24):
    return [
        {
            "record_id": f"upload:{index}",
            "word": f"word{index:02d}",
            "part_of_speech": "noun",
            "declared_cefr": "A1",
            "definition": f"Meaning number {index}",
        }
        for index in range(count)
    ]


def _request(**extra):
    return GenerationRequest(
        levels=["A1"], units_per_course=1, lessons_per_unit=3, words_per_lesson=8, **extra
    )


class _Counting(DeterministicCourseGenerator):
    def __init__(self):
        super().__init__()
        self.written = []
        self.fail_once = False

    async def generate_lesson(self, planned_lesson, request, spares):
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("provider down")
        self.written.append(planned_lesson.order_index)
        return await super().generate_lesson(planned_lesson, request, spares)


async def _service(generator=None, **kwargs):
    store = ContentAgentStore(ttl_seconds=60, max_records=100)
    await store.append("job-1", normalize_source_records(_rows(), source_name="admin_upload"))
    return store, ContentAgentService(store=store, generator=generator, **kwargs)


@pytest.mark.asyncio
async def test_each_call_writes_one_lesson_and_a_failure_keeps_the_finished_ones():
    generator = _Counting()
    _, service = await _service(generator)

    first = await service.generate("job-1", _request())
    generator.fail_once = True
    with pytest.raises(RuntimeError, match="provider down"):
        await service.generate("job-1", _request())
    second = await service.generate("job-1", _request())
    last = await service.generate("job-1", _request())
    again = await service.generate("job-1", _request())

    assert first == GenerationProgress(done=1, total=3)
    assert second == GenerationProgress(done=2, total=3)
    assert isinstance(last, ContentAgentArtifact) and again == last
    assert len(last.courses[0].units[0].lessons) == 3
    assert len(generator.written) == 3


@pytest.mark.asyncio
async def test_a_job_already_generating_refuses_a_second_request():
    store, service = await _service()

    async with store.lock("job-1"):
        with pytest.raises(JobBusy):
            await service.generate("job-1", _request())


@pytest.mark.asyncio
async def test_delete_forgets_the_progress():
    store, service = await _service()
    await service.generate("job-1", _request())

    await service.delete("job-1")

    assert await store.get_state("job-1") is None


@pytest.mark.asyncio
async def test_suggested_words_are_ordered_by_the_topic():
    async def factory():
        return lambda topic, words: [1.0 if word in {"word05", "word09"} else 0.0 for word in words]

    _, service = await _service(scorer_factory=factory)

    reply = await service.suggest_words(
        SuggestWordsRequest(level="A1", topic_focus=["job interview"], count=3, records=_rows()),
        storage=None,
    )

    assert [item.word for item in reply.words] == ["word05", "word09", "word00"]
    assert reply.available == 24


@pytest.mark.asyncio
async def test_suggested_words_work_without_topic_focus():
    called = False

    async def factory():
        nonlocal called
        called = True
        raise AssertionError("scorer should not be invoked when topic_focus is empty")

    _, service = await _service(scorer_factory=factory)

    reply = await service.suggest_words(
        SuggestWordsRequest(level="A1", topic_focus=[], count=4, records=_rows()),
        storage=None,
    )

    assert not called
    assert len(reply.words) == 4
    assert reply.available == 24


@pytest.mark.asyncio
async def test_suggested_words_respect_confidence_threshold():
    rows = _rows()
    for row in rows[:4]:
        row["classification_confidence"] = 0.6
    _, service = await _service()

    reply = await service.suggest_words(
        SuggestWordsRequest(
            level="A1",
            topic_focus=[],
            count=24,
            confidence_threshold=0.75,
            records=rows,
        ),
        storage=None,
    )

    suggested = {item.word for item in reply.words}
    assert suggested.isdisjoint({row["word"] for row in rows[:4]})
    assert reply.available == 20
