"""The repository holds the files every managed repo carries."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Layout(unittest.TestCase):
    def test_the_fleet_files_are_present(self):
        for name in ("README.md", "AGENTS.md", "CLAUDE.md", "Makefile", ".gitignore"):
            with self.subTest(name=name):
                self.assertTrue((ROOT / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
