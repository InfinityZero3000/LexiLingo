"""Exercise the deployed loader, archive and Flutter service worker together."""
import json
import tempfile
import unittest
from pathlib import Path

from version_web_chunks import digest, version


class VersionChunksTest(unittest.TestCase):
    part = "main.dart.js_15.part.js"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.previous = self.base / "previous"

    def build(self, name):
        root = self.base / name
        root.mkdir()
        (root / self.part).write_text(name)
        (root / "main.dart.js").write_text(json.dumps([self.part]))
        return root

    def test_same_part_number_across_three_releases(self):
        old = {}
        for name in ("one", "two"):
            archive = self.previous / name
            version(self.build(name), archive)
            old[next(archive.iterdir()).name] = name
        self.assertEqual(len(old), 2)

        root = self.build("three")
        worker = root / "flutter_service_worker.js"
        resources = {self.part: "old", "main.dart.js": "stale", "index.html": "keep",
                     "splash/portrait.mp4": "video"}
        worker.write_text(
            f"const RESOURCES = {json.dumps(resources)};\nnew Request(value, {{'cache': 'reload'}})")
        archive = self.base / "current"
        self.assertEqual(version(root, archive, self.previous), 1)
        main = root / "main.dart.js"
        pinned, = json.loads(main.read_text())
        self.assertEqual([p.name for p in archive.iterdir()], [pinned])
        for path, content in {**old, self.part: "three", pinned: "three"}.items():
            self.assertEqual((root / path).read_text(), content)
        manifest = json.loads(worker.read_text().split(" = ")[1].split(";\n")[0])
        self.assertIn("{'cache': 'no-cache'}", worker.read_text())
        self.assertEqual(manifest, {
            "main.dart.js": digest(main), pinned: digest(root / pinned), "index.html": "keep",
        })

    def test_untrusted_names_and_links_cannot_replace_current_files(self):
        archive = self.previous / "one"
        archive.mkdir(parents=True)
        (archive / self.part).write_text("wrong")
        (archive / "main.dart.js_15.bad.part.js").touch()
        link = archive / ("main.dart.js_15." + "a" * 32 + ".part.js")
        link.symlink_to(archive / self.part)
        root = self.build("next")
        version(root, previous=self.previous)
        self.assertEqual((root / self.part).read_text(), "next")
        self.assertEqual(len(list(root.glob("*.part.js"))), 2)

    def test_corrupt_archive_rejected(self):
        archive = self.previous / "one"
        version(self.build("one"), archive)
        next(archive.iterdir()).write_text("changed")
        with self.assertRaises(ValueError):
            version(self.build("two"), previous=self.previous)

    def test_incomplete_build_rejected(self):
        root = self.build("missing")
        (root / "main.dart.js").write_text(json.dumps([self.part, "main.dart.js_2.part.js"]))
        with self.assertRaises(ValueError):
            version(root)
