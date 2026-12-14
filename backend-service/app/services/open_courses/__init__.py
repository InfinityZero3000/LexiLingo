"""Offline catalog. Only a catalog key crosses the write boundary."""

from itertools import groupby
from pathlib import Path
from random import Random
from uuid import NAMESPACE_URL, uuid5

from app.models.course import Course, Lesson, Unit
from app.services.content_evidence import build_provenance

ROOT = Path(__file__).parent
BOOK = "https://github.com/sazardev/english-from-zero-to-fluent/tree/714b2212b9ab1d95eb220eca0033d681ca7c9212/book"
VERBS = "https://github.com/brauliodiez/irregular-verbs-english-json/blob/72a04398e3ae45d88398aaec033a2a5c334ecf53/verbs-es.json"


def course_id(key):
    return uuid5(NAMESPACE_URL, f"https://lexilingo.me/open-courses/{key}")


def _rows(filename):
    return [
        line.split("\t")
        for line in (ROOT / filename).read_text(encoding="utf8").splitlines()
    ]


def _unit(title, exercises):
    # Balance the final lesson so it never contains just one leftover question.
    count = (len(exercises) + 9) // 10
    lessons = []
    for i in range(count):
        start = i * len(exercises) // count
        end = (i + 1) * len(exercises) // count
        lessons.append(
            {"title": f"{title} · {i + 1}", "exercises": exercises[start:end]}
        )
    return {"title": title, "lessons": lessons}


def _verbs():
    rows = _rows("verbs.tsv")
    for column, title in [(1, "Past simple"), (2, "Past participle")]:
        exercises = []
        for base, past, participle in rows:
            answer = past if column == 1 else participle
            rng = Random(f"{title}:{base}")
            choices = list(dict.fromkeys([answer, base, past, participle]))
            pool = sorted({row[column] for row in rows} - set(choices))
            choices.extend(rng.sample(pool, 4 - len(choices)))
            rng.shuffle(choices)
            exercises.append(
                {
                    "ui_type": "multiple_choice",
                    "question": f"Choose the {title.lower()} of “{base}”.",
                    "options": [
                        {"id": str(i), "text": word} for i, word in enumerate(choices)
                    ],
                    "correct_answer": answer,
                    "explanation": f"{base} → {past} → {participle}",
                }
            )
        yield _unit(title, exercises)


def catalog():
    groups = {"prepositions": [], "grammar": []}
    for (chapter, title), rows in groupby(
        _rows("practice.tsv"), lambda row: tuple(row[:2])
    ):
        exercises = [
            {
                "ui_type": "fill_in_the_blank",
                "question": question,
                "correct_answer": answer,
            }
            for _, _, question, answer in rows
        ]
        groups["prepositions" if chapter == "08" else "grammar"].append(
            _unit(title, exercises)
        )

    result = []
    for key, title, level, units in [
        ("verbs", "English irregular verbs", "A2", list(_verbs())),
        ("prepositions", "Prepositions in context", "B1", groups["prepositions"]),
        ("grammar", "Conditionals and passive voice", "B2", groups["grammar"]),
    ]:
        verbs = key == "verbs"
        license_name = "LICENSE-verbs" if verbs else "LICENSE-grammar"
        result.append(
            {
                "key": key,
                "title": title,
                "level": level,
                "units": units,
                "source": VERBS if verbs else BOOK,
                "credit": (
                    "Braulio Diez · Irregular Verbs"
                    if verbs
                    else "Omar Flores · English from Zero to Fluent"
                ),
                "license": (ROOT / license_name).read_text(encoding="utf8"),
            }
        )
    return result


def build_draft(item):
    cid = course_id(item["key"])
    uploaded = "digest" in item
    license_label = item["license"] if uploaded else "MIT"
    course = Course(
        id=cid,
        title=item["title"],
        language="en",
        level=item["level"],
        skill=None if uploaded else "grammar",
        description=f'{item["credit"]} ({license_label})\n{item["source"]}',
        tags=["practice", "file-import"] if uploaded else ["grammar", "open-course"],
        is_published=False,
        total_lessons=0,
        total_xp=0,
    )
    for i, group in enumerate(item["units"]):
        unit = Unit(
            title=group["title"], order_index=i, total_lessons=len(group["lessons"])
        )
        course.units.append(unit)
        for j, lesson in enumerate(group["lessons"]):
            content = {
                "provenance": build_provenance("import"),
                "source": item["source"],
                "license": item["license"],
                "exercises": [
                    {**ex, "id": str(uuid5(cid, f"{i}/{j}/{k}"))}
                    for k, ex in enumerate(lesson["exercises"])
                ],
            }
            if uploaded:
                content["import_review"] = {
                    "checked_by": item["checked_by"],
                    "digest": item["digest"],
                    "credit": item["credit"],
                    "rights_confirmed": True,
                }
            unit.lessons.append(
                Lesson(
                    course_id=cid,
                    title=lesson["title"],
                    description=lesson.get("description"),
                    order_index=j,
                    lesson_type="practice",
                    xp_reward=10,
                    review_status="needs_review",
                    content=content,
                )
            )
            course.total_lessons += 1
            course.total_xp += 10
    return course
