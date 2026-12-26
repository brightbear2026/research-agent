"""Native figures must stay faithful to the table in both reading modes."""
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from markdown_it import MarkdownIt

from tools import claim_ledger, delivery, export_report, merge, render_html, report_visuals


def render(source, refs=("1",)):
    return report_visuals.illustrate(MarkdownIt("commonmark").enable("table"), source, set(refs))


def chart(name, rows, unit="工时（人时）"):
    return f"**{name}** 处理时间变化[1]\n\n|分组|{unit}|\n|---|---|\n{rows}\n"


FLOW = """**流向图** 首次转人工和重开工单汇入同一队列[1]

|入口|出口|数量（张）|
|---|---|---|
|自动|完成|630|
|自动|人工|90|
|转接|人工|280|
"""
STEPS = """**决策图** 小范围试排前先检查负荷[1]

|判断条件|满足时|不满足时|
|---|---|---|
|有记录吗？|继续|补记录|
|高峰负荷下降吗？|试排|维持原排班|
"""


class VisualTests(unittest.TestCase):
    def test_flow_totals_and_widths_are_derived_from_rows(self):
        result = render(FLOW)
        self.assertEqual(render(FLOW.replace("\n", "\r\n")), result)
        self.assertEqual(result.count("<table>"), 1)
        self.assertEqual(result.count('role="img"'), 2)
        self.assertIn("<summary>查看原表</summary>", result)
        for svg in re.findall("<svg .*?</svg>", result, re.S):
            doc = ElementTree.fromstring(svg)
            self.assertIn("自动 → 人工 → 90", doc.findtext("desc"))
            self.assertEqual([node.text for node in doc.findall('text[@class="number"]')],
                             ["720", "280", "630", "370"])
            widths = [float(re.search("v([0-9.]+)", path.attrib["d"])[1]) for path in doc.findall("path")]
            self.assertAlmostEqual(widths[0], widths[1] * 7)
            self.assertAlmostEqual(widths[1] / sum(widths), .09)

    def test_waterfall_follows_signed_changes_and_handles_decimals(self):
        result = render(chart("瀑布图", "|原值|1.2|\n|节约|−0.8|\n|返工|+0.1|\n|现值|0.5|"))
        self.assertEqual(result.count('class="bridge"'), 6)
        self.assertIn('class="value">−0.8<', result)
        self.assertIn('class="value">+0.1<', result)
        self.assertEqual(result.count('class="total"'), 4)

    def test_bars_trend_labels_and_unique_ids(self):
        result = render(chart("对比图", "|A & B|1,000|\n|C|0|", "用量（token）") + "\n" +
                        chart("趋势图", "|2023年|2|\n|2024年|4|\n|2025年|1|"))
        self.assertIn('class="measure-bar"', result)
        self.assertIn("A &amp; B", result)
        self.assertIn('width="0.00"', result)
        self.assertIn("用量（token）", result)
        self.assertEqual(result.count('<polyline'), 2)
        ids = re.findall(r' id="([^"]+)"', result)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("visual-2", ids)

    def test_exits_do_not_become_prerequisites(self):
        result = render(STEPS)
        self.assertIn('<div class="exit"><b>否</b>补记录', result)
        self.assertIn('<div class="pass"><b>是</b>试排', result)
        self.assertNotIn("<svg", result)
        for invalid in (STEPS.replace("继续", "试排"), STEPS.replace("|试排|", "|继续|"),
                        STEPS.replace("补记录", "继续"),
                        STEPS.replace("|满足时|不满足时|", "|不满足时|满足时|")):
            with self.assertRaises(ValueError):
                render(invalid)

    def test_do_not_guess_data_or_sources(self):
        for source in (chart("趋势图", "|2020|10|\n|2022|12|\n|2023|13|"),
                       chart("瀑布图", "|原值|5|\n|变化|-1|\n|现值|6|"),
                       chart("对比图", "|A|5|\n|B|12%|"), chart("对比图", "|A|5|\n|B|—|"),
                       chart("对比图", "|A|5|\n|B|4|", "金额"), chart("对比图", "|A|5|\n|A|4|"),
                       FLOW.replace("[1]", ""), FLOW.replace("[1]", "[1][2]"),
                       FLOW.replace("90", "0"), FLOW.replace("90", "30|60"),
                       FLOW.replace("转接", "自动"), FLOW.replace("转接", "转接[1]"),
                       FLOW.replace("转接", "<b>转接</b>"), "**流向图** 处理时间[1]\n"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                render(source)

    def test_unmarked_tables_and_examples_are_unchanged(self):
        source = "```md\n" + FLOW + "```\n\n" + FLOW.split("\n\n")[1]
        self.assertEqual(render(source), MarkdownIt("commonmark").enable("table").render(source))
        self.assertEqual(report_visuals.signatures(source), [])

    def test_editor_cannot_swap_amounts_between_paths_or_change_sources(self):
        ledger = claim_ledger.build_ledger(FLOW, [])
        self.assertFalse(claim_ledger.audit_text(FLOW, ledger)["errors"])
        for change in (FLOW.replace("630", "XX").replace("90", "630").replace("XX", "90"),
                       FLOW.replace("[1]", "[2]"), FLOW.replace("**流向图**", "数据")):
            errors = claim_ledger.audit_text(change, ledger)["errors"]
            self.assertTrue(any("图表" in e for e in errors))

    def test_reasoning_requires_complete_groups(self):
        partial = ('<p class="line reason"><strong>可能机制</strong>原文</p>\n'
                   '<p class="line reason"><strong>另一种解释</strong>补充信息</p>')
        self.assertEqual(report_visuals.reasoning(partial), partial)
        full = partial + '<p class="line test"><strong>如何验证</strong>核对原文</p>'
        self.assertIn('class="test-path"', report_visuals.reasoning(full))
        self.assertIn(full, report_visuals.reasoning(full))

    def test_draft_assembly_export_and_geometry_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            report = root / "report"
            report.mkdir()
            tag = "[[SRC|统计|模拟|台账|示例|2025-03-01|https://example.org/demo|2025-04-01|B]]"
            draft = report / "_draft_ch01_demo.md"
            draft.write_text("# 流向\n\n" + FLOW.replace("[1]", tag), encoding="utf-8")
            with patch("sys.argv", ["merge.py", tmp]):
                self.assertEqual(merge.main(), 0)
            md = report / "_assembled_report.md"
            self.assertIn("visuals: true", md.read_text(encoding="utf-8"))
            dest = md.with_suffix(".html")
            render_html.render(md, dest, root, render_html.TEMPLATE_DIR / "report.html.j2")
            page = dest.read_text(encoding="utf-8")
            self.assertFalse(delivery.html_errors(md, root))
            self.assertIn('href="#ref-1"', page.split('</figcaption>')[0])
            self.assertIn('<svg class="wide"', export_report.embed_images(page, root))
            dest.write_text(page.replace('class="band band-0" d="M', 'class="band band-0" d="M1', 1),
                            encoding="utf-8")
            self.assertTrue(any("图解" in msg for msg in delivery.html_errors(md, root)))
            draft.write_text(draft.read_text().replace("630", "缺失"))
            with patch("sys.argv", ["merge.py", tmp]), self.assertRaisesRegex(SystemExit, "图表"):
                merge.main()
