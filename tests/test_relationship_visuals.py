"""Relationship examples, failure modes and browser checks for the public reader."""
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from markdown_it import MarkdownIt

from tools import claim_ledger, delivery, export_report, merge, render_html, report_visuals

DEMO = Path(__file__).resolve().parents[1] / "examples/service-delivery"
MD = DEMO / "report/research_report.md"
HTML = MD.with_suffix(".html")
SUPPLY = """**产业链图** 两路交付汇合[1]

|上游|下游|交付物|
|---|---|---|
|甲|丙|零件|
|乙|丙|模组|
|丙|丁|整机|
"""
SEQUENCE = """**时序图** 先请求再返回[1]

|发送方|接收方|消息|类型|
|---|---|---|---|
|终端|平台|报障|请求|
|平台|仓库|查询|请求|
|仓库|平台|缺货|返回|
|平台|终端|待料|返回|
"""


def draw(text):
    return report_visuals.illustrate(MarkdownIt("commonmark").enable("table"), text, {"1", "2"})


def diagrams(text):
    return [ET.fromstring(svg) for svg in re.findall(r"<svg .*?</svg>", text, re.S)]


def check_reader(browser, folder):
    """Called by the existing Chromium suite and by the public preview workflow."""
    from playwright.sync_api import expect

    errors = []
    page = browser.new_page(viewport={"width": 1180, "height": 1080}, device_scale_factor=1.5,
                            locale="zh-CN", offline=True)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_content(HTML.read_text(encoding="utf-8"))
    page.wait_for_selector("body.ready")
    page.evaluate("document.fonts.ready")
    expect(page.locator(".visual-index a")).to_have_count(4)
    for name in ("supply", "architecture", "sequence", "causal"):
        fig = page.locator(f'figure[data-visual="{name}"]')
        fig.evaluate("n => n.scrollIntoView({block:'center'})")
        # All text must be inside the viewBox and disjoint, including under the CJK font in CI.
        overlaps = fig.locator("svg").evaluate("""svg => {
          const v = svg.viewBox.baseVal;
          const issues = [], items = [...svg.querySelectorAll('text')];
          items.forEach((t, i) => {
            const a = t.getBBox();
            if (a.x < -1 || a.y < -1 || a.x+a.width > v.width+1 || a.y+a.height > v.height+1)
              issues.push(t.textContent);
            for (const u of items.slice(i+1)) {
              const b = u.getBBox();
              if (a.x < b.x+b.width && a.x+a.width > b.x && a.y < b.y+b.height && a.y+a.height > b.y)
                issues.push([t.textContent,u.textContent]);
            }
          });
          return issues;
        }""")
        assert not overlaps, (name, overlaps)
        fig.screenshot(path=folder / (name + ".png"), animations="disabled")
        fig.locator("[data-read=start]").click()
        count = fig.locator(".rel-steps li").count()
        for i in range(count):
            if i:
                fig.locator("[data-read=next]").click()
            expect(fig.locator(".rel-edge.selected")).to_have_attribute("data-edge", str(i))
            expect(fig.locator(".rel-node.selected")).to_have_count(2)
            expect(fig.locator("output")).to_contain_text(f"{i+1} / {count}")
            if name == "sequence" and i == 3:
                expect(fig.locator("output")).to_contain_text("暂无现货")
                fig.screenshot(path=folder / "sequence-focus.png", animations="disabled")
        expect(fig.locator("[data-read=next]")).to_be_disabled()
        fig.locator(".viz-label button").click()
        page.locator("#content [data-read=previous]").click()
        expect(page.locator("#content output")).to_contain_text(f"{count-1} / {count}")
        page.keyboard.press("Escape")
        expect(fig.locator("output")).to_contain_text(f"{count} / {count}")
        fig.locator("[data-read=start]").click()
        expect(fig.locator(".selected")).to_have_count(0)
        fig.locator("summary").click()
        expect(fig.locator("tbody tr")).to_have_count(count)
        fig.locator("summary").click()
    page.set_viewport_size({"width": 390, "height": 844})
    seq = page.locator('[data-visual="sequence"]')
    expect(seq.locator(".rel-steps")).to_be_visible()
    assert seq.evaluate("""fig => {
        const top = selector => fig.querySelector(selector).getBoundingClientRect().top;
        const counter = getComputedStyle(fig.querySelector('.rel-steps li'), '::before');
        const hint = getComputedStyle(fig.querySelector('.rel-scroll'), '::before');
        return top('.rel-player') < top('.rel-scroll') && top('.rel-scroll') < top('.rel-steps')
            && counter.whiteSpace === 'nowrap' && counter.flexShrink === '0'
            && hint.content.includes('左右滑动');
    }""")
    seq.locator("[data-read=start]").click()
    for _ in range(3):
        seq.locator("[data-read=next]").click()
    expect(seq.locator("output")).to_contain_text("暂无现货")
    assert seq.locator(".rel-scroll").evaluate("el => el.scrollLeft > 0")
    seq.locator(".rel-steps").screenshot(path=folder / "mobile-map.png", animations="disabled")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    page.close()


class RelationshipTests(unittest.TestCase):
    def test_public_report_is_reproducible_and_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.html"
            render_html.render(MD, out, DEMO, render_html.TEMPLATE_DIR / "report.html.j2")
            self.assertEqual(HTML.read_bytes(), out.read_bytes())
        body = HTML.read_text()
        self.assertFalse(delivery.html_errors(MD, DEMO))
        self.assertEqual(export_report.embed_images(body, DEMO), body)
        self.assertNotIn("<script src", body)
        self.assertEqual(body.count('class="relation-map"'), 4)
        self.assertEqual(body.count("查看原表"), 4)
        self.assertEqual(len(set(re.findall(r' id="([^"]+)"', body))), body.count(' id="'))

    def test_single_shared_endpoint_and_distinct_planes(self):
        _, arch, _, _ = diagrams(HTML.read_text())
        self.assertEqual(len(arch.findall('g[@data-node="工单网关"]')), 1)
        self.assertEqual(len(arch.findall('g[@class="rel-edge control"]')), 2)
        self.assertEqual(len(arch.findall('g[@class="rel-edge direct"]')), 5)
        self.assertEqual(arch.find('g[@data-node="工单网关"]').get("class"), "rel-node shared")
        md = MD.read_text().replace("权限服务 | 工单网关", "权限服务 | 调度中心")
        with self.assertRaisesRegex(ValueError, "执行组件"):
            report_visuals.validate(md, set("12345"))

    def test_each_supply_row_is_one_edge_including_long_routes(self):
        chart, = diagrams(draw(SUPPLY + "|甲|丁|保修服务|\n"))
        self.assertEqual(len(chart.findall('g[@data-edge]')), 4)
        direct = chart.find('g[@data-edge="3"]')
        self.assertEqual((direct.get("data-from"), direct.get("data-to")), ("甲", "丁"))
        self.assertGreaterEqual(direct.find("path").get("d").count(" H"), 2)
        self.assertEqual(len(chart.findall('g[@data-node]')), 4)

    def test_correlation_is_undirected_and_hypothesis_remains_visibly_labelled(self):
        cause = diagrams(HTML.read_text())[-1]
        observed = cause.find('g[@class="rel-edge association"]')
        self.assertIsNone(observed.find('path[@class="rel-tip"]'))
        self.assertEqual(len(cause.findall('g[@class="rel-edge hypothesis"]')), 2)
        self.assertEqual(cause.find('g[@data-node="停机缩短"]').get("class"), "rel-node")
        self.assertIn("备件有货 与 等料更短", cause.findtext("desc"))
        self.assertIn("待验证", cause.findtext("desc"))
        with self.assertRaisesRegex(ValueError, "证据"):
            report_visuals.validate(MD.read_text().replace("| 观察相关 |", "| 必然导致 |"), set("12345"))

    def test_sequence_uses_first_appearance_and_matches_returns(self):
        svg, = diagrams(draw(SEQUENCE))
        self.assertEqual([g.get('data-node') for g in svg.findall('g[@data-node]')], ["终端", "平台", "仓库"])
        self.assertEqual([g.get("data-edge") for g in svg.findall('g[@data-edge]')], ["0", "1", "2", "3"])
        self.assertEqual(len(svg.findall('g[@class="rel-edge reply"]')), 2)
        for bad in (SEQUENCE.replace("报障|请求", "报障|通知"), SEQUENCE.replace("仓库|平台|缺货", "平台|仓库|缺货"),
                    SEQUENCE + "|平台|终端|重复|返回|\n"):
            with self.assertRaisesRegex(ValueError, "反向的请求"):
                draw(bad)

    def test_ambiguous_or_overfull_diagrams_are_rejected(self):
        for bad in (SUPPLY + "|丁|甲|逆向|\n", SUPPLY + "|甲|丙|重复|\n",
                    SUPPLY + "|戊|己|服务|\n", SUPPLY + "|甲|甲|重入|\n",
                    SUPPLY.replace("上游|下游", "下游|上游"), SUPPLY.replace("[1]", "[3]"),
                    SUPPLY.replace("整机", "超过限定长度的产品名称"),
                    SEQUENCE + "|终端|甲|确认|通知|\n|甲|乙|转交|通知|\n|乙|丙|暂停|通知|\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                draw(bad)

    def test_legacy_image_and_mermaid_headings_remain_prose(self):
        for block in ("![旧图](../images/FIG-001.png)", "```mermaid\ngraph LR\nA-->B\n```"):
            md = "**架构图** 原方案[1]\n\n" + block
            self.assertEqual(report_visuals.signatures(md), [])
            self.assertEqual(draw(md), MarkdownIt("commonmark").enable("table").render(md))

    def test_escape_text_in_nodes_and_step_attributes(self):
        page = draw(SUPPLY.replace("甲", 'R&amp;D "A"'))
        svg, = diagrams(page)
        self.assertEqual(svg.find('g[@data-edge="0"]').get("data-from"), 'R&D "A"')
        self.assertIn("R&amp;D &quot;A&quot;", page)
        self.assertNotIn("onclick=", page)

    def test_ledger_keeps_types_direction_and_row_order(self):
        ledger = claim_ledger.build_ledger(SEQUENCE, [])
        for bad in (SEQUENCE.replace("请求", "通知"), SEQUENCE.replace("平台|仓库", "仓库|平台"),
                    SEQUENCE.replace("[1]", "[2]"), SEQUENCE.replace("查询", "删除")):
            self.assertTrue(any("图表" in e for e in claim_ledger.audit_text(bad, ledger)["errors"]))

    def test_assembly_resolves_citations_before_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            report = root / "report"
            report.mkdir()
            tag = "[[SRC|模拟|演示|记录|样例|2025-01-01|https://example.org/flow|2025-01-01|B]]"
            draft = report / "_draft_ch01_flow.md"
            draft.write_text("# 派单\n\n" + (SUPPLY + "\n" + SEQUENCE).replace("[1]", tag))
            with patch("sys.argv", ["merge.py", tmp]):
                self.assertEqual(merge.main(), 0)
            md = report / "_assembled_report.md"
            body = render_html.render_body(md, root)[2]
            self.assertEqual(body.count('href="#ref-1"'), 2)
            self.assertEqual(len(diagrams(body)), 2)
            draft.write_text(draft.read_text().replace("|查询|请求", "|查询|通知"))
            with patch("sys.argv", ["merge.py", tmp]), self.assertRaisesRegex(SystemExit, "返回"):
                merge.main()
