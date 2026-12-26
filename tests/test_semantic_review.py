"""Paired positive and negative controls for source-to-claim review."""
from contextlib import redirect_stdout
import io
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.test_analysis_review import plan, result
from tests.test_research_quality import recorded_chapter
from tools import independent_review as review
from tools import semantic_review as semantic
from tools.qc import Report, check_research_quality


class Signals(unittest.TestCase):
    def test_demo_uses_no_project_or_saved_answers(self):
        output = io.StringIO()
        with redirect_stdout(output), patch("sys.argv", ["review", "--demo"]), patch.object(
                review, "_snapshot", side_effect=AssertionError("must be offline")):
            self.assertEqual(review.main(), 0)
        self.assertIn("模拟", output.getvalue())
        self.assertIn("工时与人数", output.getvalue())
        self.assertIn("未触发", output.getvalue())

    def test_same_number_different_meaning(self):
        pairs = [
            ("高峰坐席可以减少 10%", "人工工时减少了 10%。", "metric"),
            ("人员可以减少 10%", "Total work hours fell 10 percent.", "metric"),
            ("净利润增长 10%", "营业收入增长 10%", "financial_metric"),
            ("处理时间增长 10%", "处理时间缩短了 10%。", "direction"),
            ("因此可以裁减10%的员工", "处理总工时下降10%。", "metric"),
            ("减少10%的当班人员", "工时节省10%。", "metric"),
            ("利润提高10%", "销售收入上升10%", "financial_metric"),
            ("份额增长10%", "份额未增长10%", "polarity"),
            ("试点是增长的原因", "设备投用后，客户数量增长", "causality"),
            ("续签率下降 10%", "Renewal rate rose 10 percent", "direction"),
            ("已通过审核", "尚未通过审核", "polarity"),
            ("通过审核", "未通过审核", "polarity"),
            ("试点直接导致成本降低", "试点和成本降低存在相关性", "causality"),
            ("适用于所有地区", "仅在单个地区试点", "population"),
        ]
        for statement, excerpt, code in pairs:
            with self.subTest(statement=statement):
                figure = "10%" if "%" in statement else None
                self.assertIn(code, semantic.signals(statement, excerpt, figure))

    def test_total_and_per_unit_are_different_denominators(self):
        for left, right in [
            ("每位客户的平均收入提高 6%", "客户总收入提高 6%"),
            ("总收入增加 6%", "Revenue per customer increased 6 percent"),
            ("户均费用降低 6%", "合计费用降低 6%"),
            ("单笔工时降低 6%", "总工时降低 6%"),
            ("平均成本降低 6%", "Total costs fell 6 percent"),
        ]:
            with self.subTest(left=left):
                self.assertIn("aggregation", semantic.signals(left, right, "6%"))
        for left, right in [
            ("总营收增长 6%", "Total revenue rose 6 percent"),
            ("人均收入增长 6%", "平均收入增长 6%"),
            ("总工时降幅为 6%", "总工时减少6%，每笔工时降低3%"),
            ("不能据此推算户均费用降低 6%", "合计费用降低 6%"),
            ("客户总数增长 6%", "平均订单金额增加 6%"),
        ]:
            self.assertNotIn("aggregation", semantic.signals(left, right, "6%"))

    def test_named_subject_change_is_a_prompt_not_an_alias_verdict(self):
        for a, b in [("乙公司", "甲公司"), ("星云集团", "飞鸟集团"),
                     ("Nova Inc.", "Acme Inc."), ("远山银行", "远海银行")]:
            with self.subTest(a=a):
                self.assertIn("entity", semantic.signals(a + "续签率增长12%", b + "续签率增长12%", "12%"))
        for left, right in [
            ("山海集团营收增长12%", "山海集团营业收入提高12%"),
            ("该公司营收增长12%", "青山公司收入提高12%"),
            ("北辰公司续签率增长12%", "南方公司增长9%，北辰公司续签率增长12%"),
            ("续签率增长12%", "青山公司续签率增长12%"),
        ]:
            self.assertNotIn("entity", semantic.signals(left, right, "12%"))

    def test_conditional_claims_require_context_even_without_a_number(self):
        for clause, excerpt, code, supported in [
            ("未披露夜间值班时长", "45% of teams check each response", "absence",
             "Shift hours were not disclosed."),
            ("实验未纳入线上系统", "The pilot measured latency", "exclusion",
             "The pilot excluded production systems."),
            ("建议回放企业自己的历史工单", "Accuracy exceeded the threshold", "method",
             "Replay your own historical tickets before adoption."),
            ("仅统计已部署的客户", "respondents reported delays", "population",
             "Only customers who deployed were counted."),
        ]:
            with self.subTest(clause=clause):
                self.assertIn(code, semantic.signals(clause, excerpt))
                self.assertNotIn(code, semantic.signals(clause, supported))

    def test_do_not_flag_limits_negations_or_unrelated_figures(self):
        for clause, excerpt, figure in [
            ("暂时不能据此削减高峰坐席", "人工工时减少10%", None),
            ("工时减少10%", "人员增加20%，工时下降10%。", "10%"),
            ("不能证明试点导致效率提高", "试点后效率有所改善", None),
            ("保持原有排班人数", "工时减少10%", None),
            ("先补齐人数统计", "单笔工时下降10%", None),
            ("建议调查高峰坐席数量", "工时节省10%", None),
            ("尚无证据表明需要减员", "试点工时下降10%", None),
            ("高峰坐席不变", "试点工时下降10%", None),
            ("仅限试点", "仅限试点", None),
            ("覆盖率达到90%", "coverage at or above 90 percent", "90%"),
            ("所有受访者均符合条件", "All respondents were eligible", None),
            ("尚未通过审核", "未通过审核", None),
        ]:
            with self.subTest(clause=clause):
                self.assertFalse(semantic.signals(clause, excerpt, figure))


class SemanticWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.brief = {"review_policy": "standard", "evidence_policy": "per_claim",
                      "semantic_review": True}
        self.chapters = [recorded_chapter(), recorded_chapter()]
        self.chapters[1]["chapter_id"] = "ch02"
        self.q = self.chapters[0]["research_questions"][0]
        self.q.update(priority="P0", answer="高峰坐席可减少 10%")
        self.pins = self.chapters[0]["data_points"][0]["provenance"]
        self.pins[0]["excerpt"] = "人工工时减少 10%。"
        self.file = self.root / review.FILE
        for name in review.INPUTS:
            if name != "data/analysis_review.json":
                path = self.root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text("{}")
        (self.root / "data/citations.csv").write_text(
            "id,tier,url\n11,A,https://one.example/a\n22,B,https://two.example/b\n")

    def prepare(self):
        (self.root / "sources/delivery_brief.json").write_text(json.dumps(self.brief))
        (self.root / "data/chapter_meta.json").write_text(json.dumps(self.chapters))
        form = review.prepare(self.root)
        form.update(mode="self", author="甲", reviewer="甲")
        form["items"]["ch01/Q1"].update(source_index=0, basis="original", reason="核对原始记录",
            verdict="supported", alternative="可能是案件数量减少", change_if="高峰期出现积压")
        for row in form["support"].values():
            for check in row["checks"]:
                check.update(source_index=0, basis="original", scope="试点团队", reason="对照班次记录",
                             verdict="supported")
        return form

    def check(self, form):
        self.file.write_text(json.dumps(form))
        return review.evaluate(self.root, self.brief, {}, "标准")

    def test_read_only_scan_and_strict_delivery_share_the_same_warning(self):
        self.chapters = self.chapters[:1]
        form = self.prepare()
        previous = self.file.read_bytes()
        out = io.StringIO()
        with redirect_stdout(out), patch("sys.argv", ["review", "--root", str(self.root), "--scan"]):
            self.assertEqual(review.main(), 0)
        data = json.loads(out.getvalue())
        self.assertFalse(data["missing_numbers"])
        self.assertEqual(data["semantic_flags"][0]["code"], "metric")
        self.assertEqual(self.file.read_bytes(), previous)
        self.file.write_text(json.dumps(form))
        report = Report()
        check_research_quality(report, self.root, True, md_text=self.q["answer"])
        card = json.loads((self.root / "data/quality_scorecard.json").read_text())
        self.assertEqual(card["review"]["semantic_flags"], data["semantic_flags"])
        self.assertTrue(any("工时" in text for text in report.errors))

    def test_cannot_silence_a_metric_conflict_and_no_borrowing(self):
        self.pins.append(dict(self.pins[0], locator="表二", excerpt="高峰坐席可减少 10%。"))
        form = self.prepare()
        check = form["support"]["ch01/Q1"]["checks"][0]
        check["qualification"] = {"quote": self.pins[0]["excerpt"], "explanation": "数字相同"}
        result = self.check(form)
        self.assertTrue(result["errors"])
        self.assertIn("工时", result["follow_up"][0]["reason"])
        self.assertEqual(result["follow_up"][0]["question"], "ch01/Q1#1")
        check["source_index"] = 1
        self.assertFalse(self.check(form)["errors"])

    def test_correct_arithmetic_does_not_prove_staff_savings(self):
        self.pins[0]["excerpt"] = "总工时由 100 人时降至 90 人时"
        form = self.prepare()
        check = form["support"]["ch01/Q1"]["checks"][0]
        check["calculation"] = {"operation": "decrease", "base": "100 人时", "value": "90 人时"}
        self.assertIn("工时", self.check(form)["follow_up"][0]["reason"])

    def test_conflict_remains_visible_while_another_figure_is_missing(self):
        self.q["answer"] += "，预算减少 15%。"
        form = self.prepare()
        form["semantic_flags"] = []
        card = self.check(form)
        self.assertEqual({r["question"] for r in card["follow_up"]}, {"ch01/Q1#1", "ch01/Q1#2"})
        self.assertEqual(card["semantic_flags"][0]["code"], "metric")

    def test_calculation_operation_matches_claim_direction(self):
        self.q["answer"] = "总工时减少 10%"
        self.pins[0]["excerpt"] = "基期 100 人时，报告期 110 人时。"
        form = self.prepare()
        check = form["support"]["ch01/Q1"]["checks"][0]
        check["calculation"] = {"operation": "increase", "base": "100 人时", "value": "110 人时"}
        self.assertIn("增减方向", self.check(form)["follow_up"][0]["reason"])

    def test_scope_prompt_needs_actual_passage_and_explanation(self):
        self.q["answer"] = "测试未包含线上系统"
        self.pins[0]["excerpt"] = "测试对象限定为模拟环境。"
        form = self.prepare()
        item = form["support"]["ch01/Q1"]["checks"][0]
        self.assertIn("qualification", item)
        self.assertTrue(self.check(form)["errors"])
        item["qualification"] = {"quote": "其他来源的文字", "explanation": "只测模拟环境"}
        self.assertTrue(self.check(form)["errors"])
        item["qualification"]["quote"] = "测试"
        self.assertTrue(self.check(form)["errors"])
        item["qualification"]["quote"] = "测试对象限定为模拟环境"
        self.assertFalse(self.check(form)["errors"])
        item["verdict"] = "needs_research"
        self.assertTrue(self.check(form)["follow_up"])

    def test_company_name_requires_review_and_total_cannot_pass_as_average(self):
        self.pins[0]["excerpt"] = "北辰公司总收入增长 10%。"
        self.q["answer"] = "南巷公司总收入增长 10%"
        form = self.prepare()
        result = self.check(form)
        self.assertTrue(result["errors"])
        self.assertEqual(result["semantic_flags"][0]["level"], "check")
        self.file.unlink()
        self.q["answer"] = "北辰公司每位客户平均收入增长 10%"
        form = self.prepare()
        result = self.check(form)
        self.assertTrue(result["errors"])
        self.assertIn("总量", result["follow_up"][0]["reason"])

    def test_action_requires_bound_observations_and_limits(self):
        self.q["answer"] = "人工工时减少 10%"
        self.brief["analysis_plan"] = plan()
        rows = result()
        first, last = rows["D1"]["observations"]
        first.update(kind="fact", finding="人工工时减少 10%。")
        last.update(kind="fact", finding="试点期间工单数量不变。")
        self.chapters[1]["data_points"][1]["provenance"][0]["excerpt"] = last["finding"]
        rows["D1"].update(judgment="总工时下降。", action="建议减少高峰坐席。")
        path = self.root / "data/analysis_review.json"
        path.write_text(json.dumps(rows))
        form = self.prepare()
        decision = form["decisions"]["D1"]
        decision.update(basis=["D1/1"], reason="工时已减少", limit="工单数不变", verdict="bounded")
        result_card = self.check(form)
        self.assertTrue(result_card["errors"])
        self.assertEqual(result_card["follow_up"][0]["question"], "D1/action")
        self.file.unlink()
        rows["D1"]["action"] = "暂不减少高峰坐席，先核查等待时间。"
        path.write_text(json.dumps(rows))
        form = self.prepare()
        form["decisions"]["D1"].update(basis=["D1/1"], reason="工时只说明总投入", limit="尚缺分时数据", verdict="bounded")
        self.assertFalse(self.check(form)["errors"])
        for field, bad in [("basis", ["D2/1"]), ("basis", []), ("limit", ""), ("verdict", "needs_research")]:
            altered = deepcopy(form)
            altered["decisions"]["D1"][field] = bad
            self.assertTrue(self.check(altered)["errors"])
        form["decisions"]["D1"]["context"]["action"] = "改写动作"
        self.assertTrue(self.check(form)["errors"])

    def test_decision_does_not_borrow_a_different_measure_from_another_observation(self):
        records = {"D1/1": {"text": "工时降低10%"}, "D1/2": {"text": "排班人数下降5%"}}
        ctx = {"D1": {"judgment": "高峰坐席减少10%。", "action": "维持原有排班。",
                      "observations": list(records)}}
        for row in records.values():
            row.update(units=[], sources=[])
        flags = semantic.scan(records, ctx)
        self.assertEqual([(f["key"], f["code"]) for f in flags], [("D1/judgment", "metric")])

    def test_legacy_and_policy_lock(self):
        del self.brief["semantic_review"]
        form = self.prepare()
        self.assertNotIn("decisions", form)
        self.assertFalse(self.check(form)["errors"])
        self.assertTrue(review.evaluate(self.root, self.brief, {"outline_semantic_review": True}, "快速")["errors"])
        for value in [1, False, "off", None]:
            with self.assertRaises(ValueError):
                review.semantic_policy(dict(self.brief, semantic_review=value))
