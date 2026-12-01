# -*- coding: utf-8 -*-
"""改前改后对比报告：指标表、分级清单、标红对照、语义判读合并与错误码。"""
import contextlib
import importlib.util
import io
import json
import os
import stat
import difflib
import subprocess
from unittest import mock
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("cmp_report", ROOT / "scripts" / "compare_report.py")
REPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPORT)

AI_TEXT = (ROOT / "tests" / "samples" / "ai_heavy.md").read_text(encoding="utf-8-sig")
HUMAN_TEXT = (ROOT / "tests" / "samples" / "human_like.md").read_text(encoding="utf-8-sig")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = REPORT.main(argv)
    return code, out.getvalue(), err.getvalue()


class CompareReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.before = self.base / "before.md"
        self.after = self.base / "after.md"
        self.before.write_text(AI_TEXT, encoding="utf-8")
        self.after.write_text(HUMAN_TEXT, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, *extra, fmt="md"):
        out = self.base / ("report." + fmt)
        code, stdout, stderr = run([str(self.before), str(self.after),
                                    "--format", fmt, "--out", str(out)] + list(extra))
        return code, out, stdout, stderr

    def test_markdown_report_has_metrics_and_grades(self):
        code, out, stdout, _ = self.build()
        self.assertEqual(code, 0)
        self.assertIn("报告 →", stdout)
        text = out.read_text(encoding="utf-8")
        self.assertIn("## 一、指标前后对比", text)
        self.assertIn("静态写作线索分", text)
        self.assertIn("| 16 | 0 |", text)
        self.assertIn("## 二、改前命中分级清单", text)
        self.assertIn("### 加权项（需逐条核读）", text)
        self.assertIn("改后：该规则家族未再检出", text)
        self.assertIn("## 三、逐段对照", text)
        self.assertIn("~~现代社会中", text)
        self.assertIn("## 四、语义候选与人工判读", text)
        self.assertIn("## 五、受保护内容核对", text)
        self.assertIn("可能不是同一篇的修订", text)

    def test_html_report_marks_deletions_and_insertions(self):
        code, out, _, _ = self.build(fmt="html")
        self.assertEqual(code, 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("<del>", text)
        self.assertIn("<ins>", text)
        self.assertIn("静态写作线索分", text)
        self.assertIn("五、受保护内容核对", text)
        self.assertNotIn("<script>", text)

    def test_protected_section_reports_missing_code_block(self):
        before = "# 标题\n\n说明段。\n\n```python\nprint(1)\n```\n\n结尾段。\n"
        after = "# 标题\n\n说明段。\n\n结尾段。\n"
        self.before.write_text(before, encoding="utf-8")
        self.after.write_text(after, encoding="utf-8")
        code, out, _, _ = self.build()
        self.assertEqual(code, 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("## 五、受保护内容核对", text)
        self.assertIn("code_block", text)
        self.assertIn("围栏代码块丢失", text)
        self.assertNotIn("可能不是同一篇的修订", text)

    def test_low_similarity_still_reports_protected_losses(self):
        """相似度低也可能是大量误删，不能因此跳过结构检查。"""
        before = "# 标题\n\n" + "甲" * 200 + "\n\n```python\nprint(1)\n```\n"
        after = "完全无关的另一篇：" + "乙" * 200 + "。\n"
        self.before.write_text(before, encoding="utf-8")
        self.after.write_text(after, encoding="utf-8")
        code, out, _, _ = self.build()
        self.assertEqual(code, 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("可能不是同一篇的修订", text)
        self.assertIn("围栏代码块丢失", text)

    def test_gbk_input_uses_same_decoding_as_lint(self):
        text = "他走进房间，看见桌上放着一封信。窗外的雨还没有停。" * 10
        self.before.write_bytes(text.encode("gbk"))
        self.after.write_bytes(text.encode("gbk"))
        code, out, _, err = self.build()
        self.assertEqual(code, 0, err)
        self.assertIn("静态写作线索分", out.read_text(encoding="utf-8"))

    def test_unrelated_paragraphs_are_not_inline_mixed(self):
        """相似度过低的段落不许硬做字符对照，必须拆成删一段 + 增一段。"""
        blocks = REPORT.diff_blocks("甲" * 200 + "，乙。", "丙" * 200 + "，丁。")
        self.assertEqual([k for k, _ in blocks], ["del", "add"])

    def test_similar_paragraph_is_inline_diffed(self):
        blocks = REPORT.diff_blocks("他走进屋子，把外套挂在门边。",
                                    "他走进屋子，把外套搭在门边。")
        self.assertEqual([k for k, _ in blocks], ["mod"])
        self.assertIn("~~", blocks[0][1][0] + "~~")

    def test_semantic_json_is_merged(self):
        sem = self.base / "sem.json"
        sem.write_text(json.dumps({"judgments": [
            {"candidate": "同义重命名", "verdict": "确认", "note": "同一实体换了说法"}
        ]}, ensure_ascii=False), encoding="utf-8")
        code, out, _, _ = self.build("--semantic", str(sem))
        self.assertEqual(code, 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("| 候选 | 判读 | 说明 |", text)
        self.assertIn("同义重命名 | 确认", text)

    def test_unscoreable_reports_do_not_show_improvement_or_resolved_hits(self):
        samples = [('short', '太短。'), ('limited', 'important framework ' * 100),
                   ('unsupported', 'これは文章です。' * 40)]
        for status, after in samples:
            for fmt in ('md', 'html'):
                with self.subTest(status=status, fmt=fmt):
                    self.after.write_text(after, encoding='utf-8')
                    code, out, stdout, _ = self.build(fmt=fmt)
                    self.assertEqual(code, 0)
                    report = out.read_text(encoding='utf-8')
                    self.assertIn('不作数值改善比较', report)
                    self.assertIn('不比较', report)
                    self.assertIn('不评分', report)
                    self.assertNotIn('（改善）', report)
                    self.assertNotIn('改后：已消失', report)
                    self.assertIn('未检出不代表已解决', report)
                    self.assertIn('不作数值改善比较', stdout)

    def test_english_counts_sentences_paragraphs_and_mean_in_words(self):
        # 108 words, 16 sentences, four paragraphs; English structure is a
        # descriptive approximation, not a reuse of CJK-filtered lint sentences.
        para = 'One two three four five six seven. ' * 3 + 'One two three four five six.'
        text = '\n\n'.join([para] * 4)
        profile = REPORT.profile(text, 'general', 'en')
        self.assertEqual(profile['ascii_words'], 108)
        self.assertEqual(profile['sentences'], 16)
        self.assertEqual(profile['paragraphs'], 4)
        self.assertEqual(profile['mean_len'], 6.75)
        auto = REPORT.profile(text, 'general', 'auto')
        self.assertEqual(auto['status'], 'limited')
        self.assertIsNone(auto['score'])
        self.assertEqual((auto['ascii_words'], auto['sentences'], auto['paragraphs'], auto['mean_len']),
                         (108, 16, 4, 6.75))
        for fmt in ('md', 'html'):
            self.before.write_text(text, encoding='utf-8')
            self.after.write_text(text, encoding='utf-8')
            code, out, _, _ = self.build('--language', 'en', fmt=fmt)
            self.assertEqual(code, 0)
            report = out.read_text(encoding='utf-8')
            self.assertIn('词/句', report)
            self.assertIn('108', report)
            self.assertIn('ASCII 词数', report)

    def test_comparability_tracks_enabled_lint_path_not_one_latin_word(self):
        plain = '他们沿着河岸走到渡口，看见灯火照亮了船身。' * 10
        before = REPORT.profile(plain, 'general', 'auto')
        after = REPORT.profile(plain + ' Python USB', 'general', 'auto')
        self.assertTrue(REPORT.comparable(before, after))
        below = REPORT.profile('汉' * 99 + ' word' * 100, 'general', 'mixed')
        above = REPORT.profile('汉' * 100 + ' word' * 100, 'general', 'mixed')
        self.assertEqual((below['status'], above['status']), ('ok', 'ok'))
        self.assertFalse(REPORT.comparable(below, above))
        for fmt in ('md', 'html'):
            render = REPORT.build_md if fmt == 'md' else REPORT.build_html
            report = render('before', 'after', below, above, 'a', 'b', None, 'title')
            self.assertIn('不作数值改善比较', report)
            self.assertNotIn('（改善）', report)
        en = REPORT.profile('A clear note explains a practical task. ' * 20, 'general', 'en')
        self.assertFalse(REPORT.comparable(before, en))

    def test_same_rule_label_does_not_identify_same_evidence(self):
        filler = ('他沿着仓库外墙走到门前，抬头看见屋檐还在滴水。'
                  '值班员递来维修记录，让他先核对上周换下的轴承。' * 3)
        old = filler + '项目需要赋能。平台负责赋能。工具继续赋能。'
        new = old.replace('赋能', '深耕')
        before, after = REPORT.profile(old, 'general', 'zh'), REPORT.profile(new, 'general', 'zh')
        weighted = [(w, m) for w, m in before['weighted'] if REPORT.tag_of(m) == '[AI 词]']
        self.assertTrue(weighted)
        for item in weighted:
            state = REPORT.after_state(item, after)
            self.assertIn('原词项「赋能」未再触发该重复词规则', state)
            self.assertIn('同类还有', state)
            self.assertNotIn('仍命中', state)
        for render in (REPORT.build_md, REPORT.build_html):
            report = render(old, new, before, after, 'a', 'b', None, 'title')
            self.assertIn('原词项「赋能」未再触发该重复词规则', report)
            self.assertNotIn('改后：仍命中', report)
        same = REPORT.after_state(weighted[0], before)
        self.assertIn('原词项「赋能」仍触发该重复词规则', same)
        self.assertIn('不证明原位置相同', same)
        increased = REPORT.profile(old + '另一个工具也赋能。', 'general', 'zh')
        self.assertIn('仍触发该重复词规则', REPORT.after_state(weighted[0], increased))
        english_old = (4, "[英文 AI 词] 'delve' × 2（≥2）")
        english_new = {'issues': [(6, "[英文 AI 词] 'delve' × 3（≥2）"),
                                  (4, "[英文 AI 词] 'leverage' × 2（≥2）")]}
        self.assertIn('原词项「delve」仍触发', REPORT.after_state(english_old, english_new))
        reordered = {'issues': [(1, '[X] second'), (2, '[X] first')]}
        self.assertIn('无法确认', REPORT.after_state((2, '[X] original'), reordered))

    def test_semantic_judgments_require_unique_full_candidate(self):
        a = '[语义候选] 同义重命名 1 段：本质与实质'
        b = '[语义候选] 同义重命名 2 段：核心与关键'
        disclaimer = '[语义候选] 以上候选只给位置，不含判定'
        broad = {'candidate': '[语义候选]', 'verdict': '是', 'note': ''}
        exact = {'candidate': a, 'verdict': '否', 'note': ''}
        for semantic in ([broad], [{'candidate': '同义重命名', 'verdict': '是'}], [exact, exact]):
            self.assertIsNone(REPORT._verdict_for(a, semantic, [a, b]))
        self.assertEqual(REPORT._verdict_for(a, [broad, exact], [a, b]), exact)
        self.assertIsNone(REPORT._verdict_for(b, [broad, exact], [a, b]))
        self.assertIsNone(REPORT._verdict_for(a, [exact], [a, a]))
        self.assertIsNone(REPORT._verdict_for(disclaimer, [{'candidate': disclaimer}], [disclaimer]))
        profile = REPORT.profile('汉字的普通叙述。' * 30, 'general', 'zh')
        profile['observed'] = [(0, a), (0, b), (0, disclaimer)]
        for render in (REPORT.build_md, REPORT.build_html):
            report = render('before', 'after', profile, profile, 'a', 'b', [broad, exact], 'title')
            self.assertEqual(report.count('→ 判读：'), 1)
            self.assertIn('优先按完整候选行匹配', report)
            self.assertIn('通用标签或重复/歧义条目不自动配对', report)
            self.assertIn('未挂靠', report)

    def test_legacy_unique_semantic_name_still_attaches(self):
        a = '[语义候选] 同义重命名 1 段：本质与实质'
        b = '[语义候选] 等长三连 1 组'
        short = {'candidate': '同义重命名', 'verdict': '确认', 'note': ''}
        self.assertEqual(REPORT._verdict_for(a, [short], [a, b]), short)
        self.assertIsNone(REPORT._verdict_for(b, [short], [a, b]))
        conflict = {'candidate': '本质与实质', 'verdict': '否', 'note': ''}
        self.assertIsNone(REPORT._verdict_for(a, [short, conflict], [a, b]))
        exact = {'candidate': a, 'verdict': '否', 'note': ''}
        self.assertEqual(REPORT._verdict_for(a, [short, exact], [a, b]), exact)
        self.assertIsNone(REPORT._verdict_for(a, [{'candidate': '[语义候选]', 'verdict': '是'}], [a]))

    def test_output_rejects_all_input_paths_and_aliases(self):
        semantic = self.base / 'semantic.json'
        semantic.write_text('{"judgments": []}', encoding='utf-8')
        sub = self.base / 'sub'
        sub.mkdir()
        outputs = [self.before, self.after, semantic, sub / '..' / 'before.md']
        if os.name == 'nt':
            outputs.append(Path(str(self.before).upper()))
        initial = {p: p.read_bytes() for p in (self.before, self.after, semantic)}
        for output in outputs:
            for fmt in ('md', 'html'):
                with self.subTest(output=output, fmt=fmt):
                    code, stdout, error = run([str(self.before), str(self.after), '--format', fmt,
                                              '--semantic', str(semantic), '--out', str(output)])
                    self.assertEqual(code, 2)
                    self.assertIn('不能覆盖输入', error)
                    self.assertNotIn('报告 →', stdout)
                    self.assertEqual({p: p.read_bytes() for p in initial}, initial)

    def test_output_rejects_input_hardlinks_and_default_name_collision(self):
        alias = self.base / 'hardlink.md'
        os.link(self.before, alias)
        original = self.before.read_bytes()
        self.assertEqual(run([str(self.before), str(self.after), '--out', str(alias)])[0], 2)
        self.assertEqual(self.before.read_bytes(), original)
        default_input = self.base / (REPORT.DEFAULT_OUT + '.md')
        default_input.write_bytes(original)
        cwd = Path.cwd()
        try:
            os.chdir(self.base)
            code, stdout, error = run([str(default_input), str(self.after)])
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 2)
        self.assertIn('不能覆盖输入', error)
        self.assertNotIn('报告 →', stdout)
        self.assertEqual(default_input.read_bytes(), original)

    def test_output_links_preserve_inputs_and_report_link_semantics(self):
        alias = self.base / 'linked.md'
        try:
            alias.symlink_to(self.before)
        except OSError as exc:
            self.skipTest('当前环境不能创建文件符号链接：' + str(exc))
        original = self.before.read_bytes()
        self.assertEqual(run([str(self.before), str(self.after), '--out', str(alias)])[0], 2)
        self.assertEqual(self.before.read_bytes(), original)
        alias.unlink()
        target = self.base / 'real-report.md'
        target.write_text('old report', encoding='utf-8')
        alias.symlink_to(target)
        code, _, error = run([str(self.before), str(self.after), '--out', str(alias)])
        self.assertEqual(code, 0, error)
        self.assertTrue(alias.is_symlink())
        self.assertIn('指标前后对比', target.read_text(encoding='utf-8'))
        self.assertEqual(self.before.read_bytes(), original)
        hard_alias = self.base / 'old-report-alias.md'
        os.link(target, hard_alias)
        old = hard_alias.read_bytes()
        code, _, error = run([str(self.before), str(self.after), '--title', 'New report', '--out', str(target)])
        self.assertEqual(code, 0, error)
        self.assertEqual(hard_alias.read_bytes(), old)
        self.assertNotEqual(target.read_bytes(), old)

    def test_output_write_failures_preserve_existing_report_and_cleanup(self):
        output = self.base / 'report.md'
        for operation in ('fsync', 'replace'):
            output.write_text('old report must survive', encoding='utf-8')
            old = output.read_bytes()
            patch = mock.patch.object(REPORT.os, 'fsync', side_effect=OSError('disk flush failed')) if operation == 'fsync' else mock.patch.object(REPORT, '_replace_report', side_effect=OSError('replace failed'))
            with self.subTest(operation=operation), patch:
                code, stdout, error = run([str(self.before), str(self.after), '--out', str(output)])
            self.assertEqual(code, 2)
            self.assertIn('无法写入报告', error)
            self.assertNotIn('报告 →', stdout)
            self.assertEqual(output.read_bytes(), old)
            self.assertEqual(list(self.base.glob('.humanize-report-*.tmp')), [])
        with mock.patch.object(REPORT, 'build_md', return_value='bad surrogate: ' + chr(0xD800)):
            self.assertEqual(run([str(self.before), str(self.after), '--out', str(output)])[0], 2)
        self.assertEqual(output.read_bytes(), old)
        self.assertEqual(list(self.base.glob('.humanize-report-*.tmp')), [])

    def test_output_directory_missing_parent_and_readonly_are_clear_errors(self):
        for output in (self.base, self.base / 'missing' / 'report.md'):
            code, stdout, error = run([str(self.before), str(self.after), '--out', str(output)])
            self.assertEqual(code, 2)
            self.assertNotIn('报告 →', stdout)
            self.assertTrue(error)
        output = self.base / 'readonly.md'
        output.write_text('preserve me', encoding='utf-8')
        old = output.read_bytes()
        mode = output.stat().st_mode
        output.chmod(stat.S_IREAD)
        try:
            code, stdout, error = run([str(self.before), str(self.after), '--out', str(output)])
            self.assertEqual(code, 2)
            self.assertNotIn('报告 →', stdout)
            self.assertEqual(output.read_bytes(), old)
        finally:
            output.chmod(mode)

    def test_render_time_concurrent_report_edit_is_not_overwritten(self):
        output = self.base / 'report.md'
        output.write_text('old report', encoding='utf-8')
        def render(*args):
            output.write_text('another process saved this report', encoding='utf-8')
            return 'our generated report'
        with mock.patch.object(REPORT, 'build_md', side_effect=render):
            code, stdout, error = run([str(self.before), str(self.after), '--out', str(output)])
        self.assertEqual(code, 2)
        self.assertIn('发生变化', error)
        self.assertNotIn('报告 →', stdout)
        self.assertEqual(output.read_text(encoding='utf-8'), 'another process saved this report')
        self.assertEqual(list(self.base.glob('.humanize-report-*.tmp')), [])

    def test_new_report_mode_matches_normal_creation_and_existing_mode_survives(self):
        control = self.base / 'control.txt'
        control.write_text('control', encoding='utf-8')
        output = self.base / 'report.md'
        code, _, error = run([str(self.before), str(self.after), '--out', str(output)])
        self.assertEqual(code, 0, error)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), stat.S_IMODE(control.stat().st_mode))
        output.chmod(0o740)
        mode = stat.S_IMODE(output.stat().st_mode)
        xattr = False
        if hasattr(os, 'setxattr'):
            try:
                os.setxattr(str(output), b'user.humanize_test', b'retain metadata')
                xattr = True
            except OSError:
                pass  # This filesystem may not support user extended attributes.
        code, _, error = run([str(self.before), str(self.after), '--out', str(output)])
        self.assertEqual(code, 0, error)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), mode)
        if xattr:
            self.assertEqual(os.getxattr(str(output), b'user.humanize_test'), b'retain metadata')

    def test_windows_directory_junction_output_alias(self):
        if os.name != 'nt':
            self.skipTest('Windows junction behavior')
        actual = self.base / 'actual'
        actual.mkdir()
        alias = self.base / 'junction'
        result = subprocess.run(['cmd', '/d', '/c', 'mklink', '/J', str(alias), str(actual)],
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        source = actual / 'before.md'
        source.write_bytes(self.before.read_bytes())
        original = source.read_bytes()
        code, _, _ = run([str(source), str(self.after), '--out', str(alias / 'before.md')])
        self.assertEqual(code, 2)
        self.assertEqual(source.read_bytes(), original)
        output = actual / 'report.md'
        output.write_text('old report', encoding='utf-8')
        code, _, error = run([str(source), str(self.after), '--out', str(alias / 'report.md')])
        self.assertEqual(code, 0, error)
        self.assertIn('指标前后对比', output.read_text(encoding='utf-8'))
        self.assertTrue(os.path.samefile(alias, actual))

    def test_windows_existing_private_dacl_is_preserved(self):
        if os.name != 'nt':
            self.skipTest('Windows DACL preservation')
        import ctypes
        from ctypes import wintypes as W
        adv = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        ptr = ctypes.c_void_p
        adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [W.LPCWSTR, W.DWORD, ctypes.POINTER(ptr), ctypes.POINTER(W.DWORD)]
        adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = W.BOOL
        adv.GetSecurityDescriptorDacl.argtypes = [ptr, ctypes.POINTER(W.BOOL), ctypes.POINTER(ptr), ctypes.POINTER(W.BOOL)]
        adv.GetSecurityDescriptorDacl.restype = W.BOOL
        adv.SetNamedSecurityInfoW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ptr, ptr, ptr, ptr]
        adv.SetNamedSecurityInfoW.restype = W.DWORD
        adv.GetNamedSecurityInfoW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.POINTER(ptr)]
        adv.GetNamedSecurityInfoW.restype = W.DWORD
        adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [ptr, W.DWORD, W.DWORD, ctypes.POINTER(W.LPWSTR), ctypes.POINTER(W.DWORD)]
        adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = W.BOOL
        kernel.LocalFree.argtypes = [ptr]
        kernel.LocalFree.restype = ptr
        output = self.base / 'private-report.md'
        output.write_text('old private report', encoding='utf-8')
        def apply_dacl(sddl):
            descriptor, dacl = ptr(), ptr()
            present, defaulted = W.BOOL(), W.BOOL()
            self.assertTrue(adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None))
            try:
                self.assertTrue(adv.GetSecurityDescriptorDacl(descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)))
                self.assertEqual(adv.SetNamedSecurityInfoW(str(output), 1, 4 | 0x80000000, None, None, dacl, None), 0)
            finally:
                kernel.LocalFree(descriptor)
        apply_dacl('D:P(A;;FA;;;OW)')
        def read_dacl(path=output):
            descriptor = ptr()
            self.assertEqual(adv.GetNamedSecurityInfoW(str(path), 1, 4, None, None, None, None, ctypes.byref(descriptor)), 0)
            text = W.LPWSTR()
            try:
                self.assertTrue(adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, 4, ctypes.byref(text), None))
                return text.value
            finally:
                if text: kernel.LocalFree(ctypes.cast(text, ptr))
                kernel.LocalFree(descriptor)
        before = read_dacl()
        self.assertIn('P', before)
        original_copy = REPORT._copy_windows_dacl
        staged = []
        def copy_and_check(source, temp):
            original_copy(source, temp)
            self.assertEqual(temp.read_bytes(), b'')
            self.assertEqual(read_dacl(temp), before)
            staged.append(temp)
        with mock.patch.object(REPORT, '_copy_windows_dacl', side_effect=copy_and_check):
            code, _, error = run([str(self.before), str(self.after), '--out', str(output)])
        self.assertEqual(code, 0, error)
        self.assertTrue(staged)
        self.assertEqual(read_dacl(), before)
        self.assertIn('指标前后对比', output.read_text(encoding='utf-8'))
        self.assertEqual(list(self.base.glob('.humanize-report-*.tmp')), [])
        old = output.read_bytes()
        apply_dacl('D:P(A;;FRWD;;;OW)')
        try:
            readonly_dacl = read_dacl()
            code, stdout, error = run([str(self.before), str(self.after), '--out', str(output)])
            self.assertEqual(code, 2)
            self.assertNotIn('报告 →', stdout)
            self.assertEqual(output.read_bytes(), old)
            self.assertEqual(read_dacl(), readonly_dacl)
        finally:
            apply_dacl('D:P(A;;FA;;;OW)')

    def test_ratio_upper_bound_and_single_diff_preserve_report_content(self):
        samples = [('', ''), ('', 'a'), ('甲' * 300, '甲' * 150 + '乙' * 150),
                   ('abc abc', 'cab cab'), ('汉字🙂\n' * 100, '文字🙂\n' * 100)]
        for left, right in samples:
            self.assertEqual(REPORT._quick_ratio(left, right), difflib.SequenceMatcher(None, left, right).quick_ratio())
        p0, p1 = REPORT.profile(AI_TEXT, 'general', 'zh'), REPORT.profile(HUMAN_TEXT, 'general', 'zh')
        for renderer in (REPORT.build_md, REPORT.build_html):
            with mock.patch.object(REPORT, 'diff_blocks', wraps=REPORT.diff_blocks) as difference:
                page = renderer(AI_TEXT, HUMAN_TEXT, p0, p1, 'a', 'b', None, 'title')
                self.assertEqual(difference.call_count, 1)
                self.assertIn('逐段对照', page)
                self.assertIn('受保护内容核对', page)

    def test_bad_inputs_return_two(self):
        code, _, err = run([str(self.before), str(self.base / "missing.md")])
        self.assertEqual(code, 2)
        self.assertIn("无法读取", err)
        bad = self.base / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        code, _, err = run([str(self.before), str(self.after), "--semantic", str(bad)])
        self.assertEqual(code, 2)
        self.assertIn("语义判读", err)

    def test_unknown_genre_returns_two(self):
        code, _, err = run([str(self.before), str(self.after), "--genre", "poetry"])
        self.assertEqual(code, 2)
        self.assertIn("未知 --genre", err)


if __name__ == "__main__":
    unittest.main()
