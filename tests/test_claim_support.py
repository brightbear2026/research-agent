"""Regression tests for the new review and the pre-3.7 archive path."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

from tests.test_analysis_review import plan, result
from tests.test_research_quality import recorded_chapter
from tools import analysis_review, independent_review as review
from tools.claim_support import quantities
from tools.render_html import render_inline_tags


class ClaimSupportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / review.FILE
        self.brief = {"analysis_plan": plan(), "review_policy": "standard", "evidence_policy": "per_claim"}
        self.chapters = [recorded_chapter(), recorded_chapter()]
        self.chapters[1]["chapter_id"] = "ch02"
        self.chapters[0]["research_questions"][0].update(priority="P0", answer="规模为 10 亿元")
        self.rows = result()
        first, last = self.rows["D1"]["observations"]
        first.update(kind="reported", finding="该公司称年费降低 18.4%，人时减少 3.1%。仅限试点。")
        last.update(kind="fact")
        pins = self.chapters[0]["data_points"][0]["provenance"]
        pins.append(dict(pins[0], locator="附表二", excerpt="试点年费降低 18.4%。"))
        pins.append(dict(pins[0], locator="附表三", excerpt="试点人时减少 3.1 percent。"))
        for rel in review.INPUTS:
            dest = self.root / rel
            dest.parent.mkdir(exist_ok=True)
            dest.write_text("{}", encoding="utf-8")
        (self.root / "data/citations.csv").write_text(
            "id,tier,url\n11,A,https://one.example/a\n22,B,https://two.example/b\n")
        self.save()

    def save(self):
        for path, data in [("sources/delivery_brief.json", self.brief),
                           ("data/chapter_meta.json", self.chapters),
                           ("data/analysis_review.json", self.rows)]:
            (self.root / path).write_text(json.dumps(data))

    def filled(self):
        form = review.prepare(self.root)
        form.update(mode="self", author="甲", reviewer="甲")
        form["items"]["ch01/Q1"].update(source_index=0, basis="original", reason="见附表",
            verdict="supported", alternative="可能包含税费", change_if="修订统计范围")
        for key, row in form.get("support", {}).items():
            for check, unit in zip(row["checks"], row["context"]["units"], strict=True):
                check.update(source_index=(unit.get("matches") or [0])[0], basis="original",
                             reason="检查原表范围", scope="试点期同一组合同",
                             verdict="attributed" if key == "D1/1" else "supported")
        return form

    def evaluate(self, form):
        self.file.write_text(json.dumps(form))
        return review.evaluate(self.root, self.brief, {}, "标准")

    def test_units_currency_sign_thousands_and_dates(self):
        def value(text):
            (item,) = quantities(text)
            return item[1]
        for a, b in [("17 亿美元", "$1.7 billion"), ("１，２００", "1200"),
                     ("2026年4月3日", "2026 年 04 月 03 日"), ("2026-04-03", "2026年4月3日"), ("18.4％", "18.40 percent")]:
            self.assertEqual(value(a), value(b))
        self.assertFalse(list(quantities("F1")))
        for other in ["118.4%", "18.4", "18.4 个百分点", "-18.4%", "18.41%"]:
            self.assertNotEqual(value("18.4%"), value(other))
        self.assertNotEqual(value("17 亿元"), value("17 亿美元"))

    def test_calculation_must_reproduce_the_result_from_the_chosen_passage(self):
        self.chapters[0]["research_questions"][0]["answer"] = "总工时减少 10%"
        self.chapters[0]["data_points"][0]["provenance"][0]["excerpt"] = "总工时从 100 人时降至 90 人时。"
        self.save()
        form = self.filled()
        self.assertTrue(self.evaluate(form)["follow_up"])
        check = form["support"]["ch01/Q1"]["checks"][0]
        check["calculation"] = {"base": "100 人时", "value": "90 人时", "operation": "decrease"}
        self.assertFalse(self.evaluate(form)["errors"])
        for key, bad in [("value", "89 人时"), ("base", "0"), ("operation", "increase"),
                         ("value", "90 分钟"), ("operation", "arbitrary code")]:
            mutated = dict(check["calculation"])
            check["calculation"][key] = bad
            self.assertTrue(self.evaluate(form)["errors"])
            check["calculation"] = mutated
        check["source_index"] = 2
        self.assertTrue(self.evaluate(form)["errors"])

    def test_exact_binding_per_figure_and_nonnumeric_clause(self):
        form = self.filled()
        row = form["support"]["D1/1"]
        self.assertEqual([u.get("matches") for u in row["context"]["units"]], [[1], [2], None])
        self.assertFalse(self.evaluate(form)["errors"])
        for field, bad in [("source_index", 1), ("source_index", True), ("scope", ""),
                           ("basis", "excerpt"), ("verdict", "supported")]:
            with self.subTest(field=field):
                check = row["checks"][1]
                old, check[field] = check[field], bad
                self.assertTrue(self.evaluate(form)["errors"])
                check[field] = old
        row["checks"][-1].update(verdict="needs_research", reason="未给出样本范围")
        self.assertEqual(self.evaluate(form)["follow_up"][0]["reason"], "未给出样本范围")
        row["checks"].pop()
        self.assertTrue(self.evaluate(form)["errors"])

    def test_missing_value_never_borrows_another_chapter_or_source(self):
        first = self.chapters[0]["data_points"][0]
        loc = first["provenance"].pop()
        self.chapters[1]["data_points"][0]["provenance"].append(loc)
        first["provenance"].append(dict(loc, source_id="S2"))
        first["provenance"].append(dict(loc, access_date=""))
        self.save()
        form = self.filled()
        card = self.evaluate(form)
        self.assertTrue(card["errors"])
        self.assertEqual(card["follow_up"][0]["question"], "D1/1#2")
        self.assertIn("3.1%", card["follow_up"][0]["search_for"])
        form["support"]["D1/1"]["context"]["units"][1]["matches"] = [0]
        self.assertTrue(self.evaluate(form)["errors"])
        del form["support"]
        self.assertTrue(self.evaluate(form)["errors"])

    def test_read_only_scan_separates_dates_and_does_not_issue_verdict(self):
        self.rows["D1"]["observations"][0]["finding"] = "在 2024 年 5 月 20 日，1,200 个样本中有 18.4% 通过。"
        self.save()
        out = io.StringIO()
        with redirect_stdout(out), patch("sys.argv", ["scan", "--root", str(self.root), "--scan", "--decision", "D1"]):
            self.assertEqual(review.main(), 0)
        data = json.loads(out.getvalue())
        self.assertEqual([item["figure"] for item in data["missing_dates"]], ["2024 年 5 月 20 日"])
        self.assertEqual([item["figure"] for item in data["missing_numbers"]], ["1,200"])
        self.assertEqual(set(data["records"]), {"D1/1", "D1/2"})
        self.assertNotIn("verdict", out.getvalue())
        self.assertFalse(self.file.exists())
        with self.assertRaises(ValueError):
            review.scan(self.root, self.brief, decision="D9")

    def test_legacy_review_and_locked_policy(self):
        self.assertTrue(review.evaluate(self.root, self.brief, {}, "快速")["errors"])
        self.brief.pop("evidence_policy")
        for obs in self.rows["D1"]["observations"]:
            del obs["kind"]
        self.save()
        form = self.filled()
        self.assertNotIn("support", form)
        self.assertFalse(self.evaluate(form)["errors"])
        state = {"outline_evidence_policy": "per_claim"}
        self.assertTrue(review.evaluate(self.root, self.brief, state, "标准")["errors"])
        with self.assertRaises(ValueError):
            review.evidence_policy({"review_policy": "standard", "evidence_policy": False})

    def test_kind_required_and_not_overridable_in_prose(self):
        obs = self.rows["D1"]["observations"][0]
        for value in ["", "claim", None]:
            obs["kind"] = value
            self.save()
            with self.assertRaises(ValueError):
                review.prepare(self.root)
        obs.update(kind="reported", finding="【事实】试点降价。")
        self.save()
        with self.assertRaises(ValueError):
            review.prepare(self.root)

    def test_hypothesis_and_inference_do_not_establish_an_independent_source(self):
        row = self.rows["D1"]
        first, last = row["observations"]
        first["kind"], last["kind"] = "inference", "hypothesis"
        self.save()
        with self.assertRaisesRegex(ValueError, "假设不能"):
            review.prepare(self.root)
        for obs in row["observations"]:
            obs["effects"] = {"H1": "?", "H2": "?"}
        self.save()
        with self.assertRaises(ValueError):
            review.prepare(self.root)
        row.update(preferred=None, gap="没有续约记录")
        self.save()
        entries = analysis_review.load(self.root, self.brief, self.chapters, [
            {"url": "https://one.example/a", "id": 11}, {"url": "https://two.example/b", "id": 22}])
        self.assertEqual(entries["D1"]["independent_groups"], 0)
        text = analysis_review.render(entries["D1"])
        self.assertFalse(analysis_review.verify_visible(entries, text))
        self.assertTrue(analysis_review.verify_visible(entries, text.replace("【待验证】", "【事实】")))
        html = render_inline_tags(text)
        self.assertIn("tag-guess", html)
        self.assertIn("tag-judge", html)
        self.assertIn("tag-org", render_inline_tags("【来源自述】"))
