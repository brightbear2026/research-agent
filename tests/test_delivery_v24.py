"""Regression cases for release acceptance, independent of the live archive."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_research_quality import recorded_chapter
from tools import claim_ledger, qc, workflow_policy as workflow
from tools.claim_ledger import build_ledger, audit_text, extract_anchors
from tools.render_html import render, TEMPLATE_DIR
from tools.aggregate_meta import emit_evidence, validate_chapters


class RelationTests(unittest.TestCase):
    def test_numeric_precision(self):
        self.assertEqual(extract_anchors("1234 元与 1235 元、12,345.67%")["numbers"],
                         ["1234", "12345.67%", "1235"])

    def test_existing_number_reference_and_entity_swaps(self):
        for before, after in [
            ("40% 已使用，56% 试点，4% 未采用。[9]", "56% 已使用，40% 试点，4% 未采用。[9]"),
            ("甲为 82% [1]。乙为 64% [2]。", "甲为 64% [1]。乙为 82% [2]。"),
            ("甲公司收入 12 亿元[1]。乙公司收入 15 亿元[2]。", "乙公司收入 12 亿元[1]。甲公司收入 15 亿元[2]。"),
            ("甲为 40%，乙为 56%[1]。", "乙为 40%，甲为 56%[1]。"),
            ("甲已投产。[1]乙在试点。[2]", "甲已投产。[2]乙在试点。[1]"),
            ("甲已投产[1]。乙在试点[2]。", "甲已投产[2]。乙在试点[1]。"),
            ("甲收入 1234 元[1]。乙收入 1235 元[2]。", "甲收入 1235 元[1]。乙收入 1234 元[2]。"),
            ("甲售出 20 件[1]。乙售出 30 件[2]。", "甲售出 20 件[2]。乙售出 30 件[1]。"),
        ]:
            with self.subTest(after=after):
                self.assertTrue(audit_text(after, build_ledger(before, []))["errors"])

    def test_v1_audit_uses_original_file_and_rejects_a_swap(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            before = root / "before.md"
            before.write_text("甲有 1234 元[1]。乙有 1235 元[2]。")
            final = root / "final.md"
            final.write_text("甲有 1235 元[1]。乙有 1234 元[2]。")
            old = {"ledger_version": 1, "baseline_anchors": extract_anchors(
                before.read_text(), number_re=claim_ledger._V1_NUMBER_RE)}
            path = root / "ledger.json"
            path.write_text(json.dumps(old))
            args = ["claim_ledger.py", "audit", "--baseline", str(before),
                    "--ledger", str(path), "--final", str(final)]
            with patch("sys.argv", args):
                self.assertEqual(claim_ledger.main(), 1)
                final.write_text(before.read_text())
                self.assertEqual(claim_ledger.main(), 0)
                before.write_text("另一份组装稿。")
                self.assertEqual(claim_ledger.main(), 2)
            self.assertEqual(json.loads(path.read_text()), old)

    def test_v2_ledger_requires_matching_assembly_and_bindings(self):
        original = "采用率为 30%[1]。"
        ledger = build_ledger(original, [])
        with self.assertRaises(ValueError):
            claim_ledger.audit_baseline(ledger, "采用率为 40%[1]。")
        ledger.pop("bindings")
        with self.assertRaises(ValueError):
            claim_ledger.audit_baseline(ledger, original)

    def test_reorder_and_formatting_allowed(self):
        ledger = build_ledger("甲有 1,234 项[1]。乙有 50%[2]。", [])
        self.assertFalse(audit_text("乙有 **50％**[2]。甲有 1234 项[1]。", ledger)["errors"])


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        for name in ("report", "sources", "data", "images"):
            (self.root / name).mkdir()
        self.md = self.root / "report/research_report.md"
        self.html = self.md.with_suffix(".html")
        self.md.write_text("# 章节\n\n试点已覆盖两个站点。\n\n![示意](../images/a.png)\n")
        (self.root / "images/a.png").write_bytes(b"image fixture")
        self.ch = recorded_chapter()
        self.q = self.ch["research_questions"][0]
        self.q.update(priority="P0", answer="试点已覆盖两个站点")
        self.brief = self.root / "sources/delivery_brief.json"
        self.brief.write_text(json.dumps({"p0_questions":{"ch01":["Q1"]}}))
        self.cfg = workflow.load_config()
        self.state = workflow.initial_state("execution", self.cfg)
        self.state["phase"] = "deliver"

    def quality(self):
        (self.root / "data/chapter_meta.json").write_text(json.dumps([self.ch]))
        report = qc.Report()
        qc.check_research_quality(report, self.root, True)
        return report.errors

    def test_p0_plan_cannot_be_skipped_or_downgraded(self):
        self.assertFalse(self.quality())
        self.q["priority"] = "P1"
        self.assertTrue(self.quality())
        self.q["priority"] = "P0"
        self.brief.write_text('{"p0_questions":{"ch02":["Q1"]}}')
        self.assertTrue(self.quality())
        self.brief.write_text('{"p0_questions":{}}')
        self.assertTrue(self.quality())

    def test_outline_plan_cannot_be_shortened_in_both_brief_and_metadata(self):
        self.brief.write_text('{"p0_questions":{"ch01":["Q1","Q2"]}}')
        self.state["phase"] = "outline"
        state, _ = workflow.advance_state(self.state, self.cfg, root=self.root)
        workflow.save_state(self.root, state)
        self.brief.write_text('{"p0_questions":{"ch01":["Q1"]}}')
        self.assertTrue(any("ch01/Q2" in msg for msg in self.quality()))

    def test_hidden_answer_in_heading_comment_code_or_appendix_does_not_count(self):
        self.q["answer"] = "结论尚无定论"
        self.md.write_text("# 结论尚无定论\n\n<!-- 结论尚无定论 -->\n\n"
                           + "```\n结论尚无定论\n```\n\n## 附录\n\n结论尚无定论")
        self.assertTrue(self.quality())

    def test_cli_rejects_copied_debt_and_records_usage(self):
        workflow.save_state(self.root, self.state)
        other = self.root / "elsewhere.json"
        other.write_text('{"core_passed":true,"strict":true,"exit_code":0,"delivery_digest":"copied"}')
        def invoke(command, *args):
            with patch("sys.argv", ["workflow_policy.py", command, "--root", str(self.root), *args]):
                return workflow.main()
        self.assertEqual(invoke("record-debt", "--from", str(other)), 0)
        self.assertEqual(invoke("advance"), 5)
        self.assertEqual(workflow.load_state(self.root)["workflow_status"], "running")
        self.assertEqual(invoke("record-usage", "--kind", "followup", "--phase", "research",
                                "--new-evidence", "0", "--tool-calls", "8"), 0)
        usage = workflow.load_state(self.root)["telemetry"]["usage"]["research"]["followup"]
        self.assertEqual(usage, {"tokens": None, "new_evidence": 0, "tool_calls": 8})

    def test_p0_requires_evidence_and_visible_answer_or_disclosed_impact(self):
        self.q["answer"] = "原文没有这个回答"
        self.assertTrue(self.quality())
        self.q.update(status="partial", answer="试点已覆盖两个站点", gap_reason="未公开全量数据")
        self.assertTrue(self.quality())
        self.q["decision_impact"] = "暂缓全网推广"
        self.assertTrue(self.quality())
        self.md.write_text(self.md.read_text() + "\n未公开全量数据，暂缓全网推广。")
        self.assertFalse(self.quality())
        self.q.update(status="unanswered", evidence_ids=[], answer="")
        self.assertFalse(self.quality())
        card = json.loads((self.root / "data/quality_scorecard.json").read_text())
        self.assertEqual(card["p0_questions"][0]["decision_impact"], "暂缓全网推广")
        self.assertEqual(card["metrics"]["p0_question_answer_coverage"]["covered"], 0)
        self.q.update(status="answered")
        self.assertTrue(self.quality())

    def test_dual_role_is_explained_and_excluded_from_support(self):
        c = self.ch["chapter_conclusion"]
        c["opposing_evidence_ids"] = ["E1"]
        self.assertTrue(self.quality())
        self.assertEqual(emit_evidence([self.ch])[0]["independent_source_count"], "1")
        report = qc.Report()
        qc.check_evidence_independence(report, self.root, "标准", True)
        self.assertTrue(report.errors)
        c["evidence_role_notes"] = {"E1": {"support": "试点有效", "oppose": "规模扩展受限"}}
        self.assertFalse(self.quality())
        self.assertIn("规模扩展受限", emit_evidence([self.ch])[0]["limitations"])
        c["evidence_role_notes"]["E1"]["oppose"] = ""
        self.assertTrue(validate_chapters([self.ch])[1].errors)

    def test_html_content_links_and_images(self):
        from tools.delivery import html_errors
        render(self.md, self.html, self.root, TEMPLATE_DIR / "report.html.j2")
        original = self.html.read_text()
        self.assertFalse(html_errors(self.md, self.root))
        for broken in ("<html><body></body></html>", "<html><body>ok</body></html>",
                       original.replace("已覆盖", "未覆盖"),
                       original.replace('href="#sec-1"', 'href="#missing"'),
                       original.replace('href="#sec-1"', ""),
                       original.replace('src="../images/a.png"', 'src="../images/b.png"')):
            with self.subTest(broken=broken[:55]):
                self.html.write_text(broken)
                self.assertTrue(html_errors(self.md, self.root))
        self.html.write_text(original)
        (self.root / "images/a.png").unlink()
        self.assertTrue(html_errors(self.md, self.root))

    def test_linked_original_image_is_bound_to_acceptance(self):
        from tools.delivery import fingerprint, html_errors
        self.md.write_text("# 正文\n\n[查看原图](../images/a.png)")
        render(self.md, self.html, self.root, TEMPLATE_DIR / "report.html.j2")
        initial = fingerprint(self.root)
        image = self.root / "images/a.png"
        image.write_bytes(b"replacement")
        self.assertNotEqual(fingerprint(self.root), initial)
        image.unlink()
        self.assertTrue(html_errors(self.md, self.root))

    def test_deliver_needs_current_strict_qc(self):
        state, action = workflow.advance_state(self.state, self.cfg)
        self.assertEqual((state["workflow_status"], action), ("running", "qc_required"))

    def test_usage_is_per_phase_idempotent_and_distinguishes_unknown(self):
        state = workflow.record_usage(self.state, "research", "initial", tokens=120, tool_calls=3)
        state = workflow.record_usage(state, "research", "initial", tokens=145, new_evidence=4)
        state = workflow.record_usage(state, "research", "followup", new_evidence=1)
        workflow.write_time_breakdown(self.root, state)
        usage = json.loads((self.root / "data/time_breakdown.json").read_text())["usage"]["research"]
        self.assertEqual(usage["initial"], {"tokens":145,"tool_calls":3,"new_evidence":4})
        self.assertIsNone(usage["followup"]["tokens"])
        with self.assertRaises(ValueError):
            workflow.record_usage(state, "research", "followup", tokens=-1)
