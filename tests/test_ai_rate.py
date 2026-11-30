# -*- coding: utf-8 -*-
"""ai_rate：模型契约、评分输出与命令行。

重点守住四条边界：
1. 分数必须在 0–1 之间，且显式标记“不是作者判断”；
2. 短文本拒绝评分，而不是给一个看似精确的数字；
3. 模型文件里的指标与校准表必须存在，报告不能凭空引用；
4. 分布外文本返回 out_of_domain 且不给分；长文逐窗检查，个别异常窗剔除后其余
   有效窗口照常汇总，分数与贡献取自同一有效窗口；全部分窗异常才整篇拒分。
   未声明文体默认不评分，显式适用声明才进入以上给分流程。
"""
import importlib.util
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("hw_ai_rate", ROOT / "scripts" / "ai_rate.py")
R = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(R)

MODEL_PATH = ROOT / "models" / "zh_hc3_logreg_v1.json"
MODEL = json.loads(MODEL_PATH.read_text(encoding="utf-8"))

HUMANISH = (
    "我到的时候，摊子还没收。老板蹲在小马扎上剥蒜，脚边一只搪瓷盆，"
    "盆里的水浑着，浮着几片香菜叶。他抬头看了我一眼，说今天没面了，"
    "锅里那点汤是给自己留的。我说那就算了。他说你等等，起身去后面，"
    "翻出一个塑料袋，里面是半把挂面，硬塞给我，说回去自己下，别放太多盐。"
)
LONG_AIISH = (
    "首先，我们需要明确问题的核心。其次，从多个维度来看，这一现象既涉及个体选择，"
    "也涉及结构性因素。值得注意的是，相关研究已经表明，二者之间存在复杂的互动关系。"
    "综上所述，只有在充分理解其内在逻辑的基础上，才能形成更为全面的认识。"
) * 3
# 拼接训练域内的人类回答，得到超过 1400 字、不会被分布外规则拦截的长文本
LONG_DOMAIN_TEXT = "\n\n".join(
    json.loads(line)["human"]
    for line in (ROOT / "corpora" / "pairs" / "hc3_test.jsonl").read_text(encoding="utf-8").splitlines()[:12]
    if line.strip()
)


def vec_with_z(n, mult):
    vec = list(MODEL["mu"])
    for j in range(n):
        vec[j] = MODEL["mu"][j] + mult * MODEL["sd"][j]
    return vec


class ModelContractTest(unittest.TestCase):
    def test_model_metadata(self):
        self.assertEqual(MODEL["tool"], "ai_rate")
        self.assertEqual(len(MODEL["feature_names"]), 31)
        self.assertEqual(len(MODEL["w"]), 31)
        self.assertIn("platt", MODEL)

    def test_metrics_registered(self):
        m = MODEL["metrics"]["test"]
        self.assertEqual(m["n_pairs"], 713)
        self.assertGreaterEqual(m["auc"], 0.90)
        self.assertLessEqual(m["auc_ci95"][0], m["auc"])
        self.assertGreaterEqual(m["auc_ci95"][1], m["auc"])
        self.assertTrue(MODEL["calibration_table"])

    def test_calibration_is_monotonic_on_raw(self):
        self.assertGreater(MODEL["platt"]["a"], 0)
        at_mean = R.calibrated(MODEL, [MODEL["mu"]])[0]
        self.assertGreater(at_mean, 0.0)
        self.assertLess(at_mean, 1.0)
        lo = R.calibrated(MODEL, [[v - 1.0 for v in MODEL["mu"] * 1]])[0]
        self.assertGreaterEqual(lo, 0.0)


class PredictTest(unittest.TestCase):
    def test_short_text_refused(self):
        out = R.predict_text(MODEL, "太短了。")
        self.assertEqual(out["status"], "insufficient")
        self.assertNotIn("score", out)

    def test_normal_text_shape(self):
        out = R.predict_text(MODEL, HUMANISH, genre="qa")
        self.assertEqual(out["status"], "ok")
        self.assertGreaterEqual(out["score"], 0.0)
        self.assertLessEqual(out["score"], 1.0)
        self.assertEqual(out["is_authorship_judgment"], False)
        self.assertEqual(len(out["top_features"]), 8)
        self.assertEqual(out["score_window"], 1)
        self.assertEqual(out["usable_windows"], 1)
        self.assertEqual(out["coverage_status"], "full")
        self.assertNotIn("window_checks", out)
        self.assertIn(out["band"], {"偏低", "不确定", "偏高"})
        self.assertTrue(out["warnings"])
        self.assertIn("不是", out["note"])

    def test_discrete_inclusive_quartiles_and_representative_window(self):
        # Inclusive nearest order statistics, ties upward. Q2 remains an actual
        # upper-median window, so its feature vector and score stay paired.
        cases = [
            ([0.4], [], [0.4, 0.4], 1),
            ([0.2, 0.8], [], [0.2, 0.8], 2),
            ([0.8, 0.2], [], [0.2, 0.8], 1),
            ([0.9, 0.1, 0.5], [], [0.5, 0.9], 3),
            ([0.9, 0.1, 0.7, 0.3], [], [0.3, 0.7], 3),
            ([0.2, 0.99, 0.8], [1], [0.2, 0.8], 3),
        ]
        for scores, excluded, expected_iqr, expected_window in cases:
            with self.subTest(scores=scores, excluded=excluded):
                segs = [('w' + str(i), '窗口' + str(i)) for i in range(len(scores))]
                vectors = [[i] for i in range(len(scores))]
                with mock.patch.object(R.F, 'windows', return_value=segs), \
                     mock.patch.object(R.F, 'vector', side_effect=vectors), \
                     mock.patch.object(R, '_z_reasons', side_effect=lambda m, v: ['excluded'] if v[0] in excluded else []), \
                     mock.patch.object(R, 'calibrated', side_effect=lambda m, vs: [scores[vs[0][0]]]), \
                     mock.patch.object(R, '_ranked', side_effect=lambda m, v, *args: [{'window_vector': v[0]}]):
                    out = R.predict_text(MODEL, '测' * 1500, genre="qa")
                self.assertEqual(out['score_iqr'], expected_iqr)
                self.assertEqual(out['score_window'], expected_window)
                self.assertEqual(out['score'], scores[expected_window - 1])
                self.assertEqual(out['top_features'], [{'window_vector': expected_window - 1}])
                self.assertLessEqual(out['score_iqr'][0], out['score'])
                self.assertLessEqual(out['score'], out['score_iqr'][1])

    def test_unspecified_genre_abstains_without_claiming_domain(self):
        for genre in (None, '', ' \t '):
            with self.subTest(genre=genre):
                out = R.predict_text(MODEL, HUMANISH, genre=genre)
                self.assertEqual(out['status'], 'out_of_domain')
                self.assertEqual(out['abstention_reason'], 'genre_unspecified')
                for key in ('score', 'score_iqr', 'band', 'score_window'):
                    self.assertNotIn(key, out)
                report = R.format_report(out)
                self.assertIn('缺少文体声明', report)
                self.assertNotIn('该文本不在模型训练分布内', report)
                self.assertEqual(out['top_features'], R._ranked(MODEL, R.F.vector(HUMANISH)))

    def test_100_and_1400_cjk_boundaries_with_explicit_domain(self):
        for size in (99, 100, 1400, 1401):
            with self.subTest(size=size), mock.patch.object(R.F, 'vector', return_value=MODEL['mu']):
                out = R.predict_text(MODEL, '汉' * size, genre='qa')
                self.assertEqual(out['status'], 'insufficient' if size < 100 else 'ok')
                if size == 1400:
                    self.assertEqual(out['windows'], 1)

    def test_declared_genre_out_of_domain(self):
        out = R.predict_text(MODEL, HUMANISH, genre="fiction")
        self.assertEqual(out["status"], "out_of_domain")
        for key in ("score", "score_iqr", "band"):
            self.assertNotIn(key, out)
        self.assertTrue(out["reasons"])
        self.assertEqual(len(out["top_features"]), 8)
        self.assertEqual(out["is_authorship_judgment"], False)

    def test_genre_aliases_are_exact(self):
        base = vec_with_z(0, 0)
        for genre in ("问答", "问答体", "中文问答", "百科", "百科体", "中文百科",
                      "qa", "Q&A", " QA ", "encyclopedia"):
            with self.subTest(genre=genre):
                _, reasons = R.domain_check(MODEL, HUMANISH, base, genre=genre)
                self.assertEqual(reasons, [])
        for genre in ("fiction", "小说", "非问答小说", "问答小说",
                      "fiction encyclopedia", "expository", "wiki", "not qa"):
            with self.subTest(genre=genre):
                _, reasons = R.domain_check(MODEL, HUMANISH, base, genre=genre)
                self.assertTrue(reasons)

    def test_z_threshold_boundary(self):
        cases = (
            (5, 5.0, False),
            (6, 4.0, False),
            (6, 4.001, True),
            (6, -5.0, True),
            (31, 5.0, True),
        )
        for n, mult, expect in cases:
            with self.subTest(n=n, mult=mult):
                _, reasons = R.domain_check(MODEL, HUMANISH, vec_with_z(n, mult), genre="qa")
                self.assertEqual(bool(reasons), expect)

    def test_one_window_out_of_domain_is_excluded(self):
        original = R.F.vector
        calls = {"n": 0}

        def fake_vector(seg):
            calls["n"] += 1
            if calls["n"] == 2:
                return vec_with_z(6, 5.0)
            return original(seg)

        with mock.patch.object(R.F, "vector", side_effect=fake_vector):
            out = R.predict_text(MODEL, LONG_DOMAIN_TEXT, genre="qa")
        self.assertEqual(out["status"], "ok")
        self.assertEqual(len(out["window_checks"]), out["windows"])
        self.assertEqual(out["usable_windows"], out["windows"] - 1)
        self.assertEqual(out["coverage_status"], "partial")
        self.assertIn("不代表全文", out["note"])
        self.assertIn("未触发不等于已确认属于训练分布", out["note"])
        self.assertEqual(out["window_checks"][1]["status"], "out_of_domain")
        self.assertNotIn("score", out["window_checks"][1])
        self.assertTrue(out["window_checks"][1]["reasons"])
        self.assertTrue(out["window_checks"][1]["top_features"])
        ok_windows = [c for c in out["window_checks"] if c["status"] == "ok"]
        self.assertTrue(ok_windows)
        self.assertTrue(all("score" in c for c in ok_windows))
        self.assertNotEqual(out["score_window"], 2)
        self.assertTrue(any("未计入汇总" in w for w in out["warnings"]))
        report = R.format_report(out)
        self.assertTrue(report.startswith("有效窗口参考值 "))
        self.assertIn("有效 %d/%d 窗" % (out["usable_windows"], out["windows"]), report)

    def test_all_windows_out_of_domain_rejects_text(self):
        with mock.patch.object(R.F, "vector", return_value=vec_with_z(6, 5.0)):
            out = R.predict_text(MODEL, LONG_DOMAIN_TEXT, genre="qa")
        self.assertEqual(out["status"], "out_of_domain")
        self.assertEqual(out["usable_windows"], 0)
        self.assertNotIn("score", out)
        self.assertNotIn("band", out)
        self.assertTrue(out["window_checks"])
        self.assertTrue(all(c["status"] == "out_of_domain" for c in out["window_checks"]))
        self.assertTrue(all("score" not in c for c in out["window_checks"]))
        self.assertTrue(all(c["reasons"] for c in out["window_checks"]))

    def test_single_window_out_of_domain_rejects_text(self):
        with mock.patch.object(R.F, "vector", return_value=vec_with_z(6, 5.0)):
            out = R.predict_text(MODEL, HUMANISH, genre="qa")
        self.assertEqual(out["status"], "out_of_domain")
        self.assertNotIn("score", out)
        self.assertNotIn("window_checks", out)

    def test_out_of_domain_outputs_do_not_leak_score(self):
        out = R.predict_text(MODEL, HUMANISH, genre="fiction")
        report = R.format_report(out)
        self.assertNotIn("参考值", report)
        self.assertNotIn("IQR", report)
        self.assertIn("原因", report)
        p = ROOT / "tests" / "tmp_ood_sample.md"
        try:
            p.write_text(HUMANISH, encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = R.main(["predict", str(p), "--json", "--genre", "fiction"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())["results"][0]["result"]
            self.assertEqual(data["status"], "out_of_domain")
            for key in ("score", "score_iqr", "band"):
                self.assertNotIn(key, data)
        finally:
            if p.exists():
                p.unlink()

    def test_long_text_windows_aligned(self):
        self.assertGreater(R.cjk_len(LONG_DOMAIN_TEXT), 1400)
        out = R.predict_text(MODEL, LONG_DOMAIN_TEXT, genre="qa")
        self.assertEqual(out["status"], "ok")
        self.assertGreater(out["windows"], 1)
        self.assertEqual(out["usable_windows"], out["windows"])
        self.assertEqual(out["coverage_status"], "full")
        self.assertEqual(len(out["window_checks"]), out["windows"])
        idx = out["score_window"] - 1
        self.assertEqual(out["window_checks"][idx]["score"], out["score"])
        self.assertEqual(
            [it["name"] for it in out["window_checks"][idx]["top_features"]],
            [it["name"] for it in out["top_features"][:3]],
        )

    def test_iqr_brackets_score(self):
        out = R.predict_text(MODEL, LONG_AIISH, genre="qa")
        self.assertEqual(out["status"], "ok")
        self.assertGreaterEqual(out["windows"], 1)
        self.assertLessEqual(out["windows"], 8)
        self.assertGreaterEqual(out["score_iqr"][0], 0.0)
        self.assertLessEqual(out["score_iqr"][1], 1.0)

    def test_deterministic(self):
        a = R.predict_text(MODEL, HUMANISH, genre="qa")["score"]
        b = R.predict_text(MODEL, HUMANISH, genre="qa")["score"]
        self.assertEqual(a, b)

    def test_band_boundaries(self):
        self.assertEqual(R.band_of(0.1), "偏低")
        self.assertEqual(R.band_of(0.9), "偏高")
        self.assertNotEqual(R.band_of(0.1), R.band_of(0.9))


class CliTest(unittest.TestCase):
    def test_predict_json(self):
        p = ROOT / "tests" / "tmp_predict_sample.md"
        try:
            p.write_text(HUMANISH, encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = R.main(["predict", str(p), "--json", "--genre", "qa"])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["results"][0]["result"]["status"], "ok")
        finally:
            if p.exists():
                p.unlink()

    def test_cli_default_is_observation_only(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'prose.md'
            path.write_text(HUMANISH, encoding='utf-8')
            for flags in ([], ['--json'], ['--genre', '   ', '--json']):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(R.main(['predict', str(path)] + flags), 0)
                text = out.getvalue()
                if '--json' in flags:
                    result = json.loads(text)['results'][0]['result']
                    self.assertEqual(result['abstention_reason'], 'genre_unspecified')
                    self.assertNotIn('score', result)
                else:
                    self.assertIn('缺少文体声明', text)
                    self.assertNotIn('参考值', text)

    def test_explain_runs(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = R.main(["explain"])
        self.assertEqual(rc, 0)
        self.assertIn("sent_len", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
