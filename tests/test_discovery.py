"""Decision coverage is separate from evidence quantity and disclosure."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests.test_research_quality import recorded_chapter
from tools import delivery, discovery, independent_review, merge, qc, render_html, terminology, workflow_policy

DEMO = Path(__file__).resolve().parents[1] / "examples/field-service"


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        shutil.copytree(DEMO, self.root)
        self.meta = self.root / "data/chapter_meta.json"
        self.chapter = json.loads(self.meta.read_text())[0]
        self.q = self.chapter["research_questions"][0]
        self.plan = self.q["decision_response"]
        self.brief = json.loads((self.root / "sources/delivery_brief.json").read_text())
        self.md = self.root / "report/research_report.md"
        with (self.root / "data/citations.csv").open() as src:
            self.refs = list(csv.DictReader(src))

    def scan(self):
        return discovery.inspect([self.chapter], self.refs)

    def test_no_disclosure_is_not_an_answer_to_who_decides(self):
        del self.q["decision_response"]
        self.q.update(status="answered", question="谁批准供应商名单？",
                      answer="按地区划分，审批人及进出标准在所查公开材料中均未见。")
        todo, = self.scan()["follow_up"]
        self.assertEqual(todo["priority"], "P0")
        self.assertEqual(todo["question"], "ch01/Q1")
        self.assertIn(discovery.ROUTES["field"], todo["routes"])
        self.q["question"] = "这些材料是否披露了审批人？"
        self.assertFalse(self.scan()["follow_up"])
        self.q["question"] = "审批人是否公开，谁批准退出？"
        self.assertTrue(self.scan()["follow_up"])
        self.q["question"] = "公开证据的边界在哪里，哪些环节不可见？"
        self.assertFalse(self.scan()["follow_up"])

    def test_missing_questions_are_not_treated_as_done(self):
        d = discovery.inspect([self.chapter], plan={"ch01": ["Q1", "Q2"]})
        self.assertEqual(d["follow_up"][0]["question"], "ch01/Q2")

    def test_distinct_routes_and_real_access_limits(self):
        log = self.chapter["search_log"]
        log[1]["query"] = log[0]["query"] + " "
        self.assertTrue(self.scan()["follow_up"])
        log[1].update(query="另一种说法", route="direct")
        self.assertTrue(self.scan()["follow_up"])
        self.plan["access_limit"] = "本次仅能阅读随项目提供的值班记录，无法访问派工系统。"
        self.assertFalse(self.scan()["follow_up"])
        self.assertNotIn(self.plan["access_limit"], self.scan()["blocks"]["ch01/Q1"])

    def test_unknown_can_be_useful_without_fake_evidence(self):
        self.q.update(answer="", status="unanswered", evidence_ids=[])
        self.assertTrue(self.scan()["follow_up"])
        del self.plan["benchmark"], self.plan["inference"], self.plan["capacity"]
        block = self.scan()["blocks"]["ch01/Q1"]
        self.assertIn("其他选择", block)
        self.assertNotIn("[1]", block)
        self.assertNotIn("研究推断", block)
        for field in discovery.ACTIONS:
            with self.subTest(field=field):
                old, self.plan[field] = self.plan[field], "待定"
                self.assertTrue(self.scan()["follow_up"])
                self.plan[field] = old
        self.plan["verify"] = self.plan["proposal"]
        self.assertTrue(self.scan()["follow_up"])

    def test_analogy_and_inference_are_bound_to_this_question(self):
        data = self.scan()
        self.assertIn("**其他机构的做法** " + self.plan["benchmark"]["text"] + "[2]", data["blocks"]["ch01/Q1"])
        self.plan["benchmark"]["source_id"] = "S1"
        self.assertTrue(self.scan()["follow_up"])
        self.plan["benchmark"]["source_id"] = "S2"
        self.q["evidence_ids"] = ["E1"]
        self.assertTrue(self.scan()["follow_up"])
        self.q["evidence_ids"].append("E2")
        self.refs.pop(1)
        self.assertTrue(self.scan()["follow_up"])

    def test_round_up_and_distinguish_scenario_from_measurement(self):
        model = self.plan["capacity"]
        self.assertEqual(self.scan()["signals"][0]["shortage"], 3)
        for n in (0, True, -2, 1.5):
            model["per_person"] = n
            self.assertTrue(self.scan()["follow_up"])
        model.update(per_person=6)
        self.assertIn("假设人数足够", self.scan()["blocks"]["ch01/Q1"])
        model.update(available=0)
        self.assertEqual(self.scan()["signals"][0]["shortage"], 6)

    def test_look_for_staffing_constraints_without_an_explicit_model(self):
        self.q.update(status="answered", answer="每名负责人最多管三个站点。")
        del self.q["decision_response"]
        self.assertEqual(self.scan()["signals"][0]["kind"], "capacity_check")
        self.assertFalse(self.scan()["follow_up"])

    def test_detect_different_values_but_do_not_mix_time_units_or_denominators(self):
        a, b = recorded_chapter(), recorded_chapter()
        b["chapter_id"] = "ch02"
        for p in b["data_points"]:
            p["value"] = "10.00"
        self.assertFalse(discovery.inspect([a, b])["signals"])
        b["data_points"][0]["value"] = 11
        signal, = discovery.inspect([a, b])["signals"]
        self.assertIn("ch02/E1", signal["evidence"])
        for k in ("unit", "definition", "region", "stat_time", "population_or_scope"):
            old, b["data_points"][0][k] = b["data_points"][0][k], "其他"
            self.assertFalse(discovery.inspect([a, b])["signals"])
            b["data_points"][0][k] = old

    def test_scan_does_not_create_unreviewed_artifacts(self):
        records = independent_review.scan(self.root, self.brief)
        self.assertEqual(records["ch01/Q1/benchmark"]["kind"], "reported")
        self.assertEqual(records["ch01/Q1/inference"]["sources"][0]["url"], self.refs[0]["url"])
        with self.assertRaises(FileNotFoundError):
            independent_review.prepare(self.root)
        self.assertFalse((self.root / independent_review.FILE).exists())

    def test_decision_response_in_real_merge_and_review(self):
        draft = self.root / "report/_draft_ch01_pilot.md"
        draft.with_suffix(".meta.json").write_text(json.dumps(self.chapter))
        draft.write_text("# 第 1 章 试点\n\n" + self.q["answer"] + "".join(
            f"[[SRC|模拟|机构|月报|资料|2026|{ref['url']}|2026|B]]" for ref in self.refs[:2]) +
            "\n\n<!-- decision:Q1 -->\n\n## 补充说明\n\n保留记录。")
        with patch("sys.argv", ["merge.py", str(self.root)]):
            self.assertEqual(merge.main(), 0)
        text = (self.root / "report/_assembled_report.md").read_text()
        self.assertIn(self.scan()["blocks"]["ch01/Q1"], text)
        self.assertNotIn("<!-- decision:", text)
        self.md.write_text(text)
        form = independent_review.prepare(self.root)
        form.update(mode="self", author="研究员", reviewer="研究员")
        item = form["items"]["ch01/Q1"]
        self.assertEqual(item["context"]["decision_response"], self.plan)
        item.update(verdict="limited", source_index=0, basis="original", reason="已核对月报",
                    alternative="排班尚有空闲", change_if="取得新的出勤表")
        for key, row in form["support"].items():
            verdict = {"inference": "inferred", "benchmark": "attributed"}.get(key.split("/")[-1], "limited")
            for check in row["checks"]:
                check.update(source_index=0, basis="original", verdict=verdict, scope="试点", reason="原始记录")
        (self.root / independent_review.FILE).write_text(json.dumps(form))
        result = independent_review.evaluate(self.root, self.brief, {}, "快速")
        self.assertFalse(result["errors"], result)
        for changed in (text.replace("还差 3 人", "还差 2 人"), text.replace("如何验证", "下一步"),
                        "```\n" + text + "\n```", "<!--\n" + text + "\n-->"):
            result = independent_review.evaluate(self.root, self.brief, {}, "快速", body=changed)
            self.assertTrue(any("决策说明" in e for e in result["errors"]))

    def test_policy_is_frozen_and_legacy_is_unchanged(self):
        cfg = workflow_policy.load_config()
        state = workflow_policy.initial_state("execution", cfg)
        state["phase"] = "outline"
        state, _ = workflow_policy.advance_state(state, cfg, root=self.root, confirmed=True)
        self.assertTrue(state["outline_discovery_review"])
        del self.brief["discovery_review"]
        self.assertIn("大纲", independent_review.evaluate(self.root, self.brief, state, "标准")["errors"][0])
        self.assertFalse(discovery.policy({}))
        with self.assertRaises(ValueError):
            discovery.policy(dict(self.brief, discovery_review=False))

    def test_unresolved_gap_reaches_scorecard_even_without_review(self):
        del self.q["decision_response"]
        self.meta.write_text(json.dumps([self.chapter]))
        rep = qc.Report()
        qc.check_research_quality(rep, self.root, True, self.md.read_text(), depth="标准")
        card = json.loads((self.root / "data/quality_scorecard.json").read_text())
        self.assertEqual(card["review"]["follow_up"][0]["question"], "ch01/Q1")
        self.assertTrue(any("decision_response" in e for e in rep.errors))

    def test_plain_language_advice_and_example_rendering(self):
        audit = terminology.check(self.root, [("sample.md", "建议暂缓扩围。")])
        self.assertTrue(any("推广" in note for note in audit.style))
        self.assertFalse(delivery.html_errors(self.md, self.root))
        out = self.root / "sample.html"
        render_html.render(self.md, out, self.root, render_html.TEMPLATE_DIR / "report.html.j2")
        self.assertEqual(out.read_bytes(), self.md.with_suffix(".html").read_bytes())
        self.assertIn('data-visual="bars"', out.read_text())
