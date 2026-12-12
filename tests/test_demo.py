"""Static checks for the Slice C treaty-map demo (web/, root index.html).

No browser needed: files exist, the honest label is present, there are no
external resources, and the key controls / accessibility hooks are wired.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
LABEL = "in-browser simulation, simulated actors"
# The SVG namespace identifier is a constant string, never fetched.
ALLOWED_URLS = {"http://www.w3.org/2000/svg"}


def read(path):
    return path.read_text(encoding="utf-8")


class TestDemoFiles(unittest.TestCase):
    def test_files_exist(self):
        for rel in ("index.html", "web/index.html", "web/app.js", "web/style.css"):
            self.assertTrue((ROOT / rel).is_file(), f"missing {rel}")

    def test_root_index_redirects_to_demo(self):
        html = read(ROOT / "index.html")
        self.assertIn("web/", html)
        self.assertTrue("refresh" in html or "location.replace" in html)

    def test_honest_label_present(self):
        self.assertIn(LABEL, read(WEB / "index.html").lower())
        self.assertIn(LABEL, read(ROOT / "index.html").lower())

    def test_no_external_resources(self):
        for path in (ROOT / "index.html", WEB / "index.html",
                     WEB / "app.js", WEB / "style.css"):
            text = read(path)
            for url in re.findall(r"https?://[^\s\"'<>)]+", text):
                self.assertIn(url, ALLOWED_URLS,
                              f"external URL {url} in {path.name}")
            self.assertNotRegex(text, r"(?:src|href)\s*=\s*[\"']//",
                                f"protocol-relative resource in {path.name}")
            self.assertNotIn("@import", text)

    def test_demo_assets_are_local(self):
        html = read(WEB / "index.html")
        self.assertIn('href="style.css"', html)
        self.assertIn('src="app.js"', html)


class TestDemoControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(WEB / "index.html")
        cls.js = read(WEB / "app.js")
        cls.css = read(WEB / "style.css")

    def test_key_controls_present(self):
        for element_id in ("btn-play", "btn-step", "btn-reset",
                           "toggle-treaties", "tick-count", "map", "log",
                           "actor-list", "loading"):
            self.assertIn(f'id="{element_id}"', self.html, element_id)

    def test_counters_present(self):
        for element_id in ("count-cooperation", "count-delivered",
                           "count-violations", "count-sanctions"):
            self.assertIn(f'id="{element_id}"', self.html, element_id)

    def test_loading_state_first(self):
        self.assertIn("Loading treaty map", self.html)
        self.assertIn("loading", self.js)
        self.assertIn("hidden = true", self.js)

    def test_treaty_toggle_on_identical_seed(self):
        self.assertIn("identical seeded load", self.html.lower())
        self.assertIn("SEED", self.js)
        self.assertIn("toggle-treaties", self.js)

    def test_keyboard_support(self):
        self.assertIn("keydown", self.js)
        for key in ('"p"', '"s"', '"t"', '"r"'):
            self.assertIn(key, self.js)
        self.assertIn("tabindex", self.js)  # actor nodes reachable by Tab

    def test_reduced_motion(self):
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertIn("prefers-reduced-motion", self.js)

    def test_sanctions_and_reputation_in_words(self):
        # Not colour alone: words for reputation bands and sanctions.
        for word in ("trusted", "steady", "watched", "distrusted",
                     "SANCTIONED", "violation"):
            self.assertIn(word, self.js, word)
        self.assertIn("in words", self.html)

    def test_alliance_grouping_visible(self):
        self.assertIn("Alliance", self.js)
        self.assertIn("alliance-hull", self.js)
        self.assertIn("alliance", self.html.lower())

    def test_violation_flashing(self):
        self.assertIn("violation-flash", self.css)
        self.assertIn("flash", self.js)

    def test_vanilla_only(self):
        for banned in ("react", "vue", "angular", "jquery", "cdn"):
            self.assertNotIn(banned, (self.html + self.js).lower(), banned)


if __name__ == "__main__":
    unittest.main()
