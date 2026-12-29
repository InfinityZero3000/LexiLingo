"""The web build ships only the icon fonts the app draws, under content-hashed names."""
import json
import tempfile
import unittest
from pathlib import Path

from fingerprint_web_fonts import fingerprint, preload


class FingerprintFontsTest(unittest.TestCase):
    def test_unused_phosphor_styles_leave_the_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "assets"
            assets.mkdir()
            names = {
                "MaterialIcons": "Material.otf",
                "packages/phosphor_flutter/PhosphorBold": "Bold.ttf",
                "packages/phosphor_flutter/PhosphorThin": "Thin.ttf",
            }
            for asset in names.values():
                (assets / asset).write_text(asset)
            manifest = assets / "FontManifest.json"
            manifest.write_text(json.dumps([
                {"family": family, "fonts": [{"asset": asset}]}
                for family, asset in names.items()
            ]))

            fingerprint(Path(tmp))

            fonts = {f["family"]: f["fonts"][0]["asset"] for f in json.loads(manifest.read_text())}
            self.assertEqual(list(fonts), list(names)[:2])
            for asset in fonts.values():
                self.assertRegex(asset, r"\.[0-9a-f]{12}\.(ttf|otf)$")
                self.assertTrue((assets / asset).exists())

    def test_the_page_preloads_each_shipped_font_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "assets"
            assets.mkdir()
            (assets / "FontManifest.json").write_text(json.dumps(
                [{"family": "Icons", "fonts": [{"asset": "fonts/Icons.0123456789ab.ttf"}]}]))
            page = Path(tmp) / "index.html"
            page.write_text("<head>\n</head><body></body>")

            preload(Path(tmp))
            preload(Path(tmp))

            html = page.read_text()
            self.assertEqual(html.count('href="assets/fonts/Icons.0123456789ab.ttf"'), 1)
            self.assertLess(html.index("Icons."), html.index("</head>"))


if __name__ == "__main__":
    unittest.main()
