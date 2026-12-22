from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_research_quality import recorded_chapter
from tools import analysis_review as review, merge, qc, workflow_policy as workflow
from tools.delivery import fingerprint


def plan():
    return {"D1": {
        "question": "是否扩大试点？",
        "hypotheses": {
            "H1": {"claim": "提升来自规模效应。", "prediction": "扩大范围后单价仍会下降。"},
            "H2": {"claim": "提升来自早期折扣。", "prediction": "取消折扣后单价会回升。"}
        }
    }}


def result():
    return {"D1": {
        "preferred": "H2", "comparison": "首批合同享有折扣，续签合同已经取消折扣。",
        "judgment": "折扣解释更符合这批合同。", "action": "改用续签价做预算。",
        "change_if": "若无折扣的同规模样本依旧降价，再扩大试点。",
        "observations": [
            {"chapter": "ch01", "evidence": "E1", "source": "S1", "finding": "试点期单价下降。",
             "effects": {"H1": "+", "H2": "+"}},
            {"chapter": "ch02", "evidence": "E2", "source": "S2", "finding": "续签时单价回升。",
             "effects": {"H1": "-", "H2": "+"}}
        ]
    }}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.chapters = [recorded_chapter(), recorded_chapter()]
        self.chapters[1]["chapter_id"] = "ch02"
        self.citations = [{"id": "11", "tier": "A", "url": "https://one.example/a?utm_campaign=1"},
                          {"id": "22", "tier": "B", "url": "http://two.example/b"}]
        self.results = result()
        self.row = self.results["D1"]
        self.plan = plan()

    def evaluate(self):
        return review.evaluate(self.plan, self.results, self.chapters, self.citations)

    def test_four_layers_are_auditable_without_a_machine_quality_grade(self):
        entry = self.evaluate()["D1"]
        self.assertEqual(entry["independent_groups"], 2)
        self.assertEqual([item["citation"] for item in entry["facts"]], [11, 22])
        self.assertEqual(entry["facts"][1]["locator"], "第 3 页，市场规模表")
        self.assertEqual(entry["distinguishing"], [22])
        self.assertEqual(entry["review_status"], "human_review_pending")
        text = review.render(entry)
        self.assertIn("续签时单价回升。[22]", text)
        self.assertIn("取消折扣后单价会回升。", text)
        self.assertNotIn("E2", text)
        self.assertNotIn("score", entry)

    def decompose(self):
        self.plan["D1"]["subquestions"] = {"Q1": "有无折扣？", "Q2": "服务是否相同？"}
        self.row["checks"] = {
            "Q1": {"mechanism": "折扣到期引起涨价。", "alternative": "采购量降低。", "test": "核对折扣条款。"},
            "Q2": {"mechanism": "支持范围扩大。", "alternative": "范围不变但工时增多。", "test": "对读两份服务清单。"},
        }
        first, second = self.row["observations"]
        first.update(finding="试点单价下降 18.4%。", metric="18.4%", basis="每台设备", addresses=["Q1"])
        second.update(addresses=["Q1", "Q2"])

    def test_subquestions_borrow_no_numbers_and_maintain_evidence_order(self):
        self.decompose()
        rows = self.evaluate()
        passage = review.render(rows["D1"])
        self.assertIn("18.4% | 每台设备 | 试点单价下降 18.4%。[11]", passage)
        self.assertIn("有无折扣？**[11][22]", passage)
        self.assertIn("服务是否相同？**[22]", passage)
        self.assertFalse(review.verify_visible(rows, passage))
        swapped = passage.replace("核对折扣条款。", "临时").replace("对读两份服务清单。", "核对折扣条款。").replace("临时", "对读两份服务清单。")
        self.assertTrue(review.verify_visible(rows, swapped))
        for key, error in (("metric", "8.4%"), ("metric", "18"), ("basis", ""),
                           ("addresses", ["Q3"]), ("addresses", ["Q1", "Q1"]), ("addresses", [])):
            self.decompose()
            self.row["observations"][0][key] = error
            with self.subTest(key=key, error=error), self.assertRaises(ValueError):
                self.evaluate()

    def test_missing_check_or_repeated_explanation_cannot_pass(self):
        self.decompose()
        del self.row["checks"]["Q2"]
        with self.assertRaises(ValueError):
            self.evaluate()
        self.decompose()
        self.row["checks"]["Q2"]["alternative"] = "支持范围扩大。"
        with self.assertRaises(ValueError):
            self.evaluate()
        self.decompose()
        self.plan["D1"]["subquestions"]["Q2"] = "有无折扣?"
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_unobserved_question_requires_a_visible_gap_and_unresolved_decision(self):
        self.decompose()
        self.row["observations"].pop()
        self.row["scope_limit"] = "只有一章有首期价格。"
        self.row["checks"]["Q2"]["gap"] = "续签期没有取得服务清单。"
        with self.assertRaises(ValueError):
            self.evaluate()
        self.row.update(preferred=None, gap="暂无同口径样本。", judgment="暂缓决定。")
        passage = review.render(self.evaluate()["D1"])
        self.assertIn("续签期没有取得服务清单。", passage)
        self.assertIn("只有一章有首期价格。", passage)
        del self.row["scope_limit"]
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_old_plans_do_not_silently_adopt_unregistered_questions(self):
        old = self.evaluate()["D1"]
        self.assertNotIn("checks", old)
        self.assertNotIn("addresses", old["facts"][0])
        self.decompose()
        del self.plan["D1"]["subquestions"]
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_plan_requires_distinct_falsifiable_alternatives(self):
        for field in ("claim", "prediction"):
            bad = plan()
            options = bad["D1"]["hypotheses"]
            options["H2"][field] = options["H1"][field]
            with self.assertRaises(ValueError):
                review.validate_plan(bad)

    def test_cannot_vote_on_shared_or_conflicting_evidence(self):
        last = self.row["observations"][-1]
        for ratings in (["+", "+"], ["+", "-"], ["?", "?"], ["+", "?"], ["+", "bogus"]):
            last["effects"] = dict(zip(("H1", "H2"), ratings))
            with self.subTest(ratings=ratings), self.assertRaises(ValueError):
                self.evaluate()
        last["effects"] = {"H2": "+"}
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_cross_chapter_and_producer_independence_are_separate(self):
        self.row["observations"][1]["chapter"] = "ch01"
        with self.assertRaises(ValueError):
            self.evaluate()
        self.row["observations"][1]["chapter"] = "ch02"
        self.chapters[1]["sources"][1]["origin_url"] = "https://one.example/a"
        with self.assertRaises(ValueError):
            self.evaluate()
        self.row.update(preferred=None, gap="两个章节引用同一批合同。", judgment="暂不能分辨。")
        self.assertEqual(self.evaluate()["D1"]["independent_groups"], 1)

    def test_insufficient_material_is_an_honest_result(self):
        self.row.update(preferred=None, observations=[], judgment="暂不选解释。", comparison="未取得续签合同。")
        with self.assertRaises(ValueError):
            self.evaluate()
        self.row.update(gap="没有同地区同规模的两期数据。")
        entry = self.evaluate()["D1"]
        self.assertIsNone(entry["preferred"])
        self.assertIn(self.row["gap"], review.render(entry))

    def test_observation_cannot_borrow_sources_locators_or_references(self):
        for change in ({"chapter":"ch90"}, {"evidence":"missing"}, {"source":"S2"},
                       {"finding":"数据[999]"}, {"finding":"<!--数据-->"}, {"finding":"[[SRC|x]]"}):
            self.results = result()
            self.results["D1"]["observations"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.evaluate()
        self.results = result()
        self.chapters[0]["data_points"][0]["provenance"][0]["source_id"] = "S2"
        with self.assertRaises(ValueError):
            self.evaluate()
        self.chapters[0] = recorded_chapter()
        self.citations.pop()
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_unanswered_weak_and_repeated_items(self):
        for field in ("action", "preferred", "change_if", "judgment", "comparison"):
            self.results = result()
            del self.results["D1"][field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.evaluate()
        self.results = result()
        self.results["D1"]["observations"].append(self.row["observations"][0])
        with self.assertRaises(ValueError):
            self.evaluate()
        self.results = result()
        self.citations[1]["tier"] = "D"
        with self.assertRaises(ValueError):
            self.evaluate()
        self.citations[1]["tier"] = "B"
        self.chapters[1]["sources"][1]["tier"] = "D"
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_changed_action_reassigned_reference_and_missing_alternative(self):
        rows = self.evaluate()
        text = review.render(rows["D1"])
        self.assertFalse(review.verify_visible(rows, text))
        for changed in (text.replace("改用续签价", "不改用续签价"), text.replace("续签价", "首签价"), text.replace("[22]", "[11]") + "\n\n[22]",
                        text.replace("提升来自早期折扣。", ""), "<!--\n" + text + "\n-->",
                        "\x60\x60\x60\n"+text+"\n\x60\x60\x60"):
            with self.subTest(changed=changed[:50]):
                self.assertTrue(review.verify_visible(rows, changed))


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ["report","data","sources"]:
            (self.root / folder).mkdir()
        self.brief = self.root / "sources/delivery_brief.json"
        self.review = self.root / "data/analysis_review.json"
        self.brief.write_text(json.dumps({"analysis_plan": plan()}))
        self.review.write_text(json.dumps(result()))
        for i, url in enumerate(("https://one.example/a","https://two.example/b"), 1):
            chapter = recorded_chapter()
            chapter["chapter_id"] = f"ch0{i}"
            draft = self.root / f"report/_draft_ch0{i}_intro.md"
            draft.write_text(f"# 第 {i} 章\n\n资料[[SRC|网页|机构|来源|官网|2025|{url}|2026|A]]。")
            draft.with_suffix(".meta.json").write_text(json.dumps(chapter))
        self.summary = self.root / "report/_synthesis.md"
        self.summary.write_text("# 综合摘要\n\n<!-- analysis:D1 -->\n")
        self.merged = self.root / "report/_assembled_report.md"

    def assemble(self):
        with patch("sys.argv", ["merge", str(self.root), "--require-meta"]):
            return merge.main()

    def test_assemble_verify_and_bind(self):
        self.assertEqual(self.assemble(), 0)
        text = self.merged.read_text()
        self.assertIn("续签时单价回升。[2]", text)
        self.assertNotIn("<!-- analysis:", text)
        for bad in (False, True):
            rep = qc.Report()
            qc.check_research_quality(rep, self.root, True, text.replace("回升。", "下降。") if bad else text)
            self.assertEqual(bool(rep.errors), bad, rep.errors)
        digest = fingerprint(self.root)
        self.review.write_text("{}")
        self.assertNotEqual(fingerprint(self.root), digest)
        with self.assertRaises(SystemExit):
            self.assemble()
        self.assertEqual(self.merged.read_text(), text)

    def test_dropping_or_editing_plan_cannot_bypass_audit(self):
        state = workflow.initial_state("execution", workflow.load_config())
        state["phase"] = "outline"
        state, _ = workflow.advance_state(state, workflow.load_config(), root=self.root)
        workflow.save_state(self.root, state)
        self.assemble()
        self.brief.write_text("{}")
        self.review.unlink()
        rep = qc.Report()
        qc.check_research_quality(rep, self.root, True, self.merged.read_text())
        self.assertTrue(rep.errors)

    def test_marker_must_match_the_plan_exactly_once(self):
        for marker in ("", "<!-- analysis:D9 -->", "<!-- analysis:D1 -->\n\n<!-- analysis:D1 -->"):
            self.summary.write_text("摘要[[SRC|网页|机构|来源|官网|2025|https://one.example/a|2026|A]]\n\n" + marker)
            with self.assertRaises(SystemExit):
                self.assemble()
        self.assertFalse(self.merged.exists())


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.b = {"question": "有改善吗？", "hypotheses": plan()["D1"]["hypotheses"],
                  "preferred": None, "facts": [{"chapter":"ch01","evidence":"E1","source":"S1","citation":1}],
                  "independent_groups": 1, "judgment": "尚未确定。", "comparison":"缺样本。",
                  "gap":"缺口。", "action":"暂缓。", "change_if":"经复核后再判断。"}
        self.c = json.loads(json.dumps(self.b))
        self.c["facts"].append({"chapter":"ch02","evidence":"E2","source":"S2","citation":2})
        self.c.update(independent_groups=2, action="先核对样本。")

    def test_compares_actual_increment_not_automatic_quality(self):
        from tools.compare_analysis import difference
        delta = difference(self.b, self.c)
        self.assertEqual(delta["added_citations"], [2])
        self.assertEqual(delta["changed_text"], ["action"])
        self.assertEqual(delta["preferred"], [None, None])
        self.assertEqual(delta["record_increase_pct"], 100.0)
        self.assertNotIn("score", delta)

    def test_rejects_new_question_or_replaced_observations(self):
        from tools.compare_analysis import difference
        for mod in ({"question":"另一问题"}, {"facts": self.c["facts"][1:]},
                    {"facts":[dict(self.b["facts"][0], citation=3)]}):
            with self.subTest(mod=mod), self.assertRaises(ValueError):
                difference(self.b, {**self.c, **mod})

    def test_notes_bind_to_drafts_question_and_real_excerpt(self):
        from tools.compare_analysis import LAYERS, validate_notes
        a = "旧稿原句"
        package = {"B": {"file_digest":"B"}, "C":{"file_digest":"C"}, "decision":"D1"}
        notes = {"reviewer":"评审", "versions":[review.digest({"text":a}),"B","C"],
                 "excerpts":[a], "decision":"D1", "layers":dict.fromkeys(LAYERS,"复核")}
        validate_notes(notes, package, a)
        for mod in ({"versions":[]}, {"decision":"D2"}, {"excerpts":["补写的文字"]}, {"layers":{}}):
            with self.subTest(mod=mod), self.assertRaises(ValueError):
                validate_notes({**notes, **mod}, package, a)

    def test_html_escapes_review_text_and_keeps_unknown_usage(self):
        from tools.compare_analysis import html, difference
        delta = difference(self.b, self.c)
        self.c["facts"] = []
        self.b["facts"] = []
        self.c["judgment"] = "<script>alert(0)</script>"
        packet = {"decision":"D1", "corpus":{"topic":"原稿", "cutoff":"2026-01-01", "digest":"test",
                                       "chapters":2,"evidence":2,"citations":2},
                  "A":{"already_cited":[]}, "B":{"review":self.b,"usage":None,"warnings":0},
                  "C":{"review":self.c,"usage":None,"warnings":1},
                  "delta":delta}
        text = html(packet)
        self.assertIn("未测算", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("<script>", text)
