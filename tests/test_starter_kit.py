"""The README's starter kit (sd:16527) names only what this repository holds, and no secret or personal setting."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class StarterKit(unittest.TestCase):
    def setUp(self):
        found = re.search(r"^## Starter kit\n(.*?)(?=^## )", (ROOT / "README.md").read_text(encoding="utf-8"), re.S | re.M)
        self.assertIsNotNone(found, "README.md has no Starter kit section")
        self.text = found[1]
        self.plugins = re.findall(r'^sd plugin add "\$HOME/sd-plugins/([^"]+)"$', self.text, re.M)
        self.manifests = {name: json.loads((ROOT / name / "sd-plugin.json").read_text(encoding="utf-8")) for name in self.plugins}

    def test_each_plugin_and_skill_listed_is_one_the_commands_install(self):
        self.assertTrue(self.plugins)
        self.assertEqual(re.findall(r"^- Plugin `([^`]+)`", self.text, re.M), self.plugins)
        self.assertEqual(re.findall(r"^- Skill `([^`]+)`", self.text, re.M),
                         [skill for each in self.manifests.values() for skill in each.get("skills", ())])

    def test_each_setting_is_one_a_listed_plugin_takes_and_is_the_same_for_everyone(self):
        commands = re.findall(r"^sd config set (\S+) (\S+)$", self.text, re.M)
        self.assertEqual(re.findall(r"^- Setting `([^`]+)`", self.text, re.M), [key for key, _ in commands])
        # Another key names a person, a place or a secret, until somebody reads it and adds it here.
        self.assertEqual([key for key, _ in commands], ["team.features"])
        for key, value in commands:
            prefix, name = key.split(".", 1)
            self.assertRegex(value, rf"\A(?:{self.manifests[prefix]['config'][name]['pattern']})\Z")

    def test_the_team_page_links_the_section(self):
        page = (ROOT / "team" / "pages" / "team.html").read_text(encoding="utf-8")
        self.assertIn('href="https://github.com/platypeeps/sd-plugins#starter-kit"', page)


if __name__ == "__main__":
    unittest.main()
