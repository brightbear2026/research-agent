"""Exercise the local history workflow without touching the live archive."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_research_index import chapter
from tools import research_memory as memory
from tools.delivery import fingerprint
from tools.workflow_policy import advance_state, initial_state, load_config


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


class MemoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "projects"
        self.watch = self.root / "research_watch.json"
        put(self.watch, {"产品": ["AI SOC"]})
        self.ch = chapter()
        self.meta = self.report("old", self.ch)
        self.state = self.root / ".research-memory/state.json"

    def report(self, slug, ch, cutoff="2026-10-10"):
        folder = self.root / slug
        (folder / "report").mkdir(parents=True, exist_ok=True)
        (folder / "report/research_report.md").write_text(
            f"---\ntitle: {slug}\ndata_cutoff_date: {cutoff}\n---\n研究材料", encoding="utf-8")
        path = folder / "data/chapter_meta.json"
        put(path, [ch])
        return path

    def refresh(self):
        return memory.refresh(self.root)

    def test_baseline_diff_and_review_survive_refresh(self):
        self.assertEqual(self.refresh()["events"], [])
        self.ch["data_points"][0]["value"] = 8
        put(self.meta, [self.ch])
        events = self.refresh()["events"]
        # Chapter and claim share a claim id but are distinct judgments.
        self.assertEqual(len(events), 2)
        self.assertTrue(all("0 → 8" in str(e) for e in events))
        self.assertEqual(events, self.refresh()["events"])
        memory.refresh(self.root, review=(events[0]["id"], "已核对原表，保持判断"))
        self.assertEqual(self.refresh()["events"][0]["note"], "已核对原表，保持判断")
        self.ch["claims"][0]["opposing_evidence_ids"] = []
        put(self.meta, [self.ch])
        result = self.refresh()["events"]
        self.assertEqual(len(result), 3)
        self.assertIn("反方", str(result[-1]))
        self.assertFalse(result[-1].get("note"))

    def test_cross_report_matching_and_watch(self):
        self.refresh()
        second = chapter()
        second["data_points"][0]["value"] = 5
        second["data_points"][0]["population_or_scope"] = "全国"
        self.report("new", second, "2026-11-02")
        events = self.refresh()["events"]
        self.assertEqual([e["kind"] for e in events], ["watch"])
        second["data_points"][0]["population_or_scope"] = "试点"
        second["sources"][0]["url"] = "http://www.a.example/a/?utm_source=email"
        self.report("new", second, "2026-11-02")
        updated = self.refresh()["events"]
        shared = [e for e in updated if e["kind"] == "cross"]
        self.assertEqual(len(shared), 2)
        self.assertTrue(all("old" == e["slug"] and "new" in str(e) for e in shared))
        self.assertEqual(self.refresh()["events"], updated)
        put(self.watch, {"新订阅": ["计价"]})
        self.assertEqual(self.refresh()["events"], updated)

    def test_quote_change_vs_access_and_order(self):
        self.refresh()
        self.ch["data_points"][0]["provenance"][0]["access_date"] = "2026-10-13"
        self.ch["sources"].reverse()
        self.ch["claims"][0]["supporting_evidence_ids"].reverse()
        put(self.meta, [self.ch])
        self.assertEqual(self.refresh()["events"], [])
        self.ch["data_points"][0]["provenance"][0]["excerpt"] = "修订摘录"
        put(self.meta, [self.ch])
        self.assertEqual(len(self.refresh()["events"]), 2)

    def test_quality_cutoff_self_exclusion_and_removals(self):
        self.report("future", chapter(), "2026-11-07")
        self.report("draft", chapter())
        self.report("failed", chapter())
        self.report("retired", chapter())
        put(self.root / "knowledge_overrides.json", {"retired": {"superseded_by": "old"}})
        put(self.root / "failed/data/qc_debt.json", {"core_passed": False})
        data = self.refresh()
        brief = memory.brief(data, ["AI SOC"], exclude="draft", as_of="2026-10-11")
        self.assertIn("old", brief)
        self.assertIn("历史", brief)
        self.assertIn("配额限制", brief)
        self.assertIn("表三", brief)
        self.assertNotIn("错误关联", brief)
        for slug in ("future", "draft", "failed", "retired"):
            self.assertNotIn(slug, brief)
        self.ch["claims"] = []
        put(self.meta, [self.ch])
        events = self.refresh()["events"]
        self.assertEqual([e["kind"] for e in events], ["removed"])

    def test_stale_receipt(self):
        folder = self.root / "old"
        put(folder / "data/qc_debt.json", {"strict": True, "exit_code": 0, "core_passed": True,
                                            "delivery_digest": fingerprint(folder)})
        self.assertIn("严格验收", memory.brief(self.refresh(), ["AI SOC"]))
        self.ch["claims"][0]["text"] = "AI SOC 更新"
        put(self.meta, [self.ch])
        data = self.refresh()
        self.assertNotIn("AI SOC 更新", memory.brief(data, ["AI SOC"]))
        self.assertIn("status", [e["kind"] for e in data["events"]])

    def test_corruption_fails_closed(self):
        self.refresh()
        old = self.state.read_bytes()
        for bad in ("[", "{}", "[3]", "[]"):
            self.meta.write_text(bad)
            with self.assertRaises(ValueError):
                self.refresh()
            self.assertEqual(old, self.state.read_bytes())
        self.state.write_text("bad")
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual(self.state.read_text(), "bad")

    def test_rendered_text_and_protected_outputs(self):
        self.ch["claims"][0]["text"] = "AI SOC <script>alert(2)</script>"
        put(self.meta, [self.ch])
        self.refresh()
        html = self.root / "research-memory.html"
        self.assertIn("&lt;script&gt;", html.read_text())
        self.assertNotIn("<script>alert(2)", html.read_text())
        html.write_text("我的笔记")
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual(html.read_text(), "我的笔记")

    def test_kickoff_never_injects_history_even_with_legacy_configuration(self):
        dest = self.root / "fresh"
        path = dest / "sources/prior_research.md"
        path.parent.mkdir(parents=True)
        path.with_name("stage1_kickoff.md").write_text("课题：**AI SOC 与分诊**")
        config = load_config()
        state = initial_state("regular", config)
        _, action = advance_state(state, config, root=dest)
        self.assertEqual(action, "needs_confirmation")
        self.assertFalse(path.exists())
        put(path.with_name("delivery_brief.json"), {"memory_terms": ["AI SOC"]})
        state["memory"] = {"status": "ready", "path": "sources/prior_research.md"}
        with patch.object(memory, "refresh", side_effect=AssertionError("不能访问其他课题")), \
             patch.object(memory, "scan", side_effect=AssertionError("禁止扫描档案")):
            updated, action = advance_state(state, config, root=dest, confirmed=True)
        self.assertEqual(action, "advanced")
        self.assertNotIn("memory", updated)
        self.assertFalse(path.exists())
        self.assertFalse(self.state.exists())
        path.write_text("旧判断")
        advance_state(state, config, root=dest, confirmed=True)
        self.assertEqual(path.read_text(), "旧判断")

    def test_decision_keeps_uncertainty_and_references(self):
        from tests.test_analysis_review import plan, result
        from tests.test_research_quality import recorded_chapter

        first, second = recorded_chapter(), recorded_chapter()
        second["chapter_id"] = "ch02"
        path = self.report("decision", first)
        put(path, [first, second])
        decision = result()
        record = decision["D1"]
        record.update(preferred=None, gap="缺少实际续签记录。")
        put(path.with_name("analysis_review.json"), decision)
        put(path.parent.parent / "sources/delivery_brief.json", {"analysis_plan": plan()})
        path.with_name("citations.csv").write_text(
            "id,tier,url\n11,A,https://one.example/a\n22,B,https://two.example/b\n")
        put(self.watch, {"决策": ["扩大试点"]})
        summary = memory.brief(self.refresh(), ["扩大试点"])
        for text in ("缺少实际续签记录", "未决", "若无折扣", "ch02/E2/S2", "https://two.example/b",
                     plan()["D1"]["hypotheses"]["H1"]["prediction"], "提升来自早期折扣"):
            self.assertIn(text, summary)
        second["data_points"][1]["value"] = 456
        put(path, [first, second])
        events = self.refresh()["events"]
        self.assertTrue(any(e["subject"] == record["judgment"] and "456" in str(e) for e in events))

    def test_unrelated_and_incomplete_material_is_not_promoted(self):
        self.ch["claims"][0]["supporting_evidence_ids"] = ["x", "unknown"]
        put(self.meta, [self.ch])
        self.report("old-backup-20261220-082010", chapter())
        self.report("active", chapter())
        put(self.root / "active/.research-workflow.json", {"workflow_status": "running"})
        data = self.refresh()
        self.assertNotIn("AI SOC 计价", memory.brief(data, ["AI SOC"]))
        self.assertEqual(memory.rank(data, ["S"]), [])
        self.assertEqual(len(data["reports"]), 2)

    def test_delivery_is_isolated_and_archive_refresh_is_explicit(self):
        self.refresh()
        folder = self.root / "new"
        self.report("new", chapter())
        config = load_config()
        state = initial_state("execution", config)
        state["phase"] = "deliver"
        _, action = advance_state(state, config, root=folder)
        self.assertEqual(action, "qc_required")
        self.assertNotIn("new", json.loads(self.state.read_text())["reports"])
        before = fingerprint(folder)
        put(folder / "data/qc_debt.json", {"strict": True, "exit_code": 0, "core_passed": True,
                                            "delivery_digest": before})
        updated, action = advance_state(state, config, root=folder)
        self.assertEqual(action, "stop")
        self.assertNotIn("memory", updated)
        self.assertEqual(fingerprint(folder), before)
        self.assertNotIn("new", json.loads(self.state.read_text())["reports"])
        data = self.refresh()
        self.assertEqual(data["reports"]["new"]["status"], "accepted")
        self.assertEqual(len(data["events"]), 1)

    def test_leads_only_read_selected_bibliography(self):
        self.meta.write_text("invalid: old judgments must never be parsed")
        self.watch.write_text("not a configuration")
        self.meta.with_name("citations.csv").write_text(
            "title,publish_date,access_date,url,author_org\n"
            "AI SOC 原判断,2026-12-03,2026-12-04,https://a.example/p,旧机构\n"
            "AI SOC,2026-12-03,2026-12-04,https://a.example/p?utm_source=x,转载\n"
            "AI SOC,2025-12-02,2026-12-06,https://a.example/expired,A\n"
            "AI SOC,2026-12-05,2027-01-02,https://a.example/future,A\n"
            "AI SOC,,2026-12-06,https://a.example/unknown,A\n"
            "AI SOC,2026-12-08,2026-12-06,https://a.example/reversed,A\n"
            "AI SOC,2026-12-08,2026-12-09,file:///etc/hosts,A\n"
            "AI SOC,2026-12-08,2026-12-09,https://a.example/ok,A\n")
        result = memory.leads(self.root, "old", ["AI SOC"], "2026-12-03", "2026-12-09")
        self.assertEqual(result, [
            {"published":"2026-12-08","accessed":"2026-12-09","url":"https://a.example/ok"},
            {"published":"2026-12-03","accessed":"2026-12-04","url":"https://a.example/p"}])
        self.assertFalse(self.state.exists())

    def test_leads_reject_escape_and_unknown_dates(self):
        for slug in ("..", ".", "old/data", "/tmp", "", ".secret"):
            with self.assertRaises(ValueError):
                memory.leads(self.root, slug, ["SOC"], "2026-01-01", "2026-12-31")
        for dates in (("2026-12-21", "2026-01-01"), ("", "2026-11-01"), ("2026-05-01", "bad")):
            with self.assertRaises(ValueError):
                memory.leads(self.root, "old", ["SOC"], *dates)
        self.meta.with_name("citations.csv").symlink_to(self.watch)
        with self.assertRaises(ValueError):
            memory.leads(self.root, "old", ["SOC"], "2026-01-01", "2026-12-21")
