# -*- coding: utf-8 -*-
"""npx 安装器：首装、更新保留额外文件、拒绝未标识目录与源目录祖先。"""
import hashlib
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

    def snapshot(self):
        return {p.relative_to(self.target).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.target.rglob('*') if p.is_file()}

    def fault_install(self, phase):
        hook = Path(self.tmp.name) / 'fault.cjs'
        hook.write_text("""const fs = require('node:fs');
const phase = process.env.HW_TEST_PHASE;
const target = process.env.HW_TEST_TARGET;
const originalCopy = fs.cpSync, originalWrite = fs.writeFileSync, originalRename = fs.renameSync;
fs.cpSync = function(src, dest, opts) {
  if (phase === 'copy' && String(dest).replaceAll('\\\\', '/').endsWith('/stage/README.md')) throw Error('injected copy failure');
  return originalCopy(src, dest, opts);
};
fs.writeFileSync = function(path, ...args) {
  if (phase === 'marker' && String(path).includes('stage') && String(path).endsWith('.humanize-writing.json')) throw Error('injected marker failure');
  return originalWrite(path, ...args);
};
fs.renameSync = function(src, dest) {
  if ((phase === 'swap' || phase === 'rollback') && String(src).endsWith('stage') && dest === target) throw Error('injected swap failure');
  if (phase === 'rollback' && String(src).endsWith('backup')) throw Error('injected rollback failure');
  return originalRename(src, dest);
};
require('node:module').syncBuiltinESMExports();
""", encoding='utf-8')
        import os
        env = dict(os.environ, HW_TEST_PHASE=phase, HW_TEST_TARGET=str(self.target))
        return subprocess.run([NODE, '--require', str(hook), str(ROOT / 'scripts' / 'install.mjs'),
                               '--target', str(self.target), '--force'], env=env,
                              capture_output=True, text=True, encoding='utf-8', errors='replace')

    def test_failures_leave_old_install_byte_identical(self):
        self.assertEqual(self.run_install().returncode, 0)
        (self.target / 'notes.txt').write_text('user notes', encoding='utf-8')
        before = self.snapshot()
        for phase in ('copy', 'marker', 'swap'):
            with self.subTest(phase=phase):
                result = self.fault_install(phase)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('injected', result.stderr)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(list(self.target.parent.glob('*.transaction-*')), [])
                self.assertFalse(Path(str(self.target) + '.humanize-writing.lock').exists())

    def test_failed_rollback_keeps_recoverable_backup(self):
        self.assertEqual(self.run_install().returncode, 0)
        before = self.snapshot()
        result = self.fault_install('rollback')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('backup', result.stderr)
        self.assertTrue(Path(str(self.target) + '.humanize-writing.lock').is_dir())
        backup = next(self.target.parent.glob('*.transaction-*/backup'))
        backup.rename(self.target)
        self.assertEqual(self.snapshot(), before)

    def test_unregistered_collision_is_refused_without_changing_install(self):
        self.assertEqual(self.run_install().returncode, 0)
        marker = self.target / '.humanize-writing.json'
        data = json.loads(marker.read_text(encoding='utf-8'))
        data['files'].remove('README.md')
        marker.write_text(json.dumps(data), encoding='utf-8')
        (self.target / 'README.md').write_text('user replacement', encoding='utf-8')
        before = self.snapshot()
        self.assertNotEqual(self.run_install('--force').returncode, 0)
        self.assertEqual(self.snapshot(), before)

    def test_obsolete_windows_paths_removed_and_nested_user_files_kept(self):
        self.assertEqual(self.run_install().returncode, 0)
        old = self.target / 'obsolete' / 'old.txt'
        old.parent.mkdir()
        old.write_text('obsolete', encoding='utf-8')
        extra = old.parent / 'user.txt'
        extra.write_text('keep', encoding='utf-8')
        marker = self.target / '.humanize-writing.json'
        data = json.loads(marker.read_text(encoding='utf-8'))
        data['files'].append('obsolete\\old.txt')
        marker.write_text(json.dumps(data), encoding='utf-8')
        result = self.run_install('--force')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(old.exists())
        self.assertEqual(extra.read_text(encoding='utf-8'), 'keep')

    def test_lock_and_unsafe_manifest_refuse_update(self):
        self.assertEqual(self.run_install().returncode, 0)
        before = self.snapshot()
        lock = Path(str(self.target) + '.humanize-writing.lock')
        lock.mkdir()
        self.assertNotEqual(self.run_install('--force').returncode, 0)
        self.assertEqual(self.snapshot(), before)
        lock.rmdir()
        marker = self.target / '.humanize-writing.json'
        data = json.loads(marker.read_text(encoding='utf-8'))
        data['files'].append('../outside.txt')
        marker.write_text(json.dumps(data), encoding='utf-8')
        before = self.snapshot()
        self.assertNotEqual(self.run_install('--force').returncode, 0)
        self.assertEqual(self.snapshot(), before)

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
