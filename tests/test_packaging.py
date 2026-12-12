"""The tester package: what packaging/build.ps1 leaves out, and what the tester is told."""
import unittest
from pathlib import Path

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"


class PackagingTests(unittest.TestCase):
    def test_the_claude_link_is_never_bundled(self):
        build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
        self.assertIn("--exclude-module anthropic", build)

    def test_known_limits_name_every_class_not_yet_seen(self):
        text = (PACKAGING / "READ ME.txt").read_text(encoding="utf-8")
        limits = text[text.index("KNOWN LIMITS"):]
        for cls in ("Hypercar", "LMP2", "LMP3", "GTE"):
            self.assertIn(cls, limits)


if __name__ == "__main__":
    unittest.main()
