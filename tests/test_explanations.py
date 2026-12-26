"""Exercise evidence-bound explanations from the outline through the reader's report."""
import unittest
from copy import deepcopy

from tests.test_analysis_review import plan, result
from tests.test_research_quality import recorded_chapter
from tools import analysis_review as review
from tools.compare_analysis import difference


class ExplanationTests(unittest.TestCase):
    def setUp(self):
        self.plan = plan()
        self.plan["D1"]["focus"] = "root_cause"
        self.results = result()
        self.row = self.results["D1"]
        self.row["verification"] = "比较同量同期限的有折扣和无折扣报价。"
        self.chapters = [recorded_chapter(), recorded_chapter()]
        self.chapters[1]["chapter_id"] = "ch02"
        self.refs = [{"id": "11", "tier": "A", "url": "https://one.example/a"},
                     {"id": "22", "tier": "B", "url": "https://two.example/b"}]
        first, last = self.row["observations"]
        first.update(stage="trigger", method="trace", finding="首期合同含限时折扣。")
        last.update(stage="outcome", method="sequence")
        process = dict(first, chapter="ch02", finding="续签时结算单不再扣除折扣。",
                       stage="process", method="comparison", effects={"H1": "-", "H2": "+"})
        self.row["observations"].append(process)
        self.process = process

    def evaluate(self):
        return review.evaluate(self.plan, self.results, self.chapters, self.refs)

    def pending(self):
        self.row.update(preferred=None, gap="缺少续签日的价格明细。", judgment="现有材料不能区分两种解释。")

    def test_prints_each_observation_once_in_order(self):
        entries = self.evaluate()
        text = review.render(entries["D1"])
        self.assertLess(text.index("含限时折扣"), text.index("不再扣除折扣"))
        self.assertLess(text.index("不再扣除折扣"), text.index("续签时单价回升"))
        self.assertIn("不再扣除折扣。[11]", text)
        self.assertIn(self.row["verification"], text)
        self.assertNotIn("H2", text)
        self.assertEqual(text.count("不再扣除折扣"), 1)
        self.assertFalse(review.verify_visible(entries, text))
        self.assertTrue(review.verify_visible(entries, text.replace("不再扣除折扣。", "扣除折扣。")))
        self.assertTrue(review.verify_visible(entries, text.replace("[11]", "[22]", 1)))
        self.assertTrue(review.verify_visible(entries, text.replace(self.row["verification"], "")))

    def test_sequence_or_self_report_cannot_determine_cause(self):
        for method in ["statement", "sequence", "assumption", None]:
            self.process["method"] = method
            with self.subTest(method=method), self.assertRaises(ValueError):
                self.evaluate()
        self.process.update(method="trace", effects={"H1": "+", "H2": "+"})
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_typed_statements_stay_attributed_and_cannot_replace_process_records(self):
        self.pending()
        self.process.update(kind="fact", method="statement")
        with self.assertRaisesRegex(ValueError, "单方自述"):
            self.evaluate()
        self.process.update(kind="reported")
        self.assertIn("【来源自述】", review.render(self.evaluate()["D1"]))
        self.process["method"] = "trace"
        with self.assertRaisesRegex(ValueError, "statement"):
            self.evaluate()

    def test_missing_stage_discloses_gap(self):
        self.row["observations"].pop()
        with self.assertRaises(ValueError):
            self.evaluate()
        self.pending()
        text = review.render(self.evaluate()["D1"])
        self.assertIn(self.row["gap"], text)
        self.assertIn("缺少过程证据", text)
        self.assertNotIn("已确认", text)
        self.row["judgment"] = "根因是折扣到期。"
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_verification_must_be_distinct_from_action_or_gap(self):
        self.pending()
        for value in (None, "", self.row["gap"], self.row["action"]):
            self.row["verification"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.evaluate()

    def test_checking_a_fact_does_not_establish_its_cause(self):
        self.pending()
        self.row["judgment"] = "已证实单价回升，尚不清楚根因是否为折扣到期。"
        self.assertIsNone(self.evaluate()["D1"]["preferred"])
        self.row["judgment"] = "单价回升。 已查明根因在于折扣到期。"
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_check_subquestions_and_metrics_together(self):
        self.plan["D1"].update(focus="mechanism", subquestions={"Q1": "首期如何计费？", "Q2": "续签时有哪些变化？"})
        self.row["checks"] = {qid: dict(mechanism="折扣减少单价。", alternative="采购数量不同。",
                                         test="固定采购量。") for qid in ["Q1", "Q2"]}
        for f in self.row["observations"]:
            f["addresses"] = ["Q1" if f["stage"] == "trigger" else "Q2"]
        self.process.update(finding="续签时取消 10% 折扣。", metric="10%", basis="按首期合同单价计算")
        text = review.render(self.evaluate()["D1"])
        self.assertIn("首期如何计费？", text)
        self.assertEqual(text.count("取消 10% 折扣。"), 1)
        self.assertIn("按首期合同单价计算", text)

    def test_frozen_focus_and_comparability(self):
        a = self.evaluate()["D1"]
        self.plan["D1"]["focus"] = "mechanism"
        b = self.evaluate()["D1"]
        self.assertNotEqual(review.digest(a), review.digest(b))
        with self.assertRaises(ValueError):
            difference(a, b)
        for mode in ["other", None]:
            self.plan["D1"]["focus"] = mode
            with self.assertRaises(ValueError):
                self.evaluate()
        del self.plan["D1"]["focus"]
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_no_preference_without_all_stages_and_strong_process_evidence(self):
        original = deepcopy(self.row["observations"])
        for stage in ("process", "outcome", "trigger"):
            self.row["observations"] = [f for f in original if f["stage"] != stage]
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                self.evaluate()
        self.row["observations"] = original
        self.refs[0]["tier"] = "C"
        with self.assertRaises(ValueError):
            self.evaluate()
