"""Exercise the release checks without creating a real tag or uploading anything."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.build_release import build, release_notes


class ReleaseTests(unittest.TestCase):
    def notes(self, changes=None):
        files = {
            "package.json": '{"version":"4.0.1"}',
            "pyproject.toml": '[project]\nversion = "4.0.1"',
            "SKILL.md": "---\nversion: 4.0.1\n---\n",
            "CHANGELOG.md": (
                "# 更新记录\n\n## 4.0.1 · 2027-01-01\n\n"
                "[指南](docs/guide.md#安装) [外链](https://example.org)\n"
                "## 4.0.0\n旧记录\n"
            ),
        }
        with ZipFile(BytesIO(), "w") as archive:
            for name, text in (files | (changes or {})).items():
                archive.writestr("research-agent/" + name, text)
            return release_notes(archive, "v4.0.1", "owner/repo")

    def test_release_notes_use_tagged_links_and_only_the_current_section(self):
        notes = self.notes()
        self.assertIn("https://github.com/owner/repo/blob/v4.0.1/docs/guide.md#安装", notes)
        self.assertIn("[外链](https://example.org)", notes)
        self.assertNotIn("旧记录", notes)

    def test_invalid_tag_cannot_write_an_archive(self):
        with TemporaryDirectory() as tmp:
            for tag in ("main", "v4.0.1-beta.1", "4.0.1", "v4.0", "v4x0x1"):
                with self.subTest(tag=tag), self.assertRaises(ValueError):
                    build(tag, "owner/repo", Path(tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_version_mismatch_or_empty_notes_are_rejected(self):
        for name, text in [
            ("package.json", '{"version":"4.0.0"}'),
            ("pyproject.toml", '[project]\nversion = "4.0.0"'),
            ("SKILL.md", "---\nversion: 4.0.0\n---"),
            ("CHANGELOG.md", "## 4.0.0\nOld"),
            ("CHANGELOG.md", "## 4.0.1\n\n## 4.0.0\nOld"),
        ]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                self.notes({name: text})
