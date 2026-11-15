# -*- coding: utf-8 -*-
"""npx 安装器：首装、更新保留额外文件、拒绝未标识目录与源目录祖先。"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "需要 Node.js 才能验证安装器")
class InstallScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "humanize-writing"

    def tearDown(self):
        self.tmp.cleanup()

    def run_install(self, *args):
        return subprocess.run(
            [NODE, str(ROOT / "scripts" / "install.mjs"), "--target", str(self.target)] + list(args),
            capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_fresh_install_writes_marker_and_files(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / "SKILL.md").is_file())
        marker = json.loads((self.target / ".humanize-writing.json").read_text(encoding="utf-8"))
        self.assertEqual(marker["name"], "humanize-writing")
        files = [path.replace("\\", "/") for path in marker["files"]]
        self.assertIn("scripts/install.mjs", files)
        self.assertNotIn(".humanize-writing.json", files)

    def test_force_update_keeps_unregistered_files(self):
        self.assertEqual(self.run_install().returncode, 0)
        extra = self.target / "notes.txt"
        extra.write_text("保留我", encoding="utf-8")
        result = self.run_install("--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(extra.read_text(encoding="utf-8"), "保留我")
        self.assertTrue((self.target / "SKILL.md").is_file())

    def test_nonempty_without_marker_is_refused(self):
        self.target.mkdir(parents=True)
        keep = self.target / "other-skill.txt"
        keep.write_text("别删", encoding="utf-8")
        result = self.run_install("--force")
        self.assertEqual(result.returncode, 1)
        self.assertIn("不是已识别的 humanize-writing 安装", result.stderr)
        self.assertTrue(keep.is_file())

    def test_legacy_install_can_be_adopted(self):
        """旧版安装没有标识，但可通过 SKILL.md 与 package.json 识别后升级。"""
        self.assertEqual(self.run_install().returncode, 0)
        (self.target / ".humanize-writing.json").unlink()
        extra = self.target / "notes.txt"
        extra.write_text("保留我", encoding="utf-8")
        result = self.run_install("--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(extra.read_text(encoding="utf-8"), "保留我")
        self.assertTrue((self.target / ".humanize-writing.json").is_file())

    def test_update_requires_force(self):
        self.assertEqual(self.run_install().returncode, 0)
        result = self.run_install()
        self.assertEqual(result.returncode, 1)
        self.assertIn("--force", result.stderr)

    def test_source_ancestor_is_refused(self):
        result = subprocess.run(
            [NODE, str(ROOT / "scripts" / "install.mjs"),
             "--target", str(ROOT.parent), "--force"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 2)
        self.assertIn("父目录", result.stderr)


if __name__ == "__main__":
    unittest.main()
