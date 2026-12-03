"""Idempotent seed for LexiLingo Learning Effectiveness Pre-test & Post-test exams.

Creates 30 Pre-test and 30 Post-test questions — per concept one four-option MCQ
and one typed item that cannot be guessed — tagged ``concept_id:<id>``,
``eval_form:pre|post`` and ``eval_format:mcq|typed``, plus two TestExam rows:
  - "LexiLingo Learning Evaluation — Pre-test v1"
  - "LexiLingo Learning Evaluation — Post-test v1"

Safe on a populated database: never deletes existing questions or alters unrelated exams.

The items are a held-out measurement instrument, so they are stored
``is_active=False`` and the papers ``is_published=False``. Published, a B1 paper
was picked by ``level_exam_service`` as the B1 section of the promotion exam
(exactly five B1 items = one section), and active items joined every level's
question pool — learners would have practised the Post-test before sitting it.
A re-run withdraws rows an earlier version of this script left live.

Run:
    cd backend-service
    venv/bin/python3 -m scripts.seed_learning_eval_exams
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.content import QuestionItem, TestExam
from app.services.learning_effectiveness_eval import (
    ISOMORPHIC_CONCEPT_PAIRS,
    POST_TEST_TITLE,
    PRE_TEST_TITLE,
    PRODUCTION_ITEMS,
)


async def seed_learning_eval_exams(session: AsyncSession) -> dict[str, int]:
    existing_prompts_res = await session.execute(select(QuestionItem.prompt, QuestionItem.id))
    prompt_to_id = {row[0]: str(row[1]) for row in existing_prompts_res.all()}

    pre_ids: list[str] = []
    post_ids: list[str] = []
    inserted_questions = 0

    for pair in ISOMORPHIC_CONCEPT_PAIRS:
        typed_pre, typed_post = PRODUCTION_ITEMS[pair.concept_id]
        for form, prompt, question_type, options, answer, fmt in (
            ("pre", pair.pre_prompt, "mcq", list(pair.pre_options), pair.pre_answer, "mcq"),
            ("pre", typed_pre.prompt, "fill_blank", None,
             {"accepted": list(typed_pre.accepted), "prefix": typed_pre.prefix}, "typed"),
            ("post", pair.post_prompt, "mcq", list(pair.post_options), pair.post_answer, "mcq"),
            ("post", typed_post.prompt, "fill_blank", None,
             {"accepted": list(typed_post.accepted), "prefix": typed_post.prefix}, "typed"),
        ):
            qid = prompt_to_id.get(prompt)
            if qid is None:
                q = QuestionItem(
                    prompt=prompt,
                    question_type=question_type,
                    options=options,
                    answer=answer,
                    explanation=pair.explanation,
                    difficulty_level=pair.cefr_level,
                    tags=[
                        "learning_eval",
                        f"eval_form:{form}",
                        f"eval_format:{fmt}",
                        f"concept_id:{pair.concept_id}",
                        f"skill:{pair.skill}",
                    ],
                    is_active=False,
                )
                session.add(q)
                await session.flush()
                qid = str(q.id)
                prompt_to_id[prompt] = qid
                inserted_questions += 1

            if form == "pre":
                pre_ids.append(qid)
            else:
                post_ids.append(qid)

    created_exams = 0
    withdrawn = 0
    for title, qids, desc in (
        (
            PRE_TEST_TITLE,
            pre_ids,
            "Isomorphic 15-concept baseline pre-test for measuring normalized learning gain (Hake's g).",
        ),
        (
            POST_TEST_TITLE,
            post_ids,
            "Isomorphic 15-concept post-test aligned 1:1 with Pre-test v1 concepts.",
        ),
    ):
        res = await session.execute(select(TestExam).where(TestExam.title == title))
        exam = res.scalar_one_or_none()
        if exam is None:
            exam = TestExam(
                title=title,
                description=desc,
                level="B1",
                duration_minutes=20,
                passing_score=70,
                question_ids=qids,
                is_published=False,
            )
            session.add(exam)
            created_exams += 1
        else:
            if exam.question_ids != qids:
                exam.question_ids = qids
            if exam.is_published:
                exam.is_published = False
                withdrawn += 1

    own_ids = set(pre_ids) | set(post_ids)
    for question in (await session.execute(select(QuestionItem).where(QuestionItem.is_active.is_(True)))).scalars():
        if str(question.id) in own_ids and "learning_eval" in (question.tags or []):
            question.is_active = False
            withdrawn += 1

    await session.commit()
    return {
        "inserted_questions": inserted_questions,
        "created_exams": created_exams,
        "pre_question_count": len(pre_ids),
        "post_question_count": len(post_ids),
        "withdrawn_from_live_pools": withdrawn,
    }


async def _main() -> None:
    async with AsyncSessionLocal() as session:
        summary = await seed_learning_eval_exams(session)
        print("Seeded Learning Evaluation Exams:", summary)


if __name__ == "__main__":
    asyncio.run(_main())
