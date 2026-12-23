"""Check the public walkthrough against the same reader users open after cloning."""
from __future__ import annotations

import csv
from pathlib import Path
import tempfile
import unittest

from tests import requires_chromium
from tools.delivery import html_errors
from tools.render_html import TEMPLATE_DIR, render

DEMO = Path(__file__).resolve().parents[1] / "examples/helpdesk"
MD = DEMO / "report/research_report.md"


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
            bottom = page.locator(".expand").last.evaluate("t => t.getBoundingClientRect().bottom")
            page.screenshot(path=folder / "chapter.png", animations="disabled",
                            clip={"x": 0, "y": 0, "width": 1180, "height": bottom + 10})
            page.locator("#theme").click()
            page.locator("#filter").fill("人工投入")
            page.locator("#outline .sub a:visible").filter(has_text="按同一口径计算人工投入").click()
            expect(page.locator("h2", has_text="按同一口径计算人工投入")).to_be_in_viewport()
            page.locator(".expand").last.click()
            expect(page.locator("#content table")).to_be_visible()
            page.locator("#close").click()
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("#outline")).to_be_hidden()
            page.locator("#menu").click()
            expect(page.locator("#outline")).to_be_visible()
            page.locator("#menu").click()
            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "窄屏正文超出视口"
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
