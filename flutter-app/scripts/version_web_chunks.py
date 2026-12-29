"""Pin each Flutter loader to its exact deferred JavaScript, across deployments."""
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from bundle_web_chunks import bundle, parts_of

PART = re.compile(r"main\.dart\.js_\d+\.part\.js")
PINNED = re.compile(r"main\.dart\.js_\d+\.([a-f0-9]{32})\.part\.js")

# The browser runs this file before the first page: about a second per 2 MB on a
# phone. Over the limit? Something the first page does not need is no longer
# `deferred` (see lib/core/navigation/deferred_screens.dart).
MAX_MAIN_BYTES = 5_300_000


def check_main_size(root):
    size = (root / "main.dart.js").stat().st_size
    if size > MAX_MAIN_BYTES:
        raise SystemExit(f"main.dart.js is {size:,} bytes, limit {MAX_MAIN_BYTES:,}")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:32]


def version(root, archive=None, previous=None):
    main = root / "main.dart.js"
    source = main.read_text()
    parts = {p.name: p for p in root.glob("main.dart.js_*.part.js")
             if PART.fullmatch(p.name)}
    if not parts or set(PART.findall(source)) != set(parts):
        raise ValueError("Unexpected deferred loader table or incomplete web build")
    if archive:
        archive.mkdir(parents=True, exist_ok=True)
    resources = {}
    for name, part in parts.items():
        key = digest(part)
        pinned = name.replace(".part.js", f".{key}.part.js")
        # Keep the original URL for the unversioned loader during rollout.
        shutil.copyfile(part, root / pinned)
        if archive:
            shutil.copyfile(part, archive / pinned)
        resources[pinned] = key
        source = source.replace(name, pinned)
    main.write_text(source)

    # Flutter generates the offline manifest before our post-processing.
    worker = root / "flutter_service_worker.js"
    if worker.exists() and worker.stat().st_size:
        js = worker.read_text()
        match = re.search(r"const RESOURCES = (\{.*?\});", js, re.S)
        if not match:
            raise ValueError("Unknown Flutter service worker format")
        manifest = json.loads(match[1])
        for name in [n for n in manifest if PART.fullmatch(n)]:
            del manifest[name]
        # Safari plays a video only from range responses, which this worker cannot give.
        for name in [n for n in manifest if n.endswith(".mp4")]:
            del manifest[name]
        manifest.update(resources)
        manifest["main.dart.js"] = digest(main)
        js = js[:match.start(1)] + json.dumps(manifest) + js[match.end(1):]
        # Installing after the first frame must not download the app a second time:
        # "no-cache" still asks the server, and gets a 304 for what the page just loaded.
        worker.write_text(js.replace("{'cache': 'reload'}", "{'cache': 'no-cache'}"))

    # Never include old generations in the next archive or offline downloads.
    if previous:
        for part in previous.glob("*/*"):
            match = PINNED.fullmatch(part.name)
            if not match or part.is_symlink() or not part.is_file():
                continue
            if digest(part) != match[1]:
                raise ValueError(f"Invalid archived chunk {part.name}")
            if part.name not in resources:
                shutil.copyfile(part, root / part.name)
    return len(parts)


def preload_main_screen(root):
    """A signed-in learner's first page: `web/splash.js` fetches it while main.dart.js compiles."""
    page = root / "index.html"
    names = parts_of(root, "main_screen")
    if not names:
        raise SystemExit("The main screen is not a deferred library any more")
    links = "".join(f'  <link data-rel="preload" data-learner as="script" href="{name}">\n' for name in names)
    page.write_text(page.read_text().replace("</head>", links + "</head>", 1))
    return len(names)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    check_main_size(args.root)
    print("Bundled chunks:", bundle(args.root))
    print("Versioned chunks:", version(args.root, args.archive, args.previous))
    print("Preloaded for learners:", preload_main_screen(args.root))
