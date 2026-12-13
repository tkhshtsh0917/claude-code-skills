"""The front matter check must catch keys Claude Code would silently ignore."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.support import TOOLS, importable

importable(TOOLS)

from check_frontmatter import check_dir  # noqa: E402

GOOD_AGENT = "---\nname: reviewer\ndescription: Reviews code.\ntools: Read, Grep\n---\nBody\n"
GOOD_SKILL = "---\nname: demo\ndescription: >\n  Does a demo\n  in two lines.\nhooks:\n  Stop:\n    - x\n---\nBody\n"


class CheckTest(unittest.TestCase):
    def check(self, files: dict[str, str]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                path = Path(tmp) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return check_dir(Path(tmp))

    def test_valid_files_pass(self) -> None:
        self.assertEqual(self.check({"agents/reviewer.md": GOOD_AGENT, "skills/demo/SKILL.md": GOOD_SKILL}), [])

    def test_rules_take_only_paths_in_closed_front_matter(self) -> None:
        good = {"rules/plain.md": "# Plain\n", "rules/py/python.md": '---\npaths:\n  - "**/*.py"\n---\n# Python\n'}
        self.assertEqual(self.check(good), [])
        problems = " ".join(
            self.check({"rules/a.md": "---\npath: x\n---\n", "rules/b.md": "---\npaths:\n  - x\n# no closing line\n"})
        )
        self.assertIn("unknown key 'path'", problems)
        self.assertIn("not closed", problems)

    def test_skill_spelling_in_an_agent_is_caught(self) -> None:
        agent = GOOD_AGENT.replace("tools: Read, Grep", "tools: Read\ndisallowed-tools: Bash")
        self.assertIn("unknown key 'disallowed-tools'", " ".join(self.check({"agents/reviewer.md": agent})))

    def test_agent_without_tools_and_wrong_name_are_caught(self) -> None:
        agent = GOOD_AGENT.replace("tools: Read, Grep\n", "").replace("name: reviewer", "name: Reviewer")
        problems = " ".join(self.check({"agents/reviewer.md": agent}))
        self.assertIn("list their tools", problems)
        self.assertIn("name must be 'reviewer'", problems)

    def test_tools_given_only_as_a_comment_are_caught_and_block_lists_pass(self) -> None:
        commented = "---\nname: reviewer\ndescription: Reviews code.\ntools: # TODO\n---\nBody\n"
        listed = "---\nname: reviewer\ndescription: Reviews code.\ntools:\n  - Read\n  - Grep\n---\nBody\n"
        self.assertTrue(any("tools explicitly" in p for p in self.check({"agents/reviewer.md": commented})))
        self.assertEqual(self.check({"agents/reviewer.md": listed}), [])

    def test_indented_lines_outside_any_key_are_caught(self) -> None:
        problems = self.check({"rules/demo.md": '---\n  path: "docs/**"\n---\nBody\n'})
        self.assertTrue(any("line outside any key" in p for p in problems))

    def test_long_description_is_caught(self) -> None:
        skill = GOOD_SKILL.replace("Does a demo", "x" * 1100)
        self.assertIn("1,024", " ".join(self.check({"skills/demo/SKILL.md": skill})))

    def test_values_yaml_would_misread_are_caught(self) -> None:
        skill = GOOD_SKILL.replace("description: >\n  Does a demo\n  in two lines.", "description: Does this: a demo")
        agent = GOOD_AGENT.replace("Reviews code.", "Reviews code #1 first.")
        problems = " ".join(self.check({"skills/demo/SKILL.md": skill, "agents/reviewer.md": agent}))
        self.assertEqual(problems.count("in quotes"), 2)
        quoted = GOOD_AGENT.replace("Reviews code.", '"Reviews: code #1"')
        self.assertEqual(self.check({"agents/reviewer.md": quoted}), [])


if __name__ == "__main__":
    unittest.main()
