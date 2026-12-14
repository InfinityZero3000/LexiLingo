"""Validation shared by the preview and write paths. Nothing from a preview is trusted."""

import hashlib
import hmac
import json
import re
import unicodedata
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from spellchecker import SpellChecker

from app.core.config import settings
from app.models.course import exercise_shape_problems

from . import catalog
from .adapters import MAX_ROWS

ShortText = Annotated[str, Field(max_length=300)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Row(StrictModel):
    unit: str = Field(max_length=255)
    lesson: str = Field(max_length=255)
    question: str = Field(max_length=1200)
    answer: str = Field(max_length=300)
    options: list[ShortText] = Field(default_factory=list, max_length=6)
    explanation: str = Field(default="", max_length=1500)
    reading: str = Field(default="", max_length=25000)


class Submission(StrictModel):
    title: str = Field(min_length=1, max_length=255)
    level: Literal["A1", "A2", "B1", "B2", "C1", "C2"]
    source: str = Field(min_length=3, max_length=500)
    credit: str = Field(min_length=2, max_length=300)
    license: str = Field(min_length=2, max_length=2000)
    rows: list[Row] = Field(min_length=1, max_length=MAX_ROWS)


class Reviewed(StrictModel):
    course: Submission
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    answers: list[ShortText] = Field(max_length=MAX_ROWS)
    acknowledged: list[int] = Field(max_length=MAX_ROWS)
    rights: bool


@lru_cache(maxsize=1)
def dictionary():
    checker = SpellChecker(language="en")
    checker.word_frequency.load_words(
        ["maths", "apologised", "leant", "dreamt", "lexilingo"]
    )
    return checker


def norm(text):
    return " ".join(
        unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split()
    )


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def unsafe(value):
    return bool(re.search(r"<[^<>]*>|[\ud800-\udfff]", value)) or any(
        unicodedata.category(c) in ("Cc", "Cf") and c not in "\n\r\t" for c in value
    )


@lru_cache(maxsize=1)
def _reference_answers():
    """Spot a changed key when the prompt matches a pinned exercise."""
    return {
        norm(ex["question"]): norm(ex["correct_answer"])
        for course in catalog()
        for unit in course["units"]
        for lesson in unit["lessons"]
        for ex in lesson["exercises"]
    }


def _issues(row):
    errors = []
    if not all([row.unit, row.lesson, row.question, row.answer]):
        errors.append("Thiếu chương, bài, câu hỏi hoặc đáp án.")
    if any(
        unsafe(v)
        for v in [
            row.unit,
            row.lesson,
            row.question,
            row.answer,
            *row.options,
            row.explanation,
            row.reading,
        ]
    ):
        errors.append("Có HTML, ký tự ẩn hoặc ký tự điều khiển.")
    if not re.search("[a-zA-Z]", row.question.replace("{blank}", "")):
        errors.append("Câu hỏi thiếu nội dung tiếng Anh.")
    if re.search(r"\{blank\}|_{2,}", row.reading):
        errors.append("Đoạn đọc không được chứa chỗ trống chưa xử lý.")
    if row.question.count("{blank}") > 1 or re.search(
        r"[{}]|_{2,}", row.question.replace("{blank}", "")
    ):
        errors.append("Chỉ dùng một vị trí {blank}.")
    if any(re.search(r"\{blank\}|_{2,}", s) for s in row.options):
        errors.append("Lựa chọn còn chứa chỗ trống.")
    if row.options:
        choices = {norm(x) for x in row.options}
        if (
            not 2 <= len(row.options) <= 6
            or "" in choices
            or len(choices) != len(row.options)
        ):
            errors.append("Cần 2–6 lựa chọn khác nhau, không trống, tối đa 300 ký tự.")
        if row.options.count(row.answer) != 1:
            errors.append("Đáp án phải khớp chính xác một lựa chọn.")
    elif (
        row.question.count("{blank}") != 1
        or re.search(r"[/|;]", row.answer)
        or not re.search("[a-zA-Z]", row.answer)
    ):
        errors.append("Điền từ cần đúng một {blank} và một đáp án duy nhất.")
    if re.search(
        r"\b(?:teh|recieve|thier|becuase|enviroment|definately|alot|seperate|untill|occured)\b",
        row.answer,
        re.I,
    ):
        errors.append("Đáp án chứa lỗi chính tả phổ biến. Hãy kiểm tra và sửa.")
    expected = _reference_answers().get(norm(row.question))
    if expected and norm(row.answer) != expected:
        errors.append("Đáp án khác với bài tập cùng câu hỏi trong kho đã đối chiếu.")
    if not errors:
        errors.extend(exercise_shape_problems(exercise(row)))
    return errors


def exercise(row):
    item = {
        "question": f"{row.reading}\n\n{row.question}" if row.reading else row.question,
        "correct_answer": row.answer,
        "ui_type": "multiple_choice" if row.options else "fill_in_the_blank",
    }
    if row.options:
        if row.reading:
            item["ui_type"] = "reading_comprehension"
        item["options"] = [
            {"id": str(i), "text": word} for i, word in enumerate(row.options)
        ]
    if row.explanation:
        item["explanation"] = row.explanation
    return item


def inspect_course(course: Submission):
    errors, warnings = [], []
    serialized = course.model_dump_json().encode()
    if len(serialized) > 2_000_000:
        raise ValueError("Khóa học sau chuẩn hóa vượt 2 MB.")
    if any(
        unsafe(x) for x in [course.title, course.source, course.credit, course.license]
    ):
        raise ValueError("Thông tin nguồn hoặc tiêu đề chứa ký tự không hợp lệ.")
    seen = {}
    readings = {}
    counts = {}
    checker = dictionary()
    for n, row in enumerate(course.rows, 1):
        problems = _issues(row)
        key = (norm(row.reading), norm(row.question))
        if key in seen:
            problems.append(f"Trùng câu {seen[key]}, kiểm tra lại cả đáp án.")
        seen[key] = n
        group = (row.unit, row.lesson)
        counts[group] = counts.get(group, 0) + 1
        if counts[group] > 50:
            problems.append("Quá 50 câu trong một bài. Hãy tách thành bài khác.")
        if group in readings and readings[group] != row.reading:
            problems.append(
                "Các câu cùng bài cần dùng chung đoạn đọc. Hãy tách bài hoặc bổ sung đoạn đọc."
            )
        readings[group] = row.reading
        text = " ".join(
            [row.question, row.answer, *row.options, row.explanation, row.reading]
        )
        words = re.findall(r"[A-Za-z]+", text.replace("{blank}", " "))
        unknown = sorted(checker.unknown(w for w in words if len(w) > 2))
        if len(unknown) > 15:
            problems.append("Quá nhiều từ cần xác minh. Hãy sửa hoặc chia nhỏ văn bản.")
        if unknown:
            warnings.append(
                {
                    "row": n,
                    "message": "Kiểm tra chính tả hoặc tên riêng: "
                    + ", ".join(unknown[:15]),
                }
            )
        if problems:
            errors.append({"row": n, "message": " ".join(problems)})
    return {
        "errors": errors,
        "warnings": warnings,
        "digest": hmac.digest(
            settings.SECRET_KEY.encode(), b"course-check-v1:" + serialized, "sha256"
        ).hex(),
    }


def checked_item(review: Reviewed):
    course = review.course
    report = inspect_course(course)
    if report["errors"] or not hmac.compare_digest(review.digest, report["digest"]):
        raise ValueError("Dữ liệu lỗi hoặc đã thay đổi. Hãy kiểm tra lại.")
    if not review.rights:
        raise ValueError("Chưa xác nhận quyền sử dụng học liệu.")
    if {w["row"] for w in report["warnings"]} != set(review.acknowledged):
        raise ValueError("Chưa duyệt hết cảnh báo chính tả.")
    if len(review.answers) != len(course.rows):
        raise ValueError("Cần đối chiếu đáp án từng câu.")
    units = {}
    for n, (row, answer) in enumerate(zip(course.rows, review.answers, strict=True), 1):
        if not answer or answer != row.answer:
            raise ValueError(f"Câu {n}: đáp án đối chiếu không khớp khóa gốc.")
        lessons = units.setdefault(row.unit, {})
        lesson = lessons.setdefault(row.lesson, {"title": row.lesson, "exercises": []})
        if row.reading:
            lesson["description"] = row.reading
        lesson["exercises"].append(exercise(row))
    return {
        "key": "upload-"
        + fingerprint(
            sorted((norm(row.reading), norm(row.question)) for row in course.rows)
        ),
        "title": course.title,
        "level": course.level,
        "credit": course.credit,
        "source": course.source,
        "license": course.license,
        "digest": report["digest"],
        "units": [
            {"title": name, "lessons": list(lessons.values())}
            for name, lessons in units.items()
        ],
    }
