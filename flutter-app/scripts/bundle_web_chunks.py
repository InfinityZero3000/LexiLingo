"""Join the small deferred JavaScript files that are nearly always loaded together.

dart2js writes one file per exact set of screens that share some code, so one
screen can need over a hundred requests. Its loader already accepts several
parts behind one file name, and every part registers itself under its own hash,
so joining files only means repeating a name in the loader's table.
"""
import json
import re

# Fetching this much unneeded code (about 3 KB compressed) costs a phone about
# as much as one more request.
REQUEST_BYTES = 12_000

LIBRARIES = re.compile(r"deferredLibraryParts:(\{.*?\})", re.S)
URIS = re.compile(r"deferredPartUris:(\[.*?\])", re.S)


def _table(pattern, source):
    found = pattern.findall(source)
    if len(found) != 1:
        raise ValueError("Unknown deferred loader table")
    return json.loads(re.sub(r"([{,])\s*([A-Za-z_$][\w$.]*):", r'\1"\2":', found[0]))


def plan(sizes, users):
    """Group part indexes; sizes and users (libraries needing it) are per part."""
    groups = [([i], sizes[i], frozenset(users[i])) for i in range(len(sizes))]

    def gain(a, b):
        extra = len(b[2] - a[2]) * a[1] + len(a[2] - b[2]) * b[1]
        return len(a[2] & b[2]) * REQUEST_BYTES - extra

    while True:
        best, pair = 0, None
        for i, a in enumerate(groups):
            for j in range(i + 1, len(groups)):
                value = gain(a, groups[j])
                if value > best:
                    best, pair = value, (i, j)
        if pair is None:
            return [sorted(group[0]) for group in groups]
        b, a = groups.pop(pair[1]), groups.pop(pair[0])
        groups.append((a[0] + b[0], a[1] + b[1], a[2] | b[2]))


def bundle(root):
    main = root / "main.dart.js"
    source = main.read_text()
    libraries, uris = _table(LIBRARIES, source), _table(URIS, source)
    if len(set(uris)) != len(uris):
        return len(set(uris))
    users = [set() for _ in uris]
    for name, parts in libraries.items():
        for part in parts:
            users[part].add(name)
    code = [re.sub(r"\n//# sourceMappingURL=.*\s*$", "\n", (root / uri).read_text())
            for uri in uris]
    names = list(uris)
    groups = plan([len(text.encode()) for text in code], users)
    for group in groups:
        # The loader runs a library's parts in table order, whatever file they are in.
        (root / uris[group[0]]).write_text(";\n".join(code[i] for i in group))
        for i in group[1:]:
            names[i] = uris[group[0]]
            (root / uris[i]).unlink()
    table = "deferredPartUris:" + json.dumps(names, separators=(",", ":"))
    main.write_text(URIS.sub(lambda _: table, source))
    return len(groups)


def parts_of(root, library):
    source = (root / "main.dart.js").read_text()
    uris = _table(URIS, source)
    return list(dict.fromkeys(uris[i] for i in _table(LIBRARIES, source).get(library, [])))
