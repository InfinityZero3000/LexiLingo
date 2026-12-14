"""Convert source files to editable rows. Never execute source markup."""

import csv
import io
import json
import re
from pathlib import Path

from .cartridge import parse_cartridge

MAX_ROWS = 500
COLUMNS = ("unit", "lesson", "question", "answer", "options", "explanation", "reading")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Trùng trường JSON: {key[:60]}")
        result[key] = value
    return result


def _gym(topic):
    title = topic.get("title")
    questions = topic["questions"]
    if (
        not isinstance(title, str)
        or len(title) > 249
        or not isinstance(questions, list)
    ):
        raise ValueError("Cần title và danh sách questions của Grammar Gym.")
    for i, card in enumerate(questions, 1):
        if not isinstance(card, dict) or card.get("type") not in ("mc", "fill"):
            raise ValueError(f"Câu {i}: chỉ nhận mc hoặc fill.")
        choices = card.get("options", [])
        answer = card.get("answer")
        if card["type"] == "fill":
            if choices or not isinstance(answer, list) or not answer:
                raise ValueError(f"Câu {i}: fill cần mảng answer và không có options.")
            # Preserve variants for correction. Validation rejects them until rewritten.
            if not all(isinstance(a, str) for a in answer):
                raise ValueError(f"Câu {i}: đáp án phải là văn bản.")
            answer = " / ".join(answer)
        elif not choices:
            raise ValueError(f"Câu {i}: mc thiếu lựa chọn.")
        yield dict(
            unit=title,
            lesson=f"{title} · {(i-1)//10+1}",
            question=card.get("q"),
            options=choices,
            answer=answer,
            explanation=card.get("why", ""),
        )


def _mdx(text):
    title = ""
    block = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        if line.startswith("## "):
            block = line[3:].strip()
        if max(len(title), len(block)) > 255:
            raise ValueError("Tiêu đề MDX quá dài.")
        if line.startswith("|") and " · Completa:" in line:
            cells = line.strip().split("|")
            if len(cells) != 4 or not title or not block:
                raise ValueError(
                    "Bảng MDX cần tiêu đề chương, mục và hai cột cue, answer."
                )
            cue = cells[1].split(" · Completa:")[0].strip()
            yield dict(
                unit=title,
                lesson=block,
                question=cue.replace("\u200b", "{blank}"),
                answer=cells[2].strip(),
            )


def _table(text, delimiter):
    reader = csv.DictReader(
        io.StringIO(text, newline=""), delimiter=delimiter, strict=True
    )
    keys = reader.fieldnames or []
    if (
        len(keys) != len(set(keys))
        or set(keys) - set(COLUMNS)
        or not set(COLUMNS[:4]) <= set(keys)
    ):
        raise ValueError("Sai tiêu đề bảng. Hãy dùng tệp CSV mẫu.")
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"Dòng {reader.line_num}: số cột không khớp.")
        if row.get("options"):
            row["options"] = [part.strip() for part in row["options"].split("|")]
        else:
            row["options"] = []
        yield row


def parse_file(name: str, data: bytes):
    suffix = Path(name).suffix.lower()
    if suffix in (".imscc", ".zip", ".xml"):
        rows = parse_cartridge(data, xml_only=suffix == ".xml")
    else:
        text = data.decode("utf-8-sig")
        if suffix == ".json":
            payload = json.loads(text, object_pairs_hook=_unique)
            if isinstance(payload, dict) and "questions" in payload:
                rows = _gym(payload)
            elif isinstance(payload, list):
                rows = payload
            else:
                raise ValueError("Cần JSON Grammar Gym hoặc mảng các dòng theo mẫu.")
        elif suffix in (".csv", ".tsv"):
            rows = _table(text, "," if suffix == ".csv" else "\t")
        elif suffix == ".mdx":
            rows = _mdx(text)
        else:
            raise ValueError("Định dạng học liệu chưa được hỗ trợ.")
    result = []
    size = 2
    for i, row in enumerate(rows, 1):
        if i > MAX_ROWS:
            raise ValueError(f"Tối đa {MAX_ROWS} câu. Hãy chia theo chương.")
        if not isinstance(row, dict) or set(row) - set(COLUMNS):
            raise ValueError(f"Câu {i}: trường lạ hoặc sai định dạng dòng.")
        item = {k: row.get(k, [] if k == "options" else "") for k in COLUMNS}
        opts = item["options"]
        if (
            not isinstance(opts, list)
            or not all(isinstance(x, str) for x in opts)
            or any(not isinstance(item[k], str) for k in COLUMNS if k != "options")
        ):
            raise ValueError(
                f"Câu {i}: cần dữ liệu văn bản và options dạng mảng chuỗi."
            )
        item["question"] = re.sub(r"_{2,}", "{blank}", item["question"])
        size += len(json.dumps(item, ensure_ascii=False).encode()) + 2
        if size > 2_000_000:
            raise ValueError("Dữ liệu sau chuyển đổi quá 2 MB.")
        result.append(item)
    if not result:
        raise ValueError("Không tìm thấy câu theo mẫu hỗ trợ.")
    return result
