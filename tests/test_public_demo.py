"""Check the public walkthrough against the same reader users open after cloning."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import tempfile
import unittest

from tests import requires_chromium
from tools import analysis_review
from tools.delivery import html_errors
from tools.render_html import TEMPLATE_DIR, render

DEMO = Path(__file__).resolve().parents[1] / "examples/helpdesk"
MD = DEMO / "report/research_report.md"
EXPLANATION = DEMO / "report/explanation.md"


def capture_demo(folder: Path):
    """Recreate the public screenshots from public, simulated inputs only."""
    from playwright.sync_api import sync_playwright, expect
    from tools.browser_runtime import launch_chromium

    folder.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = launch_chromium(playwright)
        try:
            page = browser.new_page(viewport={"width": 1180, "height": 870},
                                    device_scale_factor=1.5, locale="zh-CN", offline=True)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.set_content(MD.with_suffix(".html").read_text(encoding="utf-8"))
            page.wait_for_selector("body.ready")
            page.evaluate("document.fonts.ready")
            expect(page.locator(".metric-table tbody tr")).to_have_count(3)
            assert page.locator(".group-head a span:first-child:not(:only-child)").evaluate_all(
                "nodes => nodes.length === 3 && nodes.every(n => n.offsetHeight < 30)"
            ), "章节编号不应折行"
            bottom = page.locator(".metric-table").evaluate("t => t.getBoundingClientRect().bottom")
            page.screenshot(path=folder / "report.png", animations="disabled",
                            clip={"x": 0, "y": 0, "width": 1180, "height": bottom + 22})
            ref = page.locator(".metric-table .cite a").last
            ref.click()
            expect(page.locator("#viewer")).to_be_visible()
            expect(page.locator("#content")).to_contain_text("人工工时对照表")
            expect(page.locator("#content a").first).to_have_attribute(
                "href", "https://github.com/brightbear2026/research-agent/blob/44b0cbd8f1a82a704bc5f8efafff766761be2128/examples/helpdesk/data/hours.csv")
            expect(page.locator("#content a").first).to_have_text("查看原文 · github.com")
            box = page.locator("#viewer").bounding_box()
            page.screenshot(path=folder / "citation.png", animations="disabled",
                            clip={"x": box["x"] - 40, "y": box["y"] - 36,
                                  "width": box["width"] + 80, "height": box["height"] + 72})
            page.keyboard.press("Escape")
            expect(page.locator("#viewer")).not_to_be_visible()
            expect(ref).to_be_focused()
            page.locator("#theme").click()
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")
            page.locator("#outline .group-head a").filter(has_text="节省的时间").click()
            expect(page.locator("#outline a[aria-current]")).to_contain_text("节省的时间去了哪里")
            page.locator("h2", has_text="按同一口径计算人工投入").evaluate(
                "t => t.scrollIntoView({block:'start'})")
            bottom = page.locator('[data-visual="waterfall"]').evaluate("t => t.getBoundingClientRect().bottom")
            assert 0 < bottom <= 860, "深色模式截图未完整包含瀑布图"
            page.screenshot(path=folder / "chapter.png", animations="disabled",
                            clip={"x": 0, "y": 0, "width": 1180, "height": bottom + 10})
            page.locator("#theme").click()
            page.locator("#filter").fill("人工投入")
            page.locator("#outline .sub a:visible").filter(has_text="按同一口径计算人工投入").click()
            expect(page.locator("h2", has_text="按同一口径计算人工投入")).to_be_in_viewport()
            page.locator('article > .table-wrap:has-text("两种流程的差额") + button.expand').click()
            expect(page.locator("#content table")).to_be_visible()
            page.locator("#close").click()
            page.locator("#filter").fill("")
            expect(page.locator(".visual-index a")).to_have_count(3)
            page.locator(".visual-index summary").click()
            page.locator(".visual-index a").first.click()
            flow = page.locator('[data-visual="flow"]')
            expect(flow).to_be_in_viewport()
            for kind in ("flow", "waterfall", "decision"):
                figure = page.locator(f'[data-visual="{kind}"]')
                figure.evaluate("el => el.scrollIntoView({block:'center'})")
                figure.screenshot(path=folder / (kind + ".png"), animations="disabled")
                trigger = figure.locator(".viz-label button")
                trigger.click()
                expect(page.locator("#content .viz-plot")).to_be_visible()
                assert page.evaluate("new Set([...document.querySelectorAll('[id]')].map(x=>x.id)).size"
                                     "=== document.querySelectorAll('[id]').length")
                page.keyboard.press("Escape")
                expect(trigger).to_be_focused()
                figure.locator("summary").click()
                expect(figure.locator("table")).to_be_visible()
                figure.locator("summary").click()
            def check_plots(mode):
                expect(page.locator(f"article .viz-plot svg.{mode}:visible")).to_have_count(2)
                assert page.locator(".viz-plot svg:visible").evaluate_all("""plots => plots.every(svg => {
                    const box = svg.viewBox.baseVal;
                    return [...svg.querySelectorAll('text')].every(t => {
                        const b = t.getBBox();
                        return b.x >= -1 && b.y >= -1 && b.x+b.width <= box.width+1 && b.y+b.height <= box.height+1;
                    });
                })"""), "图中有文字未能完整显示"
            check_plots("wide")
            page.locator(".visual-index summary").click()
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("#outline")).to_be_hidden()
            page.locator("#menu").click()
            expect(page.locator("#outline")).to_be_visible()
            page.locator(".visual-index summary").click()
            page.locator(".visual-index a").last.click()
            expect(page.locator("#outline")).to_be_hidden()
            expect(page.locator(".decision-path")).to_be_in_viewport()
            check_plots("compact")
            assert page.locator(".gate span").evaluate_all(
                "nodes => nodes.length === 3 && nodes.every(n => n.offsetHeight < 30)"
            ), "决策步骤编号不应折行"
            page.locator(".decision-path").screenshot(path=folder / "mobile.png")
            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "窄屏正文超出视口"
            # A second page avoids carrying the first report's scripts or navigation state across.
            mobile = browser.new_page(viewport={"width": 390, "height": 844}, offline=True)
            mobile.on("pageerror", lambda err: errors.append(str(err)))
            mobile.set_content(EXPLANATION.with_suffix(".html").read_text(encoding="utf-8"))
            mobile.wait_for_selector("body.ready")
            mobile.evaluate("document.fonts.ready")
            expect(mobile.locator(".line.limit").first).to_contain_text("尚未定论")
            expect(mobile.locator(".trace-path .line")).to_have_count(4)
            expect(mobile.locator(".test-path p")).to_have_count(3)
            expect(mobile.locator(".line.test")).to_contain_text("按半小时")
            assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth"), "排班示例超出视口"
            for n, name in enumerate(("工单流转记录", "人工工时对照表"), 1):
                mobile.locator(f'.cite a[href="#ref-{n}"]').first.click()
                expect(mobile.locator("#viewer")).to_be_visible()
                expect(mobile.locator("#content a").first).to_have_text(name)
                mobile.locator("#close").click()
            mobile.set_viewport_size({"width": 1180, "height": 870})
            for selector, name in ((".trace-path", "trace"), (".test-path", "verification")):
                section = mobile.locator(selector)
                section.evaluate("el => el.scrollIntoView({block:'center'})")
                section.screenshot(path=folder / (name + ".png"), animations="disabled")
            from tests.test_relationship_visuals import check_reader
            check_reader(browser, folder)
            from tests.test_source_comparison import check_threshold
            check_threshold(browser, folder)
            service = DEMO.parent / "field-service/report/research_report.html"
            mobile.set_content(service.read_text(encoding="utf-8"))
            mobile.wait_for_selector("body.ready")
            mobile.evaluate("document.fonts.ready")
            chart = mobile.locator('figure[data-visual="bars"]')
            expect(chart).to_have_count(1)
            expect(mobile.locator(".line.analysis")).to_contain_text("还差 3 人")
            expect(mobile.locator(".line.test")).to_contain_text("返工时间")
            chart.evaluate("el => el.scrollIntoView({block:'center'})")
            mobile.screenshot(path=folder / "field-service.png", animations="disabled")
            mobile.set_viewport_size({"width": 390, "height": 844})
            assert mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")
            expect(mobile.locator(".line.action").last).to_contain_text("取消借调")
            assert not errors, errors
        finally:
            browser.close()


class PublicDemoTests(unittest.TestCase):
    def test_markdown_matches_distributable_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / "demo.html"
            render(MD, html, DEMO, TEMPLATE_DIR / "report.html.j2")
            self.assertEqual(html.read_bytes(), MD.with_suffix(".html").read_bytes(),
                             "Regenerate examples/helpdesk/report/research_report.html")
        self.assertFalse(html_errors(MD, DEMO))

    def test_explanation_uses_the_recorded_data_and_stays_unresolved(self):
        demo = json.loads((DEMO / "explanation.json").read_text(encoding="utf-8"))
        with (DEMO / "data/citations.csv").open(encoding="utf-8") as stream:
            entries = analysis_review.evaluate(demo["analysis_plan"], demo["analysis_review"],
                                               demo["chapters"], list(csv.DictReader(stream)))
        entry = entries["D1"]
        self.assertIsNone(entry["preferred"])
        body = EXPLANATION.read_text(encoding="utf-8")
        self.assertFalse(analysis_review.verify_visible(entries, body))
        for fact in entry["facts"]:
            source = DEMO / "data" / Path(fact["url"]).name
            self.assertIn(fact["excerpt"], source.read_text(encoding="utf-8"))
            self.assertIn(fact["url"], body)
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / "explanation.html"
            render(EXPLANATION, html, DEMO, TEMPLATE_DIR / "report.html.j2")
            self.assertEqual(html.read_bytes(), EXPLANATION.with_suffix(".html").read_bytes())
        self.assertFalse(html_errors(EXPLANATION, DEMO))

    def test_published_metrics_are_reproducible(self):
        with (DEMO / "data/queue.csv").open(encoding="utf-8") as f:
            row = next(csv.DictReader(f))
            total, closed, human, reopened, remaining = map(int, list(row.values())[1:])
        with (DEMO / "data/hours.csv").open(encoding="utf-8") as f:
            before, after = [list(map(int, row[2:])) for row in list(csv.reader(f))[1:]]
        for hours in (before, after):
            self.assertEqual(sum(hours[:-1]), hours[-1])
        self.assertEqual(total, closed + human)
        self.assertEqual(remaining, closed - reopened)
        text = MD.read_text(encoding="utf-8")
        for label, value in (("自动关闭 | 未重开", remaining), ("自动关闭 | 进入人工队列", reopened),
                             ("首次转人工 | 进入人工队列", human), ("全人工", before[-1] // 60),
                             ("首次节省", (after[0] - before[0]) // 60), ("重开处理", f"+{after[1]//60}"),
                             ("抽检", f"+{after[2]//60}"), ("AI 辅助", after[-1] // 60)):
            self.assertIn(f"| {label} | {value} |", text)
        for value in (closed / total, reopened / closed, (before[-1] - after[-1]) / before[-1]):
            self.assertIn(f"| {value*100:g}% |", text)

    @requires_chromium
    def test_desktop_citation_outline_table_and_mobile(self):
        with tempfile.TemporaryDirectory() as tmp:
            capture_demo(Path(tmp))
            for img in ("report.png", "citation.png", "chapter.png"):
                self.assertGreater((Path(tmp) / img).stat().st_size, 10000)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Reproduce public README screenshots")
    parser.add_argument("--out", type=Path, required=True)
    capture_demo(parser.parse_args().out)
