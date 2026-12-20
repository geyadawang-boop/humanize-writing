"""Regression cases for localized edits and Markdown code boundaries."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import compare_report as report
import ai_smell_lint as lint
import guard_text as guard


class RevisionEdges(unittest.TestCase):
    def test_repeated_paragraph_change_and_insertion_counts(self):
        rows = ['我们站在门口听着大雨。'] * 230
        before = '\n\n'.join(rows)
        changed = '\n\n'.join(rows[:10] + ['我们站在门口听着大雪。'] + rows[11:])
        inserted = '\n\n'.join(rows[:10] + ['中间补充的段落。'] + rows[10:])
        self.assertEqual(report.change_summary(before, changed), dict(modified=1, added=0, deleted=0))
        self.assertEqual(report.change_summary(before, inserted), dict(modified=0, added=1, deleted=0))

    def test_repeated_paragraph_single_edit_is_local(self):
        before = '甲' * 100 + '乙' + '甲' * 100
        after = '甲' * 100 + '丙' + '甲' * 100
        self.assertEqual(report.inline_diff(before, after, 'html'),
                         '甲' * 100 + '<del>乙</del><ins>丙</ins>' + '甲' * 100)
        self.assertEqual(report.inline_diff(before, after, 'md'),
                         '甲' * 100 + '~~乙~~**丙**' + '甲' * 100)

    def test_tilde_and_long_closer_exclude_code_only(self):
        for fence, close in [('~~~text', '~~~~'), ('```text', '````')]:
            body = lint.strip_markdown('正文甲。\n' + fence + '\n代码乙。\n' + close + '\n正文丙。')
            self.assertIn('正文甲', body)
            self.assertIn('正文丙', body)
            self.assertNotIn('代码乙', body)
            changed = ('正文甲。\n' + fence + '\n代码丙。\n' + close + '\n正文丙。')
            original = ('正文甲。\n' + fence + '\n代码乙。\n' + close + '\n正文丙。')
            self.assertTrue(guard.compare(original, changed)['hard'])

    def test_sparse_long_edits_and_html_escaping(self):
        before = '甲<&' * 1800
        inserted = before[:100] + '插入' + before[100:4100] + '补充' + before[4100:]
        for mode, added, removed in [('html', '<ins>', '<del>'), ('md', '**', '~~')]:
            forward = report.inline_diff(before, inserted, mode)
            backward = report.inline_diff(inserted, before, mode)
            self.assertNotIn(removed, forward)
            self.assertNotIn(added, backward)
            self.assertEqual(forward.count(added), 2 if mode == 'html' else 4)
            self.assertEqual(backward.count(removed), 2 if mode == 'html' else 4)
        after = before[:100] + '乙' + before[101:5000] + '丙' + before[5001:]
        page = report.inline_diff(before, after, 'html')
        self.assertEqual(page.count('<del>'), 2)
        self.assertNotIn('<&', page)
        for mode, deletion, insertion in [('html', '<del>乙</del>', '<ins>丙</ins>'),
                                           ('md', '~~乙~~', '**丙**')]:
            self.assertIn(deletion, report.inline_diff('甲' * 3000 + '乙', '甲' * 3000, mode))
            self.assertIn(insertion, report.inline_diff('甲' * 3000, '甲' * 3000 + '丙', mode))

    def test_frontmatter_is_not_prose_but_remains_protected(self):
        prose = '维修人员核对设备，记录温度和运行时间。' * 20
        metadata = '---\ntitle: 赋能\nkeywords: [赋能,赋能,深耕,深耕,深耕]\n---\n'
        self.assertEqual(lint.strip_markdown(metadata + prose), prose)
        self.assertEqual(report.profile(metadata + prose, 'general', 'zh'),
                         report.profile(prose, 'general', 'zh'))
        self.assertTrue(guard.compare(metadata + prose, metadata.replace('赋能', '标题') + prose)['hard'])
        for text in ['---\n散文段落\n---\n正文', '~~~text\n未闭合正文']:
            self.assertIn('正文', lint.strip_markdown(text))

    def test_run_count_matches_original_character_definition(self):
        import re
        for text in ['', '甲乙abc丙。丁', '甲' * 57515, '𠀀éＡ中\n文']:
            self.assertEqual(lint.chinese_len(text), len(re.findall(r'[\u4e00-\u9fff]', text)))

    def test_unclosed_fence_and_url_separator_remain_readable(self):
        self.assertIn('正文', lint.strip_markdown('```text\n正文\n`变量`'))
        self.assertIn('https://example.com', lint.strip_block_metadata('---\nhttps://example.com\n---'))
        for block in ['~~~text\n这表明\n~~~~\n', '---\ntitle: 这表明\n---\n']:
            self.assertEqual(lint.veto_observations(block), [])
        self.assertTrue(lint.veto_observations('## 首先，检查\n这表明'))


if __name__ == '__main__':
    unittest.main()
