"""Find API changes that would break an app version already on learners' phones.

  python -m scripts.api_contract dump FILE         write this checkout's OpenAPI document
                                                   (--app api.main:app from ai-service/)
  python -m scripts.api_contract compare OLD NEW   exit 1 on a breaking change not listed in ALLOWED

Released apps keep calling the API for months, so a field they read must stay and a field they do not
send must not become required. A deliberate break goes into api_breaking_allowed.txt with its reason.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from typing import Any

ALLOWED = Path(__file__).resolve().parents[1] / "api_breaking_allowed.txt"
METHODS = ("get", "post", "put", "patch", "delete")
# Called by the other service only; both deploy together.
PRIVATE_PREFIXES = ("/api/v1/internal/",)

Schema = dict[str, Any]


class Contract:
    def __init__(self, old: Schema, new: Schema) -> None:
        self.old, self.new = old, new
        self.found: set[str] = set()

    def compare(self) -> set[str]:
        for path, operations in self.old["paths"].items():
            if path.startswith(PRIVATE_PREFIXES):
                continue
            for method in METHODS:
                if method not in operations:
                    continue
                name = f"{method.upper()} {path}"
                after = self.new["paths"].get(path, {}).get(method)
                if after is None:
                    self.found.add(f"{name}: endpoint removed")
                    continue
                self._parameters(name, operations[method], after)
                self._body(name, operations[method], after)
                self._response(name, operations[method], after)
        return self.found

    def _parameters(self, name: str, old: Schema, new: Schema) -> None:
        before = {(p["in"], p["name"]): p for p in old.get("parameters", [])}
        for parameter in new.get("parameters", []):
            was = before.get((parameter["in"], parameter["name"]))
            label = f"{name}: {parameter['in']} parameter '{parameter['name']}'"
            if parameter.get("required") and not (was and was.get("required")):
                self.found.add(f"{label} became required")
            if was:
                self._walk(label, was.get("schema", {}), parameter.get("schema", {}), True, frozenset())

    def _body(self, name: str, old: Schema, new: Schema) -> None:
        after = new.get("requestBody")
        if after is None:
            return
        before = old.get("requestBody")
        if after.get("required") and not (before and before.get("required")):
            self.found.add(f"{name}: request body became required")
        if before:
            self._content(f"{name}: request", before, after, True)

    def _response(self, name: str, old: Schema, new: Schema) -> None:
        for status, before in old.get("responses", {}).items():
            if not status.startswith("2"):
                continue
            after = new.get("responses", {}).get(status)
            if after is None:
                self.found.add(f"{name}: response {status} removed")
            else:
                self._content(f"{name}: response", before, after, False)

    def _content(self, label: str, old: Schema, new: Schema, sent: bool) -> None:
        for kind, before in old.get("content", {}).items():
            after = new.get("content", {}).get(kind)
            if after is None:
                self.found.add(f"{label} no longer uses {kind}")
            else:
                self._walk(label, before.get("schema", {}), after.get("schema", {}), sent, frozenset())

    def _walk(self, label: str, old: Schema, new: Schema, sent: bool, seen: frozenset[tuple[str, str]]) -> None:
        """`sent`: the app sends this value, so the new schema must accept all the old one did.
        Otherwise the app reads it, so the new schema must not produce anything the old one did not."""
        pair = (json.dumps(old, sort_keys=True), json.dumps(new, sort_keys=True))
        if pair in seen:
            return
        seen |= {pair}
        before, after = _variants(self.old, old), _variants(self.new, new)
        if not before or not after:
            return  # one side says "anything"
        old_types, new_types = {_type(s) for s in before}, {_type(s) for s in after}
        lost = old_types - new_types if sent else new_types - old_types
        if sent and "number" in new_types:
            lost.discard("integer")
        if not sent and "number" in old_types:
            lost.discard("integer")
        if lost:
            verb = "no longer accepts" if sent else "can now be"
            self.found.add(f"{label} {verb} {', '.join(sorted(lost))}")
        if sent:
            removed = _enum(before) - _enum(after) if _enum(after) else set()
            if removed:
                self.found.add(f"{label} no longer accepts {', '.join(sorted(map(str, removed)))}")
        for kind in ("object", "array"):
            olds, news = [s for s in before if _type(s) == kind], [s for s in after if _type(s) == kind]
            if len(olds) != 1 or len(news) != 1:
                continue
            if kind == "array":
                self._walk(f"{label}[]", olds[0].get("items", {}), news[0].get("items", {}), sent, seen)
            else:
                self._object(label, olds[0], news[0], sent, seen)

    def _object(self, label: str, old: Schema, new: Schema, sent: bool, seen: frozenset[tuple[str, str]]) -> None:
        before, after = old.get("properties", {}), new.get("properties", {})
        if sent:
            for field in set(new.get("required", [])) - set(old.get("required", [])):
                self.found.add(f"{label}.{field} became required")
        for field, schema in before.items():
            if field in after:
                self._walk(f"{label}.{field}", schema, after[field], sent, seen)
            elif not sent and (after or new.get("additionalProperties") in (None, False)):
                self.found.add(f"{label}.{field} removed")
            elif sent and new.get("additionalProperties") is False:
                self.found.add(f"{label}.{field} is now refused")


def _variants(document: Schema, schema: Schema) -> list[Schema]:
    """The concrete schemas a value may have, references resolved. Empty means anything."""
    if "$ref" in schema:
        target: Any = document
        for part in schema["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        return _variants(document, target)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [_variants(document, option) for option in schema[key]]
            return [] if any(not option for option in options) else [s for option in options for s in option]
    if len(schema.get("allOf", [])) == 1:
        return _variants(document, schema["allOf"][0])
    return [schema] if _type(schema) else []


def _type(schema: Schema) -> str:
    if "type" in schema:
        return str(schema["type"])
    return "object" if "properties" in schema else ""


def _enum(schemas: list[Schema]) -> set[Any]:
    """Allowed values, or nothing when any value of some variant is fine."""
    values: set[Any] = set()
    for schema in schemas:
        if _type(schema) == "null":
            continue
        options = schema.get("enum", [schema["const"]] if "const" in schema else None)
        if options is None:
            return set()
        values |= set(options)
    return values


def allowed_breaks(text: str) -> set[str]:
    lines = (line.strip() for line in text.splitlines())
    return {line.split("  # ")[0].strip() for line in lines if line and not line.startswith("#")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Find breaking API changes")
    commands = parser.add_subparsers(dest="command", required=True)
    dump = commands.add_parser("dump")
    dump.add_argument("file", type=Path)
    dump.add_argument("--app", default="app.main:app", help="module:attribute of the FastAPI app")
    compare = commands.add_parser("compare")
    compare.add_argument("old", type=Path)
    compare.add_argument("new", type=Path)
    args = parser.parse_args(argv)

    if args.command == "dump":
        module, attribute = args.app.split(":")
        app = getattr(importlib.import_module(module), attribute)
        args.file.write_text(json.dumps(app.openapi(), sort_keys=True))
        return 0

    found = Contract(json.loads(args.old.read_text()), json.loads(args.new.read_text())).compare()
    breaks = sorted(found - allowed_breaks(ALLOWED.read_text()))
    for line in breaks:
        print(f"BREAKING  {line}")
    if breaks:
        print(f"\n{len(breaks)} change(s) would break apps already released. Keep the old field or endpoint, or add the")
        print(f"line to {ALLOWED.name} followed by two spaces, '# ' and why no released app depends on it.")
        return 1
    print("No breaking API change.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
