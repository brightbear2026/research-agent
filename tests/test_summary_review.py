"""Reader questions stay together and qualifications stay attached to each answer."""
from pathlib import Path
import tempfile
import unittest

from tools import analysis_review, qc, render_html, synthesis
from tests.test_source_comparison import DEMO, MD


class SummaryTests(unittest.TestCase):
    def test_observations_are_editorial_not_a_verdict(self):
        text = """# 综合摘要

本报告把效果定义为毕业六个月后的就业率。

### 职业培训还是校内课程更有效？

**判断** 头部学校各有优势，信心为中等，因为尚无就业数据。

**证据边界** 若补齐就业数据，提高H1权重。
"""
        rep = qc.Report()
        qc.check_readability(rep, text, "标准", strict=True)
        signals = [w for w in rep.warnings if qc._categorize_warning(w) == "summary_review"]
        self.assertEqual(len(signals), 4, signals)
        for word in ("头部学校", "信心", "相对优劣", "H1"):
            self.assertTrue(any(word in w for w in signals))
        self.assertFalse(any("摘要复核" in e for e in rep.errors))

    def test_scoped_answer_rubric_quotes_and_dates(self):
        text = """## 执行摘要

### 甲方案还是乙方案更有效？

**判断：** 两方都能受益，现有数据无法比较。大型医院指床位超过一千张的医院。
对象为2026年H1的患者。甲方技术领先且客户较多。

**为什么** 假设H1已经在试点中验证，95%置信区间仍较宽。

> 信心为中等，提高H2权重。

~~~
信心为中等，头部厂商更好。
~~~

### 能否缩短等候时间？

**判断** 试点确实缩短了等候时间，信心为中等。

**为什么** 信心分级依据为独立试点数量，两个试点得到同方向结果为中等。

# 第1章

### 其他

**判断** 核心平台，置信度高。
"""
        self.assertEqual(synthesis.summary_signals(text), [])

    def test_multiple_analysis_blocks_preserve_citations_and_order(self):
        def item(i):
            return {"question": f"问题{i}", "judgment": "已有观察", "hypotheses": {},
                    "facts": [], "preferred": None, "gap": "尚缺证据", "action": "复核",
                    "comparison": f"结果[{i}]", "change_if": "若补齐数据则重估"}
        entries = {"D1": item(1), "D2": item(2)}
        text = ("### 谁受益？\n\n甲。\n\n<!-- analysis:D2 -->\n\n"
                "### 为什么？\n\n原因。\n\n<!-- analysis:D1 -->")
        new = analysis_review.insert(text, entries, reader_first=True)
        self.assertLess(new.index("原因。"), new.index("问题2"))
        self.assertLess(new.index("问题2"), new.index("问题1"))
        self.assertEqual(new.count("结果[1]"), 1)
        self.assertEqual(analysis_review.verify_visible(entries, new), [])
        legacy = analysis_review.insert(text, entries)
        self.assertLess(legacy.index("问题2"), legacy.index("原因。"))
        ordered = "### 原题一\n\n### 原题二\n\n<!-- analysis:D2 -->\n\n<!-- analysis:D1 -->"
        self.assertEqual(analysis_review.insert(ordered, entries, reader_first=True),
                         analysis_review.insert(ordered, entries))
        with self.assertRaises(ValueError):
            analysis_review.insert(text.replace("D2", "D1"), entries, reader_first=True)

    def test_threshold_lab_needs_explicit_boolean_and_keeps_static_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            source, out = Path(folder) / "sample.md", Path(folder) / "out.html"
            for flag in ("", "threshold_lab: false", 'threshold_lab: "false"', "threshold_lab: true"):
                with self.subTest(flag=flag):
                    source.write_text(MD.read_text().replace("threshold_lab: true", flag))
                    render_html.render(source, out, DEMO, render_html.TEMPLATE_DIR / "report.html.j2")
                    page = out.read_text()
                    self.assertIn('class="table-wrap threshold-table"', page)
                    self.assertIn("高于 86% 且不超过 92%", page)
                    self.assertIn(".threshold-table td", page)
                    self.assertEqual("all('article > .threshold-table')" in page, flag == "threshold_lab: true")
