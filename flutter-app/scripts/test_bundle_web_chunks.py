import json
import tempfile
import unittest
from pathlib import Path

from version_web_chunks import check_main_size, MAX_MAIN_BYTES, preload_main_screen
from bundle_web_chunks import REQUEST_BYTES, bundle, parts_of, plan


class BundleChunksTest(unittest.TestCase):
    def test_parts_used_together_are_joined(self):
        self.assertEqual(plan([10, 10, 10], [{"a"}, {"a"}, {"a"}]), [[0, 1, 2]])

    def test_a_screen_is_not_sent_another_screens_code(self):
        self.assertEqual(plan([10, 10], [{"a"}, {"b"}]), [[0], [1]])
        big = REQUEST_BYTES * 3
        self.assertEqual(plan([10, big], [{"a", "b"}, {"b"}]), [[0], [1]])

    def test_every_part_stays_reachable_and_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            uris = [f"main.dart.js_{i}.part.js" for i in range(4)]
            for i, uri in enumerate(uris):
                (root / uri).write_text(f"part{i}()\n//# sourceMappingURL={uri}.map\n")
            libraries = '{home:[0,1,2],admin:[0,3],"news.1":[]}'
            (root / "main.dart.js").write_text(
                f"p=v.deferredPartUris\nx={{deferredLibraryParts:{libraries},\n"
                f"deferredPartUris:{json.dumps(uris)},\ndeferredPartHashes:[]}}")
            self.assertEqual(parts_of(root, "admin"), [uris[0], uris[3]])
            self.assertEqual(bundle(root), 1)
            self.assertEqual(parts_of(root, "home"), [uris[0]])
            source = (root / "main.dart.js").read_text()
            self.assertEqual(source.count(uris[0]), 4)
            self.assertIn("p=v.deferredPartUris\n", source)
            self.assertEqual([p.name for p in root.glob("*.part.js")], [uris[0]])
            self.assertEqual((root / uris[0]).read_text(),
                             "part0()\n;\npart1()\n;\npart2()\n;\npart3()\n")
            self.assertEqual(bundle(root), 1)

    def test_the_main_screen_is_preloaded_for_learners_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text("<head>\n</head>")
            (root / "main.dart.js").write_text(
                'deferredLibraryParts:{main_screen:[0,1],a:[2]},deferredPartUris:["x.js","x.js","y.js"]')
            self.assertEqual(preload_main_screen(root), 1)
            self.assertEqual((root / "index.html").read_text(),
                             '<head>\n  <link data-rel="preload" data-learner as="script" href="x.js">\n</head>')

    def test_a_grown_first_file_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp) / "main.dart.js"
            main.write_bytes(b"x" * MAX_MAIN_BYTES)
            check_main_size(Path(tmp))
            main.write_bytes(b"x" * (MAX_MAIN_BYTES + 1))
            with self.assertRaises(SystemExit):
                check_main_size(Path(tmp))

    def test_an_unknown_loader_table_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "main.dart.js").write_text("changed")
            with self.assertRaises(ValueError):
                bundle(Path(tmp))


if __name__ == "__main__":
    unittest.main()
