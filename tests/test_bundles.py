"""Every bundle must have a valid manifest and front matter, and broken ones must be reported."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.support import BUNDLES, TOOLS, importable

importable(TOOLS)

from bundles import available, problems  # noqa: E402
from check_frontmatter import check_dir  # noqa: E402

MANIFEST = {"description": "Does a demo.", "scopes": ["project"]}


def bundle(root: Path, manifest: object, files: tuple[str, ...] = ()) -> Path:
    path = root / "demo"
    path.mkdir()
    (path / "bundle.json").write_text(json.dumps(manifest), encoding="utf-8")

    for name in files:
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text("x", encoding="utf-8")
    return path


class ManifestTest(unittest.TestCase):
    def problems(self, manifest: object, files: tuple[str, ...] = ()) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            return "\n".join(problems(bundle(Path(tmp), manifest, files)))

    def test_a_minimal_manifest_passes(self) -> None:
        self.assertEqual(self.problems(MANIFEST, ("skills/demo/SKILL.md",)), "")

    def test_unknown_keys_and_wrong_types_are_reported(self) -> None:
        found = self.problems({**MANIFEST, "host": ["example.com"], "scopes": ["team"], "python": "scipy"})

        self.assertIn("unknown key 'host'", found)
        self.assertIn("'scopes' must list", found)
        self.assertIn("'python' must be a list", found)

    def test_a_manifest_that_is_not_an_object_is_reported(self) -> None:
        self.assertIn("must be a JSON object", self.problems(["review"]))

    def test_files_outside_the_three_folders_are_reported(self) -> None:
        self.assertIn("not part of a bundle", self.problems(MANIFEST, ("hooks/hooks.json",)))

    def test_a_plugin_manifest_is_reported(self) -> None:
        # Under .claude/skills/ it would make Claude Code load the folder as a plugin.
        found = self.problems(MANIFEST, ("skills/demo/.claude-plugin/plugin.json",))

        self.assertIn("loads the folder as a plugin", found)

    def test_a_symbolic_link_in_a_bundle_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = bundle(Path(tmp), MANIFEST, ("skills/demo/SKILL.md",))
            (path / "skills" / "other").symlink_to(path / "skills" / "demo")

            self.assertIn("symbolic link", "\n".join(problems(path)))

    def test_a_broken_bundle_stops_the_listing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle(Path(tmp), {"scopes": ["project"]})

            with self.assertRaises(ValueError):
                available(Path(tmp))


class ShippedBundlesTest(unittest.TestCase):
    def test_every_bundle_is_valid(self) -> None:
        for name, shipped in available(BUNDLES).items():
            with self.subTest(bundle=name):
                self.assertTrue(shipped.contents, "a bundle ships at least one of skills, agents and rules")
                self.assertEqual(check_dir(shipped.path), [])


if __name__ == "__main__":
    unittest.main()
