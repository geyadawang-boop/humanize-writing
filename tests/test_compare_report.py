# -*- coding: utf-8 -*-
"""改前改后对比报告：指标表、分级清单、标红对照、语义判读合并与错误码。"""
import contextlib
import importlib.util
import io
import json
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
