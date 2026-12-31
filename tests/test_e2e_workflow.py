from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.aggregate_meta import run as aggregate
from tools.claim_ledger import audit_text
from tools.independent_review import prepare
from tools.merge import main as merge
from tools.qc import run as qc
from tools.scaffold import scaffold
from tools.render_html import render, TEMPLATE_DIR
from tools.delivery import acceptance
from tools.workflow_policy import (
    advance_state, load_state, save_state,
    initial_state,
    load_config,
    register_chapters,
    update_chapter_status,
)


class EndToEndWorkflowTests(unittest.TestCase):
    def test_minimal_six_phase_execution_pipeline(self) -> None:
        self.run_pipeline(False)

    def test_adaptive_six_phase_execution_pipeline(self) -> None:
        self.run_pipeline(True)

    def test_synthesis_six_phase_execution_pipeline(self) -> None:
        self.run_pipeline(True, original=True)

    def run_pipeline(self, adaptive, original=False) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            scaffold(root, force=False, allowed_parent=root.parent)
            defaults = json.loads((root / "sources/delivery_brief.json").read_text())
            (root / "sources/delivery_brief.json").write_text('{"p0_questions":{"ch01":["Q1"]},"glossary_required":true,"review_policy":"always","evidence_policy":"per_claim","semantic_review":true}')
            if adaptive:
                path = root / "sources/delivery_brief.json"
                brief = json.loads(path.read_text())
                brief.update(research_policy="adaptive", discovery_review=True, cross_source_review=True)
                if original:
                    brief = defaults
                    brief["question_understanding"]["M1"] = {
                        "intent": "describe", "reading": "按年度统计中国目标市场规模", "purpose": "核实目标市场总额",
                        "terms": {"市场规模": "本次统计的全年金额"}, "near_miss": "某家公司的收入有多少？",
                        "focus": {"市场规模": {"aliases": ["规模"], "proxies": ["公司收入"]}}}
                    brief.update(questions=["市场规模是多少？"], p0_questions={"ch01": ["Q1"]},
                                 p0_question_text={"ch01/Q1": "规模多大？"},
                                 question_map={"M1": {"parts": ["ch01/Q1"], "intent": "describe", "visual": "text"}})
                path.write_text(json.dumps(brief))
            glossary = root / "data/glossary.md"
            glossary.write_text(glossary.read_text() +
                                "| Market Size | 本次测算的目标市场总额 | 市场规模 | | 市场大小 | 研究卡约定 |\n")
            config = load_config()
            state = initial_state("execution", config)
            for expected in ("kickoff", "survey", "outline"):
                self.assertEqual(state["phase"], expected)
                state, action = advance_state(state, config, root=root)
                self.assertEqual(action, "advanced")

            save_state(root, state)
            state = register_chapters(state, ["ch01"])
            state = update_chapter_status(state, "ch01", "in_progress")

            draft = root / "report" / "_draft_ch01_intro.md"
            analysis = "两份独立材料的统计范围一致，结论仍以所列时间和地域为限。"
            draft.write_text(
                "# 第 1 章 市场\n\n## 本章结论\n\n"
                "【事实】2025 年中国目标市场规模为 10 亿元"
                "[[SRC|网页|甲机构|年度报告|官网|2025-01-01|https://one.example/report|2026-08-09|A]]"
                "[[SRC|网页|乙机构|交叉验证报告|官网|2025-02-01|https://two.example/report|2026-08-09|B]]。\n\n"
                "## 分析与边界\n\n" + analysis + "\n\n"
                "## 对决策的含义\n\n保持观察。\n",
                encoding="utf-8",
            )
            meta = {
                "research_questions": [{"question_id": "Q1", "question": "规模多大？", "priority": "P0",
                                        "answer": "2025 年中国目标市场规模为 10 亿元",
                                        "status": "answered", "evidence_ids": ["E1", "E2"]}],
                "schema_version": 2,
                "chapter_id": "ch01", "title": "市场", "reader_question": "规模多大？",
                "thesis": "市场规模为 10 亿元", "argument_role": "量化市场",
                "sources": [
                    {"source_id": "S1", "title": "年度报告", "url": "https://one.example/report", "organization": "甲机构", "publish_date": "2025-01-01", "tier": "A", "independence_group": "甲机构"},
                    {"source_id": "S2", "title": "交叉验证报告", "url": "https://two.example/report", "organization": "乙机构", "publish_date": "2025-02-01", "tier": "B", "independence_group": "乙机构"},
                ],
                "claims": [{"claim_id": "C1", "text": "2025 年中国目标市场规模为 10 亿元", "source_ids": ["S1", "S2"], "supporting_evidence_ids": ["E1", "E2"], "opposing_evidence_ids": [], "confidence": "中高", "limitations": []}],
                "data_points": [
                    {"evidence_id": "E1", "claim_id": "C1", "source_ids": ["S1"], "value": 10, "unit": "亿元", "stat_time": "2025", "region": "中国", "population_or_scope": "目标市场", "definition": "报告口径", "confidence": "中高", "limitations": []},
                    {"evidence_id": "E2", "claim_id": "C1", "source_ids": ["S2"], "value": 10, "unit": "亿元", "stat_time": "2025", "region": "中国", "population_or_scope": "目标市场", "definition": "报告口径", "confidence": "中高", "limitations": []},
                ],
                "screenshots": [], "controversies": [], "gaps": [],
                "chapter_conclusion": {"claim_id": "C1", "judgment": "2025 年中国目标市场规模为 10 亿元", "supporting_evidence_ids": ["E1", "E2"], "opposing_evidence_ids": [], "conditions": "报告口径", "time_range": "2025", "confidence": "中高", "limitations": [], "decision_implication": "保持观察"},
            }
            meta["data_points"][0]["provenance"] = [{
                "source_id": "S1", "locator": "第 3 页", "excerpt": "2025 年目标市场规模为 10 亿元。",
                "access_date": "2026-08-09",
            }]
            draft.with_suffix(".meta.json").write_text(
                json.dumps(meta, ensure_ascii=False), encoding="utf-8"
            )
            state = update_chapter_status(state, "ch01", "completed")
            save_state(root, state)

            with patch("sys.argv", ["merge.py", str(root), "--require-meta", "--depth", "快速"]):
                self.assertEqual(merge(), 0)
            self.assertEqual(aggregate(root, "data/chapter_meta.json", force=True), 0)

            assembled = (root / "report" / "_assembled_report.md").read_text(encoding="utf-8")
            ledger = json.loads((root / "data" / "claim_ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(audit_text(assembled, ledger)["errors"], [])
            self.assertTrue((root / "data" / "source_data.csv").exists())
            self.assertTrue((root / "evidence" / "evidence_matrix.csv").exists())

            final = root / "report" / "research_report.md"
            final.write_text(assembled, encoding="utf-8")
            html = final.with_suffix(".html")
            render(final, html, root, TEMPLATE_DIR / "report.html.j2")
            review_file = root / "data/independent_review.json"
            self.assertEqual(qc(root, final, True, True, "快速"), 1)
            form = prepare(root)
            form.update(mode="independent", author="甲", reviewer="乙")
            if original:
                self.assertIn("kickoff_questions", state)
                self.assertIn("outline_synthesis", state)
                self.assertTrue(state["kickoff_editorial_review"])
                self.assertEqual(form["originals"]["M1"]["context"]["understanding"],
                                 state["kickoff_understanding"]["M1"])
                editor = form["originals"]["M1"]["editorial"]
                self.assertTrue(editor["unchanged"])
                editor.update(why="两份独立材料的统计范围一致",
                              keep_reason="原句同时限定年份和中国市场，并说明两份材料统计范围一致。")
                form["originals"]["M1"].update(status="answered", answer="目标市场规模为 10 亿元",
                    limit="结论仍以所列时间和地域为限", assessment="只核实中国目标市场全年总额",
                    visual_reason="单个读数，正文已说明口径")
            item = form["items"]["ch01/Q1"]
            self.assertEqual(state["outline_evidence_policy"], "per_claim")
            self.assertIs(state["outline_semantic_review"], True)
            checks = form["support"]["ch01/Q1"]["checks"]
            self.assertEqual(len(checks), 2)
            for check in checks:
                check.update(verdict="supported", basis="original", source_index=0,
                             scope="中国目标市场全年", reason="对照表头及总计行")
            item.update(verdict="needs_research", reason="需复核样本", search_for="地区范围", stop_when="找到报告定义")
            review_file.write_text(json.dumps(form))
            self.assertEqual(qc(root, final, True, True, "快速"), 1)
            card = json.loads((root / "data/quality_scorecard.json").read_text())
            self.assertEqual(card["review"]["follow_up"][0]["question"], "ch01/Q1")
            if original:
                self.assertEqual(card["review"]["originals"]["M1"]["status"], "answered")
            item.update(verdict="supported", basis="original", source_index=0, reason="年度报告口径吻合",
                        alternative="排除仅统计部分地区的解释", change_if="原表勘误或口径变更",
                        search_for="", stop_when="")
            review_file.write_text(json.dumps(form))
            checks[1].update(verdict="needs_research", reason="待核分母")
            review_file.write_text(json.dumps(form))
            self.assertEqual(qc(root, final, True, True, "快速"), 1)
            card = json.loads((root / "data/quality_scorecard.json").read_text())
            self.assertEqual(card["review"]["follow_up"][0]["question"], "ch01/Q1#2")
            checks[1]["verdict"] = "supported"
            review_file.write_text(json.dumps(form))
            for flags in ({"strict": False}, {"strict": True, "skip_readability": True}):
                self.assertEqual(qc(root, final, skip_links=True, depth="快速", **flags), 0)
                self.assertEqual(acceptance(root)[0], "qc_required")
            alternate = final.with_name("preview.md")
            alternate.write_text(assembled)
            alternate.with_suffix(".html").write_bytes(html.read_bytes())
            self.assertEqual(qc(root, alternate, True, True, "快速"), 0)
            self.assertEqual(acceptance(root)[0], "qc_required")
            self.assertEqual(qc(root, final, True, True, "标准"), 1)
            self.assertEqual(acceptance(root)[0], "qc_failed")
            brief = root / "sources/delivery_brief.json"
            original = brief.read_bytes()
            brief.write_text("{}")
            self.assertEqual(qc(root, final, True, True, "快速"), 1)
            self.assertEqual(acceptance(root)[0], "qc_failed")
            brief.write_bytes(original)
            self.assertEqual(
                qc(
                    root,
                    final,
                    skip_links=True,
                    strict=True,
                    depth="快速",
                    citation_baseline=root / "report" / "_assembled_report.md",
                    claim_ledger=root / "data" / "claim_ledger.json",
                ),
                0,
            )

            if adaptive:
                before = draft.read_bytes()
                draft.write_bytes(before + b" ")
                self.assertEqual(acceptance(root)[0], "qc_stale")
                self.assertEqual(qc(root, final, True, True, "快速"), 1)
                self.assertIn("重新组装", (root / "data/quality_scorecard.json").read_text())
                draft.write_bytes(before)

            # A fresh review cannot authorize changing an already frozen recommendation.
            reviewed = review_file.read_bytes()
            for old, new in [
                ("统计范围一致", "统计范围不一致"),
                ("保持观察。", "立即扩大投入。"),
                ("10 亿元", "10 亿元，但该数字只代表其中一个城市"),
            ]:
                with self.subTest(edit=new):
                    final.write_text(assembled.replace(old, new, 1))
                    render(final, html, root, TEMPLATE_DIR / "report.html.j2")
                    review_file.unlink()
                    form["digest"] = prepare(root)["digest"]
                    review_file.write_text(json.dumps(form))
                    self.assertEqual(qc(root, final, True, True, "快速"), 1)
                    debt = json.loads((root / "data/qc_debt.json").read_text())
                    self.assertTrue(any("语义核对" in error for error in debt["errors"]))
                    self.assertEqual(acceptance(root)[0], "qc_failed")
            final.write_text(assembled)
            render(final, html, root, TEMPLATE_DIR / "report.html.j2")
            review_file.write_bytes(reviewed)
            self.assertEqual(qc(root, final, True, True, "快速"), 0)

            for expected in ("research", "assemble", "deliver"):
                self.assertEqual(state["phase"], expected)
                if expected == "deliver":
                    original_review = review_file.read_bytes()
                    review_file.write_bytes(original_review + b" ")
                    self.assertEqual(advance_state(state, config, root=root)[1], "qc_stale")
                    review_file.write_bytes(original_review)
                    old_terms = glossary.read_bytes()
                    glossary.write_text(glossary.read_text().replace("市场规模", "市场总额"))
                    self.assertEqual(advance_state(state, config, root=root)[1], "qc_stale")
                    glossary.write_bytes(old_terms)
                    original_html = html.read_bytes()
                    html.write_bytes(original_html + b"<!-- edited -->")
                    self.assertEqual(advance_state(state, config, root=root)[1], "qc_stale")
                    html.write_bytes(original_html)
                state, _ = advance_state(state, config, root=root)
            self.assertEqual(state["workflow_status"], "completed")
            self.assertEqual(state["confirmation_count"], 0)
            self.assertTrue(state["completeness_debt"]["core_passed"])
            save_state(root, state)
            self.assertEqual(load_state(root)["delivery_status"], "accepted")
            final.write_text(assembled + "\n变动")
            self.assertEqual(load_state(root)["workflow_status"], "running")
            self.assertEqual(load_state(root)["delivery_status"], "qc_stale")


if __name__ == "__main__":
    unittest.main()
