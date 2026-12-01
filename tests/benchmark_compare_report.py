# -*- coding: utf-8 -*-
"""Run separately from unittest: python -B tests/benchmark_compare_report.py.

Nonempty generated long drafts; timings are observations, not pass thresholds.
Use the same Python/machine/run count on each revision. CLI files are temporary.
"""
import contextlib
import hashlib
import io
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import compare_report as report


def drafts(case):
    rows = []
    for i in range(800 if case == 'structured' else 640):
        prose = (f'维修人员核对第{i}号设备，记录温度和运行时间，再将照片交给负责人。'
                 '确认安全后，工作人员关闭电源，更换损坏的零件。'
                 '雨停之后，陈禾沿着仓库墙根检查，又把裂口的位置记在蓝色本子上。')
        if case == 'structured':
            prose = f'## 设备记录 {i}\n\n' + prose + f'\n\n[记录{i}](https://example.test/{i})，参数为 `sensor_{i}`。'
        rows.append(prose)
    before = '\n\n'.join(rows) + '\n\nA | B\n--- | ---\n旧值 | 待核对\n'
    after = '\n\n'.join(p.replace('记录温度', '记录压力') if i % 80 == 0 else p
                        for i, p in enumerate(rows)) + '\n\nA | B\n--- | ---\n新值 | 已核对\n'
    return before, after


def main(runs=3):
    results = {'python': sys.version, 'runs': runs, 'cases': {}}
    for case in ('narrative', 'structured'):
        before, after = drafts(case)
        p0, p1 = report.profile(before, 'general', 'zh'), report.profile(after, 'general', 'zh')
        assert p0['status'] == p1['status'] == 'ok'
        result = {'characters': [len(before), len(after)], 'statuses': ['ok', 'ok'], 'formats': {}}
        with tempfile.TemporaryDirectory(prefix='humanize-benchmark-') as tmp:
            root = Path(tmp)
            a, b = root / 'before.md', root / 'after.md'
            a.write_text(before, encoding='utf-8')
            b.write_text(after, encoding='utf-8')
            for fmt, renderer in (('md', report.build_md), ('html', report.build_html)):
                render, cli = [], []
                for _ in range(runs):
                    start = time.perf_counter()
                    page = renderer(before, after, p0, p1, 'before.md', 'after.md', None, 'Long draft benchmark')
                    render.append(time.perf_counter() - start)
                    start = time.perf_counter()
                    with contextlib.redirect_stdout(io.StringIO()):
                        code = report.main([str(a), str(b), '--language', 'zh', '--format', fmt,
                                            '--out', str(root / ('report.' + fmt))])
                    cli.append(time.perf_counter() - start)
                    assert code == 0
                assert '逐段对照' in page and '受保护内容核对' in page
                result['formats'][fmt] = {'render_seconds': render, 'cli_seconds': cli,
                    'render_median': statistics.median(render), 'cli_median': statistics.median(cli),
                    'sha256': hashlib.sha256(page.encode('utf-8')).hexdigest(), 'bytes': len(page.encode('utf-8'))}
        results['cases'][case] = result
    print(json.dumps(results, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
