from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.aggregate_meta import run as aggregate
from tools.claim_ledger import audit_text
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
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            scaffold(root, force=False, allowed_parent=root.parent)
            (root / "sources/delivery_brief.json").write_text('{"p0_questions":{"ch01":["Q1"]},"glossary_required":true}')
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
            draft.with_suffix(".meta.json").write_text(
                json.dumps(meta, ensure_ascii=False), encoding="utf-8"
            )
            state = update_chapter_status(state, "ch01", "completed")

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

            for expected in ("research", "assemble", "deliver"):
                self.assertEqual(state["phase"], expected)
                if expected == "deliver":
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
