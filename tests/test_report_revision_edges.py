"""Regression cases for localized edits and Markdown code boundaries."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import compare_report as report
import ai_smell_lint as lint


class RevisionEdges(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
