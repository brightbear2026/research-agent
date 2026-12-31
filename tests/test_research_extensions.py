"""Regression cases for optional local tools and comparison arithmetic."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import pymupdf

from tools import claim_ledger as ledger, delivery, paper_enrich, qc, rate_checks, read_source
from tools import skill_support as skills, terminology


class SourceAndClaimTests(unittest.TestCase):
    def test_dates_keep_whole_month_and_day(self):
        source = "截至2026年12月31日，指标为12%。"
        spaced = "截至2026 年 12 月 31 日，指标为12%。"
        frozen = ledger.build_ledger(source, [])
        self.assertEqual(frozen["baseline_anchors"]["dates"], ["2026年12月31日"])
        self.assertEqual(ledger.audit_text(spaced, frozen), {"errors": [], "warnings": []})
        self.assertTrue(ledger.audit_text(spaced.replace("31", "30"), frozen)["errors"])
        self.assertEqual(ledger.extract_anchors("2026-12-31")["dates"], ["2026-12-31"])
        self.assertNotEqual(ledger.extract_anchors("12 34"), ledger.extract_anchors("1234"))

    def test_legacy_v2_date_checks_do_not_accept_altered_baseline(self):
        source = "金额截至2026 年 6 月 30 日为300元[1]。"
        old = ledger.build_ledger(source, [])
        old.update(bindings=ledger._bindings(source, legacy=True),
                   baseline_anchors=ledger.extract_anchors(source, legacy=True))
        checked = ledger.audit_baseline(old, source)
        self.assertFalse(ledger.audit_text(source.replace(" ", ""), checked)["errors"])
        with self.assertRaises(ValueError):
            ledger.audit_baseline(old, source.replace("300", "100"))
        with self.assertRaises(ValueError):
            ledger.audit_baseline({**old, "bindings": {}}, source)

    def test_doi_boundaries_preserve_legal_parentheses(self):
        target = "10.1038/nature14539"
        for item in (target, f"DOI:{target.upper()}.", f"[{target}](https://doi.org/{target})",
                     f"据论文（{target}）。", f"{target}，详细结果见附录。", f"来源 {target}。",
                     f"https://doi.org/{target} [2]", f"1. {target};", f"https://doi.org/{target}?utm=a"):
            self.assertEqual(paper_enrich.extract_identifiers({"url": item})[0].lower(), target)
        for doi in ("10.1016/S123(45)", "10.1000/abc(x)y", "10.1000/a;b"):
            self.assertEqual(paper_enrich.extract_identifiers({"url": f"[源](https://doi.org/{doi})"})[0], doi)
        self.assertEqual(paper_enrich.extract_identifiers({"url": "[a](https://doi.org/10.48550/arXiv.2403.02691)"}),
                         ("", "2403.02691"))

    def test_pdf_scan_with_header_and_search_miss(self):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 50), "Delivered: 15")
            pix = doc[0].get_pixmap()
            for caption in ("", "Page 3"):
                page = doc.new_page()
                page.insert_image(page.rect, pixmap=pix)
                if caption:
                    page.insert_text((40, 50), caption)
                    page.set_rotation(90)
            doc.new_page()
            raw = doc.tobytes()
        for query in ("Delivered", "absent"):
            out = read_source.read(raw, "pdf", query)
            self.assertEqual(out["pdf_coverage"], {"page_count": 4, "no_text_pages": [2, 4],
                                                   "scan_candidates": [2, 3]})
            self.assertEqual(out["status"], "check_scan")
            self.assertEqual(out["matched_blocks"], int(query == "Delivered"))


class RateChecks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "data").mkdir()
        self.path = self.root / "data/rate_checks.json"
        self.rows = json.loads((Path(__file__).resolve().parents[1] / "examples/rate-review/data/rate_checks.json").read_text())

    def test_mix_bounds_and_optional_fingerprint(self):
        old = delivery.fingerprint(self.root)
        self.assertEqual(rate_checks.review(self.root, set()), [])
        self.path.write_text(json.dumps(self.rows))
        self.assertNotEqual(delivery.fingerprint(self.root), old)
        mix, bounds = rate_checks.review(self.root, {"1", "2"})
        self.assertEqual(mix["rates"], {"before": "70%", "after": "80%", "adjusted": "67.5%"})
        self.assertTrue(mix["notes"])
        self.assertEqual(bounds["rates"], {"known": "25%", "low": "20%", "high": "40%"})
        with self.assertRaisesRegex(ValueError, "未登记"):
            rate_checks.review(self.root, {"1"})

    def test_qc_rechecks_the_registered_rate(self):
        (self.root / "data/citations.csv").write_text("id,title\n1,台账\n2,退款单\n")
        md = self.root / "study.md"
        md.write_text("## 试点\n工单解决率为80%。[1]\n")
        self.rows[0]["expected"]["adjusted"] = "80%"
        self.path.write_text(json.dumps(self.rows))
        with redirect_stdout(io.StringIO()) as output:
            code = qc.run(self.root, md, skip_links=True, skip_readability=True)
        self.assertEqual(code, 1)
        self.assertIn("按计数复算为 67.5%", output.getvalue())

    def test_no_unverified_claims_for_unregistered_rates(self):
        for row in self.rows:
            del row["expected"]
            r = rate_checks.compute(row, {"1","2"})
            self.assertEqual(r["checked"], [])
            self.assertIn("仅完成试算", str(r["notes"]))

    def test_invalid_data_and_duplicate_group_do_not_pass(self):
        self.path.write_text('[{"metric":"a","metric":"a"}]')
        with self.assertRaisesRegex(ValueError, "重复"):
            rate_checks.review(self.root, {"1"})
        row = self.rows[0]
        with self.assertRaisesRegex(ValueError, "复算为"):
            rate_checks.compute(dict(row, expected={"adjusted": "80%"}), {"1"})
        for value in (True, -1, 2.5, 0, 10):
            row["before"]["简单"]["total"] = value
            with self.assertRaises(ValueError):
                rate_checks.compute(row, {"1"})
        del row["before"]["简单"]
        with self.assertRaises(ValueError):
            rate_checks.compute(row, {"1"})

    def test_unknown_outcomes_and_half_up(self):
        row = self.rows[1]
        row.update(counts={"yes": 0, "no": 0, "unknown": 2}, expected={"low": "0%", "high": "100%"})
        self.assertNotIn("known", rate_checks.compute(row, {"2"})["rates"])
        row.update(counts={"yes": 1, "no": 7, "unknown": 0}, expected={"known": "13%"})
        rate_checks.compute(row, {"2"})


class SkillSupport(unittest.TestCase):
    def test_no_implicit_loading_and_missing_skill_falls_back(self):
        with TemporaryDirectory() as tmp, patch.object(skills, "subprocess") as sp:
            docs = [("draft.md", "建议暂缓扩围。")]
            base = terminology.check(Path(tmp), docs)
            missing = terminology.check(Path(tmp), docs, writing_skill=Path(tmp))
            sp.run.assert_not_called()
            self.assertTrue(base.style)
            self.assertEqual(missing.style, base.style)
            self.assertIn("已保留内置检查", str(missing.warnings))

    def test_writing_protects_quotes_links_and_approved_terms(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "SKILL.md").touch()
            (root / "scripts").mkdir()
            (root / "scripts/lint_redlines.py").write_text(
                'def scan(lines, *args):\n'
                '    return [("hard", "02", "样例", i, word, "") for i,s in enumerate(lines,1) '
                'for word in ("赋能","×","—",";") if word in s]\n')
            lines = [(str(n), line) for n, line, _ in terminology._sections(
                '产品“赋能”。[原文](https://example.org/a;b)\n\n'
                '赋能系统 1920×1080 2021—2025年\n\n> 赋能\n\n赋能用户')]
            notes = skills.writing_notes(root, lines, {"赋能系统"})
            self.assertEqual(len(notes), 1)
            self.assertTrue(notes[0].startswith("7 "))
            with patch("sys.argv", ["skill_support.py", "--writing-skill", str(root)]), redirect_stdout(io.StringIO()):
                self.assertEqual(skills.main(), 0)

    def test_outside_anchor_only_in_root_coordinates(self):
        root = ET.fromstring('<svg viewBox="0 0 400 200"><text x="470" y="40">出界</text>'
                             '<g transform="translate(-200 0)"><text x="470" y="40">局部</text></g></svg>')
        self.assertEqual(len(skills._canvas_notes(root)), 1)

    def test_reject_invalid_or_remote_output(self):
        for tag in ('<script/>', '<image href="file:/tmp/item"/>', '<use href="https://example.org"/>',
                    '<path fill="url(https://example.org/a)"/>', '<g onclick="anything"/>'):
            with self.assertRaises(ValueError):
                skills._parse_svg(f'<svg xmlns="http://www.w3.org/2000/svg">{tag}</svg>')

    def test_non_overwrite_and_text_drop(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.html"
            dst = src.with_suffix(".svg")
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 80" role="img" aria-labelledby="t d">'
                   '<title id="t">演示</title><desc id="d">说明</desc><text x="230" y="40">示例</text></svg>')
            src.write_text(svg)
            def run(_, name, *args):
                if name == "verify_geometry.py":
                    return "Summary: 1 file(s) checked, 0 finding(s)."
                Path(args[1]).write_text(svg)
            with patch.object(skills, "_run", run):
                self.assertEqual(len(skills.export_svg(Path(tmp), src, dst)), 1)
                with self.assertRaises(FileExistsError):
                    skills.export_svg(Path(tmp), src, dst)
                dst.unlink()
                src.write_text(svg.replace("</svg>", "<text>缺失</text></svg>"))
                with self.assertRaisesRegex(ValueError, "文字元素"):
                    skills.export_svg(Path(tmp), src, dst)
                self.assertFalse(dst.exists())
