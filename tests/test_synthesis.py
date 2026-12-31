"""Cross-domain regression cases. All organizations, measurements and studies are synthetic."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests import requires_chromium
from tests.test_analysis_review import plan, result
from tests.test_report_visuals import render
from tests.test_research_quality import recorded_chapter
from tools import (analysis_review, independent_review, inquiry,
                   semantic_review, synthesis, workflow_policy as wf)
from tools.scaffold import scaffold

MATRIX = """**证据矩阵** 三项研究对两种解释的支持程度[1]

|研究|流程变更|样本差异|
|---|---|---|
|随机对照|支持|不符|
|访谈|来源自述|无法区分|
|横断面调查|存在分歧|证据不足|
"""

DECISION = """只有通过校准、盲测复核与稳定性测试后才可投用。

**决策图** 实验室投用次序[1]

|判断条件|满足时|不满足时|
|---|---|---|
|采样完成|继续|补采样本|
|通过校准与稳定性测试|投用|送检|
"""


def report():
    return {"errors": [], "warnings": [], "follow_up": []}


def study(intent="describe"):
    link = {"parts": ["ch01/Q1"], "intent": intent, "visual": "text"}
    if intent == "evaluate":
        link["outcome"] = "单位能耗"
    return {"synthesis_review": True, "semantic_review": True, "cross_source_review": True,
            "questions": ["新设备的单位能耗如何？"], "p0_questions": {"ch01": ["Q1"]},
            "p0_question_text": {"ch01/Q1": "样机能耗多大？"}, "question_map": {"M1": link}}


class OriginalQuestions(unittest.TestCase):
    body = ("# 综合摘要\n\n### 新设备的单位能耗如何？\n\n新设备的单位能耗下降。"
            "\n\n本次仅覆盖夏季。冬季负载尚未核实。\n\n# 第 1 章 测试\n\n仅是正文，未入摘要。\n\n")

    def setUp(self):
        self.brief = study()
        self.questions = {"ch01/Q1": {"question": "样机能耗多大？", "status": "answered",
                                       "sources": [{"excerpt": "同负载的对照机组单位能耗更高。"}]}}

    def filled(self):
        form = {}
        synthesis.prepare(form, self.brief, self.questions, self.body)
        form["originals"]["M1"].update(status="answered", answer="新设备的单位能耗下降",
            limit="本次仅覆盖夏季", assessment="测试负载和控制组可比", visual_reason="只有单项观测")
        return form

    def check(self, form):
        output = report()
        synthesis.validate(form, self.brief, self.questions, self.body, output)
        return output

    def test_kickoff_captures_originals_and_refuses_scope_reduction(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "test"
            scaffold(root, False, allowed_parent=root.parent)
            path = root / "sources/delivery_brief.json"
            brief = json.loads(path.read_text())
            conf = wf.load_config()
            state = wf.initial_state("execution", conf)
            with self.assertRaisesRegex(ValueError, "questions"):
                wf.advance_state(state, conf, root=root)
            brief.update(self.brief)
            brief["question_understanding"]["M1"] = {
                "intent": "describe", "reading": "核实新设备的单位能耗", "purpose": "核对单位产出的用电量",
                "terms": {}, "near_miss": "工厂总用电量是否下降？",
                "focus": {"单位能耗": {"proxies": ["总用电量"]}}}
            path.write_text(json.dumps(brief))
            state, _ = wf.advance_state(state, conf, root=root)
            for changed in (dict(brief, questions=["样机型号？"]), {}, dict(brief, synthesis_review=False)):
                with self.assertRaises(ValueError):
                    synthesis.plan(changed, state)

    def test_replan_can_extend_but_cannot_rename_or_drop_a_part(self):
        original = synthesis.plan(self.brief)
        state = {"outline_synthesis": original}
        extended = deepcopy(self.brief)
        extended["p0_questions"]["ch01"].append("Q2")
        extended["p0_question_text"]["ch01/Q2"] = "冬季负载如何？"
        with self.assertRaisesRegex(ValueError, "未关联"):
            synthesis.plan(extended, state, extending=True)
        extended["question_map"]["M1"]["parts"].append("ch01/Q2")
        self.assertTrue(synthesis.plan(extended, state, extending=True))
        with self.assertRaisesRegex(ValueError, "replan"):
            synthesis.plan(extended, state)
        extended["p0_question_text"]["ch01/Q1"] = "安装日期？"
        with self.assertRaisesRegex(ValueError, "题目"):
            synthesis.plan(extended, state, extending=True)

    def test_same_identifier_does_not_allow_a_different_question(self):
        self.questions["ch01/Q1"]["question"] = "样机在哪制造？"
        with self.assertRaisesRegex(ValueError, "原文"):
            self.filled()

    def test_do_not_hide_limit_in_chapter_footnote_or_code(self):
        self.body = self.body.replace("本次仅覆盖夏季。", "<!-- 本次仅覆盖夏季。-->\n\n")
        for value in ("本次仅覆盖夏季", "仅是正文", "新设备的单位能耗下降"):
            form = self.filled()
            form["originals"]["M1"]["limit"] = value
            with self.assertRaisesRegex(ValueError, "限制"):
                self.check(form)

    def test_unanswered_part_downgrades_whole_but_does_not_block_honest_work(self):
        self.questions["ch01/Q1"]["status"] = "partial"
        form = self.filled()
        with self.assertRaisesRegex(ValueError, "缺口"):
            self.check(form)
        form["originals"]["M1"]["status"] = "partial"
        self.assertEqual(self.check(form)["originals"]["M1"]["status"], "partial")
        form["originals"]["M1"]["status"] = "rework"
        self.assertEqual(self.check(form)["follow_up"][0]["question"], "M1")

    def test_fully_answered_parts_can_leave_original_open(self):
        form = self.filled()
        form["originals"]["M1"]["status"] = "unresolved"
        self.assertEqual(self.check(form)["originals"]["M1"]["status"], "unresolved")

    def test_effect_requires_comparison_and_target_even_without_hypotheses(self):
        self.brief = study("evaluate")
        form = self.filled()
        with self.assertRaisesRegex(ValueError, "对照"):
            self.check(form)
        row = form["originals"]["M1"]
        row["contrast"] = "同负载的对照机组"
        self.assertFalse(self.check(form)["errors"])
        row["answer"] = "冬季负载尚未核实"
        with self.assertRaisesRegex(ValueError, "结果"):
            self.check(form)

    def test_baseline_filter_applies_only_to_registered_question(self):
        self.brief["question_map"]["M1"]["background_organizations"] = ["研究院"]
        excluded = {"M1": {"ch01/Q1": [0]}}
        form = {"items": {"ch01/Q1": {"source_index": 0}}}
        synthesis.prepare(form, self.brief, self.questions, self.body, excluded)
        form["originals"]["M1"].update(status="answered", answer="新设备的单位能耗下降",
            limit="本次仅覆盖夏季", assessment="根据项目报告", visual_reason="单个结果")
        with self.assertRaisesRegex(ValueError, "背景"):
            synthesis.validate(form, self.brief, self.questions, self.body, report(), excluded)

    def test_visual_choice_and_missing_figure(self):
        self.brief["question_map"]["M1"]["visual"] = "两项实验的样本口径"
        self.body += MATRIX
        form = self.filled()
        self.assertTrue(self.check(form)["warnings"])
        form["originals"]["M1"]["visuals"] = ["V2"]
        with self.assertRaisesRegex(ValueError, "图号"):
            self.check(form)
        form["originals"]["M1"]["visuals"] = ["V1"]
        self.assertEqual(self.check(form)["visuals"]["count"], 1)

    def test_decision_gate_must_be_in_prose_and_condition_not_exit(self):
        self.body += DECISION
        form = self.filled()
        check = form["decision_checks"]["V1"]
        self.assertEqual(check["signals"][0]["term"], "盲测复核")
        check.update(conditions=["通过校准", "盲测复核", "稳定性测试"], assessment="核实退出条件与盲测复核",
                     passage="只有通过校准、盲测复核与稳定性测试后才可投用")
        with self.assertRaisesRegex(ValueError, "盲测复核"):
            self.check(form)
        self.body = self.body.replace("|通过校准与", "|通过校准、盲测复核与")
        updated = self.filled()
        updated["decision_checks"]["V1"].update(check, signals=[])
        self.assertEqual(self.check(updated)["visuals"]["decisions_checked"], 1)
        updated["decision_checks"]["V1"]["passage"] = "通过校准、盲测复核与稳定性测试后须送检"
        with self.assertRaisesRegex(ValueError, "图外"):
            self.check(updated)

    def test_forecast_exposes_assumptions_and_revision_trigger(self):
        self.brief = study("forecast")
        self.body = self.body.replace("新设备的单位能耗下降。", "新设备的单位能耗预计下降。假设冬季负载不变。若严寒天气延长则重估。")
        form = self.filled()
        row = form["originals"]["M1"]
        row.update(status="inferred", answer="单位能耗预计下降")
        with self.assertRaisesRegex(ValueError, "预测"):
            self.check(form)
        row.update(assumption="假设冬季负载不变", change_if="若严寒天气延长则重估")
        counts = self.check(form)["original_summary"]
        self.assertEqual((counts["inferred"], counts["answered"]), (1, 0))

    def test_design_can_be_recommended_without_asserting_a_measured_effect(self):
        self.brief = study("design")
        self.body = self.body.replace("新设备的单位能耗如何？", "怎样选择日志存储方案？").replace(
            "新设备的单位能耗下降。", "建议冷数据分层存储。").replace(
            "本次仅覆盖夏季。冬季负载尚未核实。", "故障恢复耗时仍需演练。")
        self.brief.update(questions=["怎样选择日志存储方案？"], p0_question_text={"ch01/Q1": "恢复耗时多长？"})
        self.questions["ch01/Q1"].update(status="unanswered", question="恢复耗时多长？")
        form = self.filled()
        form["originals"]["M1"].update(status="proposed", answer="建议冷数据分层存储",
                                       limit="故障恢复耗时仍需演练", assessment="性能结论须等故障演练")
        self.assertEqual(self.check(form)["original_summary"]["proposed"], 1)

    def test_review_questions_vary_with_research_intent(self):
        probes = set()
        for purpose in synthesis.INTENTS:
            b = study(purpose)
            synthesis.plan(b)
            data = synthesis.suggestions(b, [], self.body)
            probes.add(data["questions"]["M1"]["probe"])
        self.assertEqual(len(probes), 7)

    def test_interleaved_questions_cannot_borrow_another_summary(self):
        self.brief["questions"].append("是否有统计偏差？")
        self.brief["question_map"]["M2"] = {"intent": "explore", "parts": ["ch01/Q1"], "visual": "text"}
        self.body = self.body.replace("# 第 1 章", "### 是否有统计偏差？\n\n误差无法估计。\n\n# 第 1 章")
        form = self.filled()
        first, second = form["originals"].values()
        second.update({k: v for k, v in first.items() if k != "context"})
        with self.assertRaisesRegex(ValueError, "M2"):
            self.check(form)


class Roles(unittest.TestCase):
    def setUp(self):
        self.data = [recorded_chapter(), recorded_chapter()]
        self.data[1]["chapter_id"] = "ch02"
        self.refs = [{"id": "1", "url": "https://one.example/a", "tier": "A"},
                     {"id": "2", "url": "https://two.example/b", "tier": "B"}]
        self.plan, self.rows = plan(), result()
        self.task = self.plan["D1"]
        self.task.update(intent="compare")
        self.row = self.rows["D1"]
        self.row.update(boundary="样本仅限首批合同。")
        for obs in self.row["observations"]:
            obs.update(kind="fact", role="direct")

    def run_review(self):
        return analysis_review.evaluate(self.plan, self.rows, self.data, self.refs,
                                        require_kind=True, cross_source=True)["D1"]

    def test_background_and_proxy_cannot_decide_or_pad_independence(self):
        for role in ("background", "proxy", "analogy"):
            obs = self.row["observations"][1]
            obs.update(role=role, effects={"H1": "-", "H2": "+"})
            with self.assertRaisesRegex(ValueError, "不能参与"):
                self.run_review()
            obs["effects"] = {"H1": "?", "H2": "?"}
            with self.assertRaisesRegex(ValueError, "一章|独立来源"):
                self.run_review()
        self.row.update(preferred=None, gap="缺少续签对照")
        entry = self.run_review()
        self.assertEqual(entry["independent_groups"], 1)
        self.assertEqual(semantic_review.decisions({"D1": entry})["D1"]["observations"], ["D1/1"])

    def test_decision_inherits_exclusions_without_touching_the_outline(self):
        brief = study("compare")
        brief["question_map"]["M1"]["background_organizations"] = ["乙"]
        brief["analysis_plan"] = self.plan
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "data").mkdir()
            (path / analysis_review.REVIEW_PATH).write_text(json.dumps(self.rows))
            with self.assertRaisesRegex(ValueError, "背景"):
                analysis_review.load(path, brief, self.data, self.refs)
        self.assertNotIn("background_organizations", self.task)
        brief["question_map"]["M1"].update(intent="evaluate", outcome="单价")
        with self.assertRaisesRegex(ValueError, "降低"):
            synthesis.plan(brief)

    def test_background_source_cannot_return_as_mirror(self):
        self.task["background_organizations"] = ["乙中心"]
        self.data[0]["sources"][1]["organization"] = "乙中心实验室"
        self.data[1]["sources"][1].update(url="https://mirror.example/b", organization="转载媒体",
                                           independence_group="另一组", origin_url="https://two.example/b")
        self.refs[1]["url"] = "https://mirror.example/b"
        with self.assertRaisesRegex(ValueError, "同源"):
            self.run_review()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "data"
            path.mkdir()
            (path / "chapter_meta.json").write_text(json.dumps(self.data))
            (path / "citations.csv").write_text("id,url\n2,https://mirror.example/b\n")
            b = study()
            b["question_map"]["M1"]["background_organizations"] = ["乙中心"]
            indexes = independent_review._background_indexes(path.parent, b,
                {"ch01/Q1": {"sources": [{"source_id": "S1"}, {"source_id": "S2"}]}})
            self.assertEqual(indexes, {"M1": {"ch01/Q1": [1]}})

    def test_observed_practice_cannot_establish_outcome(self):
        self.task.update(intent="evaluate", outcome="单价")
        with self.assertRaisesRegex(ValueError, "效果"):
            self.run_review()
        for i, obs in enumerate(self.row["observations"]):
            obs.update(role="comparison", contrast="与对照组相比")
            self.data[i]["data_points"][i]["provenance"][0]["excerpt"] = "与对照组相比，单价出现差异。"
        self.assertEqual(self.run_review()["preferred"], "H2")
        self.row["observations"][0]["contrast"] = "摘录里没有这句话"
        with self.assertRaisesRegex(ValueError, "同一来源"):
            self.run_review()

    def test_removal_test_is_read_only_and_names_missing_support(self):
        before = deepcopy(self.rows)
        brief = {"analysis_plan": self.plan, "cross_source_review": True}
        changed = inquiry.removal_test(brief, self.rows, self.data, self.refs, ["乙"])["D1"]
        self.assertEqual((changed["status"], changed["removed"]), ("recheck", [2]))
        self.assertEqual(before, self.rows)
        unchanged = inquiry.removal_test(brief, self.rows, self.data, self.refs, ["其他"])["D1"]
        self.assertEqual(unchanged["status"], "unchanged")

    def test_review_limit_must_reach_reader(self):
        entry = self.run_review()
        text = analysis_review.render(entry)
        self.assertIn("**判断边界** 样本仅限首批合同。", text)
        ctx = semantic_review.decisions({"D1": entry})
        records = {"D1/1": {"text": "试点单价下降"}, "D1/2": {"text": "续签单价回升"}}
        row = {"context": ctx["D1"], "verdict": "bounded", "basis": list(records),
               "reason": "同一产品前后比较", "limit": "合同金额另有口径变化"}
        out = report()
        semantic_review.validate({"decisions": {"D1": row}}, records, ctx, [], out, bool)
        self.assertTrue(out["follow_up"])
        row["limit"] = entry["boundary"]
        out = report()
        semantic_review.validate({"decisions": {"D1": row}}, records, ctx, [], out, bool)
        self.assertFalse(out["errors"])
        self.assertTrue(analysis_review.verify_visible({"D1": entry}, text.replace(entry["boundary"], "")))

    def test_matrix_uses_the_frozen_effects_not_author_votes(self):
        self.row["matrix"] = {"title": "续签区分两种解释", "columns": {"H2": "折扣", "H1": "规模"},
                              "rows": ["首批价格", "续签价格"]}
        raw = analysis_review.render(self.run_review())
        self.assertIn("|观察依据|规模|折扣|", raw)
        self.assertIn("|续签价格|不符|支持|", raw)
        self.assertIn('data-state="negative"', render(raw, ("1", "2")))
        self.row["matrix"]["rows"].pop()
        with self.assertRaisesRegex(ValueError, "对应"):
            self.run_review()


class EvidenceGraphics(unittest.TestCase):
    def test_matrix_preserves_labels_without_fabricating_scores(self):
        html = render(MATRIX)
        self.assertIn('data-visual="matrix"', html)
        self.assertIn('scope="row">随机对照', html)
        self.assertIn("查看原表", html)
        for s in [MATRIX.replace("无法区分", "99%"), MATRIX.replace("访谈", "随机对照"),
                  MATRIX.replace("[1]", "[9]")]:
            with self.assertRaises(ValueError):
                render(s)

    def test_inventory_skips_tables_examples_and_appendices(self):
        md = "# 第 1 章 历史\n\n" + MATRIX + "\n~~~\n" + MATRIX + "~~~\n\n## 参考文献\n\n" + MATRIX
        self.assertEqual(len(synthesis.inventory(md)["charts"]), 1)
        self.assertEqual(synthesis.inventory(md)["sections"]["ch01"]["charts"], ["V1"])

    def _render_document(self):
        from tools import delivery, render_html
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "report").mkdir()
        (root / "data").mkdir()
        (root / "data/citations.csv").write_text("id,url,title\n1,https://one.example/study,模拟研究\n")
        md = root / "report/research_report.md"
        html = md.with_suffix(".html")
        md.write_text("---\ntitle: 模拟综述\nvisuals: true\n---\n\n# 第 1 章 对照\n\n" + MATRIX)
        render_html.render(md, html, root, render_html.TEMPLATE_DIR / "report.html.j2")
        self.assertFalse(delivery.html_errors(md, root))
        return html

    def test_full_reader_embeds_styles_and_detects_misleading_color_change(self):
        from tools.delivery import html_errors
        html = self._render_document()
        text = html.read_text()
        self.assertIn(".viz-plot .evidence-map", text)
        self.assertNotIn('aria-label="数据表"><table class="evidence-map"', text)
        html.write_text(text.replace('data-state="negative"', 'data-state="positive"', 1))
        self.assertTrue(html_errors(html.with_suffix(".md"), html.parent.parent))

    @requires_chromium
    def test_matrix_is_readable_on_small_and_large_screens(self):
        from playwright.sync_api import sync_playwright
        from tools.browser_runtime import launch_chromium
        markup = self._render_document().read_text()
        with sync_playwright() as pw:
            browser = launch_chromium(pw)
            try:
                page = browser.new_page()
                page.set_content(markup)
                page.wait_for_selector("body.ready")
                for width in (375, 1200):
                    page.set_viewport_size({"width": width, "height": 880})
                    self.assertTrue(page.locator(".evidence-map").is_visible())
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
                    self.assertEqual(page.locator(".evidence-map td").count(), 6)
                    self.assertTrue(page.locator(".viz-plot").evaluate("el => el.scrollWidth <= el.clientWidth"))
            finally:
                browser.close()
