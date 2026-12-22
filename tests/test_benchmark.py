"""Private, paired research evaluation using synthetic strict receipts."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from tests.test_analysis_review import plan, result
from tests.test_research_quality import recorded_chapter
from tools import analysis_review, benchmark
from tools.delivery import fingerprint
from tools.workflow_policy import load_config


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def usage():
    return {p: {k: {"tokens": 1000, "tool_calls": 5, "new_evidence": 2}
                for k in ("initial", "followup")} for p in load_config()["phases"]}


def report(root, *, question=None, cutoff="2026-10-01", budget=None, counters=None):
    for name in ("data", "sources", "report"):
        (root / name).mkdir(parents=True, exist_ok=True)
    chapters = [recorded_chapter(), recorded_chapter()]
    chapters[1]["chapter_id"] = "ch02"
    questions = plan()
    if question:
        questions["D1"]["question"] = question
    refs = [{"id": "1", "tier": "A", "url": "https://one.example/a"},
            {"id": "2", "tier": "B", "url": "https://two.example/b"}]
    review = analysis_review.evaluate(questions, result(), chapters, refs)
    write(root / "sources/delivery_brief.json", {"analysis_plan": questions, "benchmark_budget": budget})
    write(root / "data/analysis_review.json", result())
    write(root / "data/chapter_meta.json", chapters)
    write(root / "data/claim_ledger.json", {"analysis_digest": analysis_review.digest(review)})
    (root / "data/citations.csv").write_text("id,tier,url\n1,A,https://one.example/a\n2,B,https://two.example/b\n")
    (root / "report/research_report.md").write_text(
        f"---\ntitle: 合同试点\ndata_cutoff_date: {cutoff}\n---\n" + analysis_review.render(review["D1"]))
    write(root / "data/time_breakdown.json", {"usage": counters})
    write(root / "data/qc_debt.json", {"strict": True, "exit_code": 0, "core_passed": True,
                                       "delivery_digest": fingerprint(root), "summary": {"warnings": 0}})


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.left = Path(temp.name) / "left"
        self.right = Path(temp.name) / "right"
        report(self.left)
        report(self.right)

    def compare(self):
        return benchmark.prepare(self.left, self.right, "D1")

    def test_no_free_grade_for_missing_audit_or_budget(self):
        data = self.compare()
        self.assertFalse(data["budget_comparable"])
        output = benchmark.assess(data)
        self.assertIsNone(output["evaluation"]["left"]["accuracy"]["percent"])
        self.assertIsNone(output["sides"]["right"]["efficiency"]["per_10k"])
        self.assertIn("未评估", benchmark.html(output))

    def test_changed_question_date_or_stale_draft_prevent_comparison(self):
        for mod in ({"question":"是否已经回款？"}, {"cutoff":"2026-11-01"}):
            report(self.right, **mod)
            with self.subTest(mod=mod), self.assertRaises(ValueError):
                self.compare()
        report(self.right)
        (self.right / "report/research_report.md").write_text("变更")
        with self.assertRaises(ValueError):
            self.compare()

    def test_only_original_source_counts_for_accuracy(self):
        data = self.compare()
        form = benchmark.review_form(data)
        form["reviewer"] = "样本评审"
        a, b = form["sides"]["left"]["facts"].values()
        a.update(basis="archive", result="supported", reason="摘要相符")
        b.update(basis="original", result="contradicted", reason="原文口径不同")
        with self.assertRaises(ValueError):
            benchmark.assess(data, form)
        b["checked_on"] = "2026-10-02"
        results = benchmark.assess(data, form)["evaluation"]["left"]
        self.assertEqual(results["accuracy"], benchmark.rate(0, 1))
        self.assertEqual(results["archive_support"], benchmark.rate(1, 1))
        self.assertEqual(results["audit_coverage"], benchmark.rate(1, 2))
        a["finding"] = "替换成另一条事实"
        with self.assertRaises(ValueError):
            benchmark.assess(data, form)

    def test_form_is_bound_to_usage_and_text_and_escaped(self):
        data = self.compare()
        form = benchmark.review_form(data)
        form["reviewer"] = "<script>alert('x')</script>"
        rubric = form["sides"]["left"]["rubric"]["revision"]
        rubric.update(grade="partial", reason="限定了样本", excerpt="不存在的句子")
        with self.assertRaises(ValueError):
            benchmark.assess(data, form)
        rubric["excerpt"] = result()["D1"]["change_if"]
        html = benchmark.html(benchmark.assess(data, form))
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        write(self.left / "data/time_breakdown.json", {"usage": usage()})
        with self.assertRaises(ValueError):
            benchmark.assess(self.compare(), form)

    def test_evidence_dates_and_conflicting_roles(self):
        ch = recorded_chapter()
        refs = ch["sources"]
        claim = ch["claims"][0]
        claim["opposing_evidence_ids"] = ["E2"]
        def metrics():
            return benchmark.evidence_metrics([ch], refs, "2026-10-01")
        self.assertEqual(metrics()["traceable"]["percent"], 100)
        self.assertEqual(metrics()["counter"]["n"], 0)
        claim["supporting_evidence_ids"] = ["E1"]
        self.assertEqual(metrics()["counter"]["n"], 1)
        refs[1]["publish_date"] = "2027-12-31"
        self.assertEqual(metrics()["future"], 1)
        self.assertEqual(metrics()["counter"]["n"], 0)
        refs[1]["publish_date"] = ""
        self.assertEqual(metrics()["unknown_date"], 1)
        ch["data_points"][0]["provenance"][0]["locator"] = ""
        self.assertLess(metrics()["traceable"]["percent"], 100)

    def test_budget_requires_all_cells_and_same_cap(self):
        cap = {"tokens": 12000, "tool_calls": 60}
        for root in (self.left, self.right):
            report(root, budget=cap, counters=usage())
        data = self.compare()
        self.assertTrue(data["budget_comparable"])
        self.assertEqual(data["sides"]["left"]["efficiency"]["per_10k"], 20)
        for limit in (11000, 13000):
            report(self.right, budget={**cap, "tokens": limit}, counters=usage())
            self.assertFalse(self.compare()["budget_comparable"])
        counts = usage()
        counts["research"]["initial"]["new_evidence"] = None
        self.assertIsNone(benchmark.efficiency(counts, cap)["per_10k"])
        with self.assertRaises(ValueError):
            benchmark.efficiency(counts, {"tokens": True, "tool_calls": 5})

    def test_scope_is_paired_and_bound_to_review(self):
        scope = {"population": "试点合同", "metric": "每席续签价", "period": "2026 Q3", "version": "标准版"}
        old = benchmark.review_form(self.compare())
        old["reviewer"] = "甲"

        def set_scope(root, value):
            write(root / "sources/delivery_brief.json", {"analysis_plan": plan(), "benchmark_scope": value})
            write(root / "data/qc_debt.json", {"strict": True, "exit_code": 0, "core_passed": True,
                                              "delivery_digest": fingerprint(root), "summary": {"warnings": 0}})

        set_scope(self.left, scope)
        with self.assertRaisesRegex(ValueError, "研究口径不同"):
            self.compare()
        set_scope(self.right, scope)
        current = self.compare()
        with self.assertRaisesRegex(ValueError, "不匹配"):
            benchmark.assess(current, old)
        self.assertIn("每席续签价", benchmark.html(benchmark.assess(current)))
        for field in scope:
            set_scope(self.right, {**scope, field: "另一口径"})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "研究口径不同"):
                self.compare()
        set_scope(self.right, {**scope, "period": " "})
        with self.assertRaisesRegex(ValueError, "benchmark_scope"):
            self.compare()

    def test_undated_and_late_sources_cannot_establish_historical_support(self):
        data = self.compare()
        form = benchmark.review_form(data)
        form["reviewer"] = "甲"
        a, b = form["sides"]["left"]["facts"].values()
        for item in (a, b):
            item.update(basis="original", result="supported", checked_on="2026-11-15", reason="原文有明示")
        a["version_on"] = "2026-10-02"
        assessment = benchmark.assess(data, form)
        self.assertEqual(assessment["distinct_observations"], 2)
        left = assessment["evaluation"]["left"]
        self.assertEqual(left["accuracy"], benchmark.rate(2, 2))
        self.assertEqual(left["dated_coverage"], benchmark.rate(0, 2))
        self.assertIsNone(left["dated_agreement"]["percent"])
        self.assertEqual([r["date_status"] for r in left["facts"]], ["later", "unknown"])
        a.update(version_on="2026-10-01", verified_url="https://one.example/a?hl=zh-cn")
        b.update(version_on="2026-09-30", result="contradicted")
        assessment = benchmark.assess(data, form)
        left = assessment["evaluation"]["left"]
        self.assertEqual(left["dated_coverage"], benchmark.rate(2, 2))
        self.assertEqual(left["dated_agreement"], benchmark.rate(1, 2))
        self.assertIn("核对版本", benchmark.html(assessment))
        b["result"] = "unclear"
        self.assertEqual(benchmark.assess(data, form)["evaluation"]["left"]["dated_coverage"], benchmark.rate(1, 2))

    def test_verify_does_not_accept_invalid_date_or_another_document(self):
        data = self.compare()
        form = benchmark.review_form(data)
        form["reviewer"] = "甲"
        note = next(iter(form["sides"]["left"]["facts"].values()))
        note.update(version_on="2026-10-02")
        with self.assertRaises(ValueError):
            benchmark.assess(data, form)
        note.update(basis="original", result="supported", checked_on="2026-10-01", reason="核对原文")
        for version in ("2026-10-02", "2026-02-30", "tomorrow"):
            note["version_on"] = version
            with self.subTest(version=version), self.assertRaises(ValueError):
                benchmark.assess(data, form)
        note["version_on"] = "2026-09-30"
        for url in ("https://two.example/a", "https://one.example/a?product=2", "javascript:alert(0)"):
            note["verified_url"] = url
            with self.subTest(url=url), self.assertRaises(ValueError):
                benchmark.assess(data, form)
