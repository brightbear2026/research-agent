"""Interpretation must survive planning, drafting, and review across different topics."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.test_synthesis import study
from tools import editorial_review, independent_review, merge, question_alignment, synthesis


def example():
    brief = study("forecast")
    brief.update(editorial_review=True, questions=["未来三年全省学生的通勤时间会缩短吗？"],
                 question_understanding={"M1": {
                     "reading": "估计未来三年全省学生上学耗时的变化。",
                     "intent": "forecast", "purpose": "据此判断是否继续推广校车服务",
                     "terms": {"通勤时间": "单程从家到校的实际时间"},
                     "near_miss": "今年试点学校的校车客流量增加了多少？",
                     "focus": {
                         "全省": {"aliases": ["省内所有地区"], "proxies": ["试点学校"]},
                         "通勤时间": {"aliases": ["上学耗时"], "proxies": ["客流量"]},
                         "未来三年": {"proxies": ["今年"]},
                     }}},
                 p0_question_text={"ch01/Q1": "未来三年全省学生上学耗时会如何变化？"})
    return brief


def manuscript(lead):
    return ("# 综合摘要\n\n### 1. " + example()["questions"][0] + "\n\n**判断** " + lead
            + "\n\n**为什么** 两所学校线路有变化。\n\n**证据边界** 缺少全省未来三年的通勤时间数据。\n\n"
            "**怎么用** 先抽样记录单程用时。\n\n# 第 1 章 数据\n\n其他研究结果。\n")


class AlignmentTests(TestCase):
    def setUp(self):
        self.brief = example()
        self.record = self.brief["question_understanding"]["M1"]

    def test_kickoff_needs_real_original_and_distinct_near_miss(self):
        for field, value in (("focus", {"出勤率": {}}), ("reading", "今年试点学校的客流量"),
                             ("near_miss", self.brief["questions"][0]), ("terms", []),
                             ("focus", {"通勤时间": {"aliases": ["耗时"], "proxies": ["耗时"]}})):
            changed = deepcopy(self.brief)
            changed["question_understanding"]["M1"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                synthesis.enabled(changed)
        with self.assertRaisesRegex(ValueError, "question_understanding"):
            synthesis.enabled(dict(self.brief, question_understanding={}))

    def test_cannot_relabel_aim_after_kickoff_or_replan(self):
        saved = synthesis.plan(self.brief)
        state = {"kickoff_understanding": saved["question_understanding"]}
        bad = deepcopy(self.brief)
        bad["question_map"]["M1"]["intent"] = "describe"
        with self.assertRaisesRegex(ValueError, "forecast"):
            synthesis.plan(bad, state)
        self.record["terms"]["通勤时间"] = "候车时间"
        for frozen in [state, {"outline_synthesis": saved}]:
            with self.assertRaisesRegex(ValueError, "问题理解"):
                synthesis.plan(self.brief, frozen, extending=True)
            dropped = dict(self.brief)
            dropped.pop("question_understanding")
            with self.assertRaisesRegex(ValueError, "问题理解"):
                synthesis.plan(dropped, frozen)

    def test_indirect_subquestion_must_explain_link_to_target(self):
        self.brief["p0_question_text"]["ch01/Q1"] = "未来三年全省校车线路和单程时长如何变化？"
        with self.assertRaisesRegex(ValueError, "通勤时间"):
            synthesis.plan(self.brief)
        bridge = {"part": "ch02/Q2", "reason": "用沿途各站记录核算到校总耗时"}
        self.brief["question_map"]["M1"]["bridges"] = {"通勤时间": bridge}
        with self.assertRaisesRegex(ValueError, "关联本题"):
            synthesis.plan(self.brief)
        bridge["part"] = "ch01/Q1"
        self.assertTrue(synthesis.plan(self.brief))

    def test_scope_metric_and_forecast_drift_in_first_answer_only(self):
        answer = "今年试点学校的客流量增长。"
        text = manuscript(answer)
        view = editorial_review.inspect(self.brief, "", text)["M1"]
        found = {v["focus"]: v["issue"] for v in view["alignment"]["findings"]}
        self.assertEqual(found, dict.fromkeys(["全省", "通勤时间", "未来三年"], "proxy_only"))
        self.assertEqual(len(synthesis.alignment_notes(self.brief, text)), 3)
        self.assertNotIn("缺少", view["alignment"]["lead"])
        row = {"answer": answer, "limit": "缺少全省未来三年的通勤时间数据", "status": "inferred"}
        with self.assertRaisesRegex(ValueError, "试点学校"):
            question_alignment.verify_answer("M1", self.record, row, view["alignment"])
        row["status"] = "partial"
        question_alignment.verify_answer("M1", self.record, row, view["alignment"])
        row["limit"] = "还有一部分数据没查到"
        with self.assertRaises(ValueError):
            question_alignment.verify_answer("M1", self.record, row, view["alignment"])

    def test_proxy_first_synonym_and_honest_gap_are_different(self):
        answer = "尚无法判断未来三年省内所有地区的学生上学耗时是否会缩短。"
        self.assertFalse(synthesis.alignment_notes(self.brief, manuscript(answer)))
        first = manuscript("试点学校的客流量增加了。" + answer)
        notes = synthesis.alignment_notes(self.brief, first)
        self.assertEqual(len(notes), 2)
        self.assertTrue(all("开头先说了" in n for n in notes))
        self.assertFalse(synthesis.alignment_notes(self.brief, manuscript(answer + "试点学校客流量增加了。")))

    def test_quote_from_later_paragraph_cannot_be_submitted_as_main_answer(self):
        text = manuscript("未来三年全省通勤时间会缩短。")
        view = editorial_review.inspect(self.brief, "", text)
        context = {"intent": "forecast", "understanding": self.record}
        row = {"context": context, "answer": "两所学校线路有变化", "limit": "缺少全省未来三年的通勤时间数据",
               "status": "inferred"}
        form = {"originals": {"M1": row}}
        editorial_review.prepare(form, view)
        row["editorial"].update(why="通勤时间会缩短", implication="先抽样记录单程用时")
        with self.assertRaisesRegex(ValueError, "开头"):
            editorial_review.validate(form, view, {})

    def test_ratio_is_not_amount_and_english_words_are_not_substrings(self):
        item = {"reading": "预测利润", "purpose": "决定是否扩产", "terms": {}, "intent": "forecast",
                "near_miss": "利润率增长多少？", "focus": {"利润": {"proxies": ["利润率"]}}}
        self.assertEqual(question_alignment.inspect(item, ["利润率较高。"])["findings"][0]["issue"], "proxy_only")
        item["focus"] = {"AI": {"aliases": ["machine learning"]}}
        self.assertTrue(question_alignment.inspect(item, ["Paid subscriptions are rising."])["findings"])
        self.assertFalse(question_alignment.inspect(item, ["Machine learning is useful."])["findings"])

    def test_reported_proxy_requires_explicit_review_and_excludes_background(self):
        link = self.brief["question_map"]["M1"]
        part = link["parts"][0]
        questions = {part: {"sources": [{"excerpt": "试点学校公布客流量。"},
                                        {"excerpt": "全省学生的通勤时间下降。"}]}}
        inspect = question_alignment.evidence_checks
        self.assertEqual(inspect(self.record, link, questions, {}), [])
        hints = inspect(self.record, link, questions, {part: [1]})
        self.assertEqual({item["focus"] for item in hints}, {"全省", "通勤时间"})
        row = {"status": "answered", "assessment": "检查完毕",
               "context": {"understanding": self.record, "indirect_evidence": hints}}
        with self.assertRaisesRegex(ValueError, "assessment"):
            question_alignment.check_assessment("M1", row, {"warnings": []})
        row["status"] = "unresolved"
        review = {"warnings": []}
        question_alignment.check_assessment("M1", row, review)
        self.assertEqual(len(review["warnings"]), 2)

    def test_two_questions_with_same_prefix_cannot_share_a_heading(self):
        questions = ["在相同生产条件下两种工艺谁的成本低？", "在相同生产条件下两种工艺谁的良率高？"]
        passage = "### " + questions[0] + "\n\n**判断** 甲。\n\n**为什么** 乙。\n\n**证据边界** 丙。"
        self.assertTrue(any(questions[1] in issue for issue in merge.check_synthesis_structure(passage, questions)))

    def test_read_only_before_and_after_outline(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sources/delivery_brief.json"
            path.parent.mkdir()
            for brief in (dict(self.brief, question_map={}, p0_questions={}, p0_question_text={}), self.brief):
                path.write_text(json.dumps(brief))
                with patch("sys.argv", ["review", "--root", tmp, "--understanding"]), redirect_stdout(StringIO()) as out:
                    self.assertEqual(independent_review.main(), 0)
                data = json.loads(out.getvalue())["M1"]
                self.assertEqual(data["question"], self.brief["questions"][0])
                self.assertEqual(data["parts"], brief["p0_question_text"])
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_worked_example_uses_real_scaffold_and_preview_skips_placeholder(self):
        from tools.scaffold import scaffold
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "case"
            scaffold(root, False, allowed_parent=root.parent)
            path = root / "sources/delivery_brief.json"
            brief = json.loads(path.read_text())
            guide = (Path(__file__).resolve().parents[1] / "references/synthesis.md").read_text()
            fence = chr(96) * 3
            brief.update(json.loads(guide.split(fence + "json", 1)[1].split(fence, 1)[0]))
            self.assertTrue(synthesis.plan(brief))
            path.write_text(json.dumps(brief))
            (root / "report/_assembled_report.md").write_text(
                "# 综合摘要\n\n### " + brief["questions"][1] + "\n\n**判断** 本次只测到缓存命中率提高。")
            with patch("sys.argv", ["review", "--root", str(root), "--editorial"]), redirect_stdout(StringIO()) as out:
                self.assertEqual(independent_review.main(), 0)
            view = json.loads(out.getvalue())
            self.assertEqual(view["manuscript"], "assembled")
            self.assertTrue(any("缓存命中率" in msg for msg in view["originals"]["M2"]["signals"]))
