from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

from tools import check_env, diagram_assets, read_source, screenshot


class SourceReadTest(unittest.TestCase):
    def test_html_drop_noncontent_keep_context_and_locator(self):
        html = """<head><title>skip</title></head><nav>skip</nav><style>skip</style>
<main>
<p>token <b>exchange</b> &amp; identity</p><p hidden>skip</p>
<table><tr><th>厂商</th><th>年份</th></tr><tr><td>甲</td><td>2026</td></tr></table>
</main><script>skip</script><footer>skip</footer>"""
        result = read_source.read(html.encode(), "html")
        self.assertNotIn("skip", str(result))
        self.assertEqual(result["excerpts"][0]["location"], "HTML L3")
        self.assertEqual(result["excerpts"][0]["text"], "token exchange & identity")
        self.assertIn("2026", result["excerpts"][1]["text"])
        result = read_source.read(html.encode(), "html", "2026")
        self.assertIn("厂商", result["excerpts"][0]["text"])
        self.assertNotIn("exchange", str(result))

    def test_short_dynamic_shell_does_not_claim_no_evidence(self):
        for html in ("<script src='app.js'></script>", "<p>Loading</p><script>load()</script>"):
            self.assertEqual(read_source.read(html.encode(), "html", "missing")["status"], "check_render")
        self.assertEqual(read_source.read(b"ordinary", "txt", "abc")["status"], "no_match")

    def test_hit_near_end_and_budget(self):
        body = ("前文"*300 + "The Token" + "尾"*400 + "\nTOKEN").encode()
        result = read_source.read(body, "md", "TOKEN", 112)
        self.assertEqual(result["matched_blocks"], 2)
        self.assertEqual(result["returned_chars"], 112)
        self.assertIn("Token", result["excerpts"][0]["text"])
        self.assertTrue(result["excerpts"][0]["partial"])
        self.assertTrue(result["truncated"])

    def test_pdf_page_number_and_scanned_page(self):
        with pymupdf.open() as doc:
            doc.new_page()
            self.assertEqual(read_source.read(doc.tobytes(), "pdf")["status"], "check_scan")
            doc.new_page().insert_text((40, 55), "Verified sample")
            result = read_source.read(doc.tobytes(), "pdf", "verified")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["excerpts"][0]["location"], "PDF p.2")

    def test_limits_and_unsupported_formats(self):
        for args in [(b"text", "other"), (b"text", "md", "x", 0), (b"bad pdf", "pdf")]:
            with self.assertRaises(ValueError):
                read_source.read(*args)
        with patch.object(read_source, "LIMIT", 3), self.assertRaises(ValueError):
            read_source.read(b"long", "md")

    def test_cli_preserves_the_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "demo.txt"
            file.write_bytes(b"context\nactual text\n")
            out = StringIO()
            with patch("sys.argv", ["read_source", str(file), "--query", "actual"]), redirect_stdout(out):
                read_source.main()
            self.assertEqual(json.loads(out.getvalue())["excerpts"][0]["location"], "L2")
            self.assertEqual(file.read_bytes(), b"context\nactual text\n")


class LazyBrowserTest(unittest.TestCase):
    def test_offline_runs_smoke_without_browser_checks(self):
        with patch.object(check_env, "check_environment", return_value=[]) as environment, \
             patch.object(check_env, "smoke_check", return_value=[]) as smoke, \
             patch("sys.argv", ["check_env", "--offline"]):
            self.assertEqual(check_env.main(), 0)
            environment.assert_called_once_with(skip_browser=True)
            smoke.assert_called_once_with(browser=False)

    def test_cache_avoids_browser_and_tracks_both_files_and_scale(self):
        with tempfile.TemporaryDirectory() as tmp:
            demo = Path(__file__).resolve().parents[1] / "examples/diagram-design"
            root = Path(tmp) / "demo"
            shutil.copytree(demo, root)
            manifest = root / "data/diagram_manifest.csv"
            figures = root / "data/figures.csv"
            cache = root / "data/.diagram-render-cache.json"
            cache.unlink(missing_ok=True)
            source = root / "diagrams/FIG-101.html"
            output = root / "images/FIG-101.png"
            args = (manifest, figures, root)
            def render(page, src, dst):
                dst.write_bytes(b"fresh")
            with patch("playwright.sync_api.sync_playwright") as driver, \
                 patch.object(diagram_assets, "launch_chromium") as launch, \
                 patch.object(diagram_assets, "_render", side_effect=render) as render_mock:
                self.assertEqual(diagram_assets.run(*args), 0)
                self.assertEqual(diagram_assets.run(*args), 0)
                self.assertEqual(driver.call_count, 1)
                self.assertEqual(launch.call_count, 1)
                output.write_bytes(b"broken")
                self.assertEqual(diagram_assets.run(*args), 0)
                source.write_text(source.read_text(encoding="utf-8")+"\n", encoding="utf-8")
                self.assertEqual(diagram_assets.run(*args), 0)
                self.assertEqual(diagram_assets.run(*args, scale=3), 0)
                self.assertEqual(diagram_assets.run(*args, scale=3, force=True), 0)
                self.assertEqual(render_mock.call_count, 5)
                render_mock.side_effect = ValueError("fault")
                self.assertEqual(diagram_assets.run(*args, force=True), 1)
                self.assertEqual(output.read_bytes(), b"fresh")
                source.write_text("<script>unsafe()</script>", encoding="utf-8")
                self.assertEqual(diagram_assets.run(*args), 1)
                self.assertEqual(driver.call_count, 6)

    def test_blocked_browser_allows_pdf_and_records_web_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, figures = root/"manifest.csv", root/"figures.csv"
            manifest.write_text(
                "fig_id,url,capture,selector\n"
                "FIG-001,https://example.org/index,viewport,\n"
                "FIG-002,https://example.org/file.PDF?version=2,,4\n"
                "FIG-003,https://example.org/other,viewport,\n", encoding="utf-8")
            def render(url, path, selector, deadline):
                path.write_bytes(b"page 4")
                return True, ""
            with patch.object(screenshot, "_browser_page", side_effect=RuntimeError("denied")) as browser, \
                 patch.object(screenshot, "capture_pdf", side_effect=render) as pdf:
                self.assertEqual(screenshot.run(manifest, figures, root, False), 1)
                browser.assert_called_once()
                pdf.assert_called_once()
            rows = screenshot.load_existing(figures)
            self.assertEqual(rows["FIG-002"]["page_or_location"], "PDF p.4")
            self.assertEqual(rows["FIG-002"]["status"], "已截图")
            self.assertEqual(rows["FIG-001"]["failure_category"], "浏览器启动")
            self.assertEqual(rows["FIG-003"]["status"], "失败(占位)")

    def test_previous_screenshot_never_relabelled_on_refresh_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest, figures = root/"manifest.csv", root/"figures.csv"
            manifest.write_text("fig_id,url,capture,selector\nFIG-001,https://example.org/v1.pdf,pdf,2\n",
                                encoding="utf-8")
            def render(url, path, selector, deadline):
                path.write_bytes(b"original" if selector == "2" else b"incomplete")
                return selector == "2", "interrupted"
            with patch.object(screenshot, "capture_pdf", side_effect=render) as pdf:
                self.assertEqual(screenshot.run(manifest, figures, root, False), 0)
                self.assertEqual(screenshot.run(manifest, figures, root, False), 0)
                self.assertEqual(pdf.call_count, 1)
                image = root / "images/FIG-001.png"
                image.unlink()
                self.assertEqual(screenshot.run(manifest, figures, root, False), 0)
                self.assertEqual(pdf.call_count, 2)
                manifest.write_text("fig_id,url,capture,selector\nFIG-001,https://example.org/v2.pdf,pdf,3\n",
                                    encoding="utf-8")
                self.assertEqual(screenshot.run(manifest, figures, root, False), 1)
            row = screenshot.load_existing(figures)["FIG-001"]
            self.assertIn("失败", row["status"])
            self.assertEqual(row["url"], "https://example.org/v1.pdf")
            self.assertEqual(row["page_or_location"], "PDF p.2")
            self.assertEqual(image.read_bytes(), b"original")
