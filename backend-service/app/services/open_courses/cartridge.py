"""Read a bounded text-only subset of IMS Common Cartridge and QTI 1.2.

No extraction, external references, executable content or inferred answer keys.
"""

import json
import re
import zipfile
import zlib
from html.parser import HTMLParser
from io import BytesIO
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException


def _require(ok, message="Cấu trúc IMS/QTI không được hỗ trợ."):
    if not ok:
        raise ValueError(message)


def _xml(data):
    _require(len(data) <= 2_000_000, "Tệp XML quá lớn.")
    # Restrict encodings so malformed encoding declarations never invoke codecs.
    doc = data.decode("utf-8-sig")
    _require("\x00" not in doc)
    # Bound namespace expansion before Expat combines a URI with each tag name.
    _require(not re.search(r"""xmlns(?::[^=\s]+)?\s*=\s*['"][^'"]{513}""", doc))
    root = ET.fromstring(doc, forbid_dtd=True)
    stack = [(root, 0)]
    for count, (node, depth) in enumerate(stack):
        _require(depth <= 40 and count < 30000, "XML quá sâu hoặc quá nhiều phần tử.")
        node.tag = node.tag.rsplit("}", 1)[-1]
        stack.extend((child, depth + 1) for child in node)
    return root


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.ignore = None

    def handle_starttag(self, tag, attrs):
        if self.ignore:
            return
        if tag in ("script", "style", "head", "template", "title"):
            self.ignore = tag
        elif tag in (
            "img",
            "iframe",
            "object",
            "audio",
            "video",
            "svg",
            "math",
            "embed",
            "input",
        ):
            raise ValueError(
                "Chỉ hỗ trợ nội dung văn bản, không hỗ trợ đa phương tiện."
            )
        elif tag in ("br", "p", "li", "div", "td", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.ignore == tag:
            self.ignore = None
        elif not self.ignore and tag in (
            "p",
            "li",
            "div",
            "td",
            "h1",
            "h2",
            "h3",
            "h4",
        ):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignore:
            self.parts.append(data)


def _plain(text, html=False):
    if html:
        parser = _Text()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    text = "\n".join(
        " ".join(line.split()) for line in text.splitlines() if line.strip()
    )
    _require(
        text and "\x00" not in text and not re.search(r"<[!?/a-zA-Z]", text),
        "Nội dung trống hoặc còn chứa mã đánh dấu.",
    )
    return text


def _one(node, tag):
    children = node.findall(tag)
    _require(len(children) == 1, f"QTI cần đúng một phần tử {tag}.")
    return children[0]


def _material(node):
    parts = []
    for material in node.findall("material"):
        for mat in material:
            kind = mat.get("texttype", "text/plain").lower()
            _require(
                mat.tag == "mattext"
                and not len(mat)
                and kind in {"text/html", "text/plain"}
            )
            parts.append(_plain(mat.text or "", kind == "text/html"))
    _require(parts, "Thiếu nội dung câu hỏi hoặc lựa chọn.")
    return " ".join(parts)


def _correct(item, response_id, choices):
    rules = _one(item, "resprocessing")
    _require(all(child.tag in {"outcomes", "respcondition"} for child in rules))
    outcomes = rules.findall("outcomes")
    _require(len(outcomes) <= 1)
    if outcomes:
        var = _one(outcomes[0], "decvar")
        _require(
            len(outcomes[0]) == 1
            and var.get("varname", "SCORE") == "SCORE"
            and var.get("defaultval", "0") in {"0", "0.0"}
            and var.get("minvalue", "0") in {"0", "0.0"}
            and var.get("vartype", "Integer") in {"Integer", "Decimal", "Real"}
            and not len(var)
        )
    seen, correct = set(), []
    conditions = rules.findall("respcondition")
    for i, rule in enumerate(conditions):
        _require(
            all(
                child.tag in {"conditionvar", "setvar", "displayfeedback"}
                for child in rule
            )
        )
        score = _one(rule, "setvar")
        _require(
            score.get("varname", "SCORE") == "SCORE"
            and score.get("action", "Set").lower() == "set"
            and not len(score),
            "Chỉ hỗ trợ phép gán SCORE.",
        )
        value = (score.text or "").strip()
        _require(
            re.fullmatch(r"(?:0|1|100)(?:\.0+)?", value),
            "Không hỗ trợ chấm điểm từng phần.",
        )
        positive = value.split(".")[0] != "0"
        if positive and outcomes and "maxvalue" in var.attrib:
            _require(
                re.fullmatch(value.split(".")[0] + r"(?:\.0+)?", var.get("maxvalue")),
                "Điểm đúng phải bằng điểm tối đa.",
            )
        cond = _one(rule, "conditionvar")
        _require(len(cond) == 1 and not len(cond[0]))
        test = cond[0]
        if test.tag == "other":
            _require(i == len(conditions) - 1 and not positive)
            continue
        key = (test.text or "").strip()
        _require(
            test.tag == "varequal"
            and test.get("respident") == response_id
            and key in choices
            and key not in seen
            and "index" not in test.attrib,
            "Điều kiện chấm điểm không khớp lựa chọn.",
        )
        seen.add(key)
        if positive:
            correct.append(choices[key])
    _require(len(correct) == 1, "Câu hỏi phải có đúng một đáp án được điểm.")
    return correct[0]


def _question(item):
    _require(
        all(
            child.tag
            in {
                "presentation",
                "resprocessing",
                "itemmetadata",
                "itemfeedback",
                "qticomment",
            }
            for child in item
        ),
        "Câu QTI có thành phần chưa hỗ trợ.",
    )
    presentation = _one(item, "presentation")
    _require(all(c.tag in {"material", "response_lid"} for c in presentation))
    response = _one(presentation, "response_lid")
    ident = response.get("ident")
    _require(
        ident
        and len(response) == 1
        and response.get("rcardinality", "Single") == "Single",
        "Chỉ hỗ trợ câu hỏi một lựa chọn.",
    )
    render = _one(response, "render_choice")
    _require(render.get("maxnumber", "1") == "1" and 2 <= len(render) <= 6)
    choices = {}
    for label in render:
        key = label.get("ident")
        _require(
            label.tag == "response_label"
            and key
            and key not in choices
            and all(c.tag == "material" for c in label)
        )
        choices[key] = _material(label)
    _require(
        len({v.casefold() for v in choices.values()}) == len(choices)
        and len({k.casefold() for k in choices}) == len(choices),
        "Lựa chọn trùng nhau.",
    )
    return dict(
        question=_material(presentation),
        options=list(choices.values()),
        answer=_correct(item, ident, choices),
        explanation="",
        reading="",
    )


def _qti(root, unit="", lesson=""):
    _require(
        root.tag in {"questestinterop", "assessment", "objectbank", "item"},
        "Cần XML QTI 1.2.",
    )
    items = list(root.iter("item"))
    _require(0 < len(items) <= 500, "Mỗi tệp QTI cần 1–500 câu hỏi.")

    def walk(node, titles):
        if node.tag == "item":
            yield dict(
                unit=unit or (titles[0] if titles else "QTI"),
                lesson=lesson or (titles[-1] if titles else "Quiz"),
                **_question(node),
            )
            return
        if node.get("title"):
            titles = [*titles, node.get("title")]
        for child in node:
            if child.tag in {"assessment", "objectbank", "section", "item"}:
                yield from walk(child, titles)
            else:
                _require(
                    child.tag
                    in {
                        "qticomment",
                        "qtimetadata",
                        "assessmentmetadata",
                        "sectionmetadata",
                    },
                    "QTI có thành phần chưa hỗ trợ.",
                )

    rows = list(walk(root, [root.get("title") or "QTI"] if root.tag == "item" else []))
    _require(len(rows) == len(items))
    return rows


def _path(name):
    _require(
        name
        and not any(c in name for c in "\\:%?#\x00")
        and all(p not in {"", ".", ".."} for p in name.split("/")),
        "Đường dẫn trong gói không hợp lệ.",
    )
    return name


def _cartridge(data):
    _require(data.count(b"PK\x01\x02") <= 256, "Quá nhiều tệp trong gói.")
    with zipfile.ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        _require(
            len(entries) <= 256 and sum(e.file_size for e in entries) <= 6_000_000,
            "Gói giải nén quá lớn.",
        )
        names = set()
        for e in entries:
            name = _path(e.orig_filename.removesuffix("/"))
            _require(
                name not in names
                and e.file_size <= 2_000_000
                and not e.flag_bits & 1
                and e.compress_type in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED},
                "Tệp quá lớn, trùng tên, bị mã hóa hoặc kiểu nén không hỗ trợ.",
            )
            names.add(name)
        root = _xml(archive.read("imsmanifest.xml"))
        _require(root.tag == "manifest" and root.find(".//manifest") is None)
        resources = _one(root, "resources")
        links = {}

        def visit(node, titles):
            for child in node.findall("item"):
                title = (child.findtext("title") or "").strip()
                path = [*titles, title] if title else titles
                ref = child.get("identifierref")
                if ref:
                    _require(
                        ref not in links, "Một tài nguyên được tham chiếu nhiều lần."
                    )
                    links[ref] = path
                visit(child, path)

        for org in root.findall("organizations/organization"):
            visit(org, [])
        files = {}
        for res in resources:
            ident = res.get("identifier")
            _require(
                res.tag == "resource"
                and ident
                and ident not in files
                and res.find("dependency") is None
            )
            files[ident] = res
        _require(links.keys() <= files.keys() and files)
        used = set()
        for ident in dict.fromkeys([*links, *files]):
            res = files[ident]
            kind = res.get("type", "")
            listed = res.findall("file")
            _require(len(listed) <= 1, "Chỉ hỗ trợ một tệp cho mỗi tài nguyên.")
            path = _path(res.get("href") or (listed[0].get("href") if listed else ""))
            _require(path not in used and (not listed or listed[0].get("href") == path))
            used.add(path)
            titles = links.get(ident, [])
            unit = titles[0] if len(titles) > 1 else ""
            lesson = titles[-1] if titles else ""
            if kind == "webcontent" and path.lower().endswith(
                (".html", ".htm", ".txt")
            ):
                reading = _plain(
                    archive.read(path).decode("utf-8-sig"),
                    not path.lower().endswith(".txt"),
                )
                yield dict(
                    unit=unit or "Reading",
                    lesson=lesson or path.split("/")[-1],
                    reading=reading,
                    answer="",
                    question="",
                    options=[],
                    explanation="",
                )
            elif re.fullmatch(
                r"imsqti_xmlv1p2(?:p1)?(?:/imscc_xmlv1p[0-3]/(?:assessment|question-bank))?",
                kind,
            ):
                yield from _qti(_xml(archive.read(path)), unit, lesson)
            else:
                raise ValueError("Gói có loại tài nguyên chưa hỗ trợ.")


def parse_cartridge(data: bytes, xml_only: bool = False) -> list[dict]:
    _require(len(data) <= 5 * 1024 * 1024, "Tệp vượt quá 5 MB.")
    try:
        rows = []
        size = 2
        for row in (_qti(_xml(data)) if xml_only else _cartridge(data)):
            _require(
                len(rows) < 500
                and len(row["reading"]) <= 25000
                and len(row["question"]) <= 1200
                and max(len(row["unit"]), len(row["lesson"])) <= 255
                and all(len(v) <= 300 for v in row["options"]),
                "Vượt giới hạn số câu hoặc độ dài nội dung.",
            )
            size += len(json.dumps(row, ensure_ascii=False).encode()) + 2
            _require(size <= 2_000_000, "Tổng nội dung vượt 2 MB.")
            rows.append(row)
        _require(rows, "Gói học liệu trống.")
        return rows
    except (
        ParseError,
        DefusedXmlException,
        zipfile.BadZipFile,
        KeyError,
        UnicodeError,
        EOFError,
        zlib.error,
        AssertionError,
        NotImplementedError,
        LookupError,
    ) as exc:
        raise ValueError(
            "Gói IMS hoặc XML không hợp lệ, bị thiếu tệp hoặc không an toàn."
        ) from exc
