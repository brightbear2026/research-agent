from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_analysis_review import plan
from tools import adaptive, workflow_policy as wf, inquiry
from tools.delivery import fingerprint
from tools.qc import Report, check_chapter_structure, check_research_completeness

CASE = Path(__file__).resolve().parents[1] / "examples/account-review"


def sample(name):
    return json.loads((CASE / f"sources/{name}.json").read_text())


class RevisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "sources").mkdir()
        (self.root / "data").mkdir()
        self.path = self.root / "sources/delivery_brief.json"
        self.brief = dict(research_policy="adaptive", analysis_plan=plan(), p0_questions={"ch01": ["Q1"]},
                          semantic_review=True, discovery_review=True, cross_source_review=True,
                          evidence_policy="per_claim", review_policy="standard")
        self.path.write_text(json.dumps(self.brief))
        config = wf.load_config()
        state = wf.initial_state("execution", config)
        state["phase"] = "outline"
        state, _ = wf.advance_state(state, config, root=self.root)
        state = wf.register_chapters(state, ["ch01", "ch02"])
        for cid in ("ch01", "ch02"):
            state = wf.update_chapter_status(state, cid, "in_progress")
            state = wf.update_chapter_status(state, cid, "completed")
        self.state, _ = wf.advance_state(state, config, root=self.root)
        wf.save_state(self.root, self.state)

    def adjust(self):
        return adaptive.replan(self.state, self.brief, ["ch01"], "新增独立记录", "复核另一种解释", wf.now_iso(), 3)

    def test_replan_extends_hypotheses_and_invalidates_receipt(self):
        self.brief["analysis_plan"]["D1"]["hypotheses"]["H3"] = {"claim":"因采购时间改变", "prediction":"同期价格相同"}
        self.brief["p0_questions"]["ch01"].append("Q2")
        self.path.write_text(json.dumps(self.brief))
        before = fingerprint(self.root)
        amended = self.adjust()
        self.assertEqual(amended["phase"], "research")
        self.assertEqual(amended["chapter_progress"]["ch01"]["attempts"], 1)
        self.assertEqual(amended["chapter_progress"]["ch02"]["status"], "completed")
        self.assertEqual(wf.next_incomplete_chapter(amended), "ch01")
        self.assertEqual(amended["research_revisions"][0]["previous_plan"], plan())
        self.assertIn("H3", amended["outline_analysis_plan"]["D1"]["hypotheses"])
        self.assertEqual(self.state["phase"], "assemble")
        wf.save_state(self.root, amended)
        self.assertNotEqual(before, fingerprint(self.root))
        self.assertEqual(wf.advance_state(amended, wf.load_config())[1], "chapters_incomplete")

    def test_cli_can_add_chapter_and_show_affordable_probe(self):
        self.brief["p0_questions"]["ch03"] = ["Q9"]
        self.path.write_text(json.dumps(self.brief))
        with patch("sys.argv", ["workflow", "replan", "--root", str(self.root), "--chapter", "ch03",
                                 "--reason", "发现样本偏差", "--change", "补对照记录"]):
            self.assertEqual(wf.main(), 0)
        self.assertEqual(wf.next_incomplete_chapter(wf.load_state(self.root)), "ch03")
        (self.root/"sources/budget.json").write_text(json.dumps(sample("budget")))
        with patch("sys.argv", ["workflow", "status", "--root", str(self.root)]), patch("builtins.print") as out:
            self.assertEqual(wf.main(), 0)
            self.assertEqual(json.loads(out.call_args.args[0])["next_probe"]["next"]["id"], "边界客户")

    def test_cannot_rewrite_commitments(self):
        original = self.brief
        for change in [{"p0_questions":{"ch01":["Q2"]}}, {"research_policy":"classic"},
                       {"semantic_review":False}, {"analysis_plan":{}}, {"cross_source_review":False}]:
            self.brief = original | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.adjust()
        self.brief = deepcopy(original)
        self.brief["analysis_plan"]["D1"]["hypotheses"]["H1"]["prediction"] = "重写上一个预测"
        with self.assertRaisesRegex(ValueError, "须保留"):
            self.adjust()
        self.brief = original
        self.state["outline_analysis_plan"]["D1"]["decision_rule"] = {"threshold":"90%"}
        with self.assertRaisesRegex(ValueError, "门槛"):
            self.adjust()

    def test_no_empty_revision_and_no_rollback_of_failure_counters(self):
        self.state["external_failures"] = [{"url":"https://example.org"}]
        self.state["telemetry"]["usage"] = {"research":{"initial":{"tokens":700}}}
        with self.assertRaises(ValueError):
            adaptive.replan(self.state, self.brief, [], "新证据", "查分母", wf.now_iso(), 3)
        amended = self.adjust()
        self.assertEqual(amended["external_failures"], self.state["external_failures"])
        self.assertEqual(amended["telemetry"]["usage"], self.state["telemetry"]["usage"])

    def test_stops_and_legacy(self):
        for change in ({"workflow_status":"completed"}, {"phase":"kickoff"}, {"mode":"plan"},
                       {"outline_research_policy":"classic"}):
            old = self.state
            self.state = old | change
            with self.assertRaises(ValueError):
                self.adjust()
            self.state = old
        self.state["chapter_progress"]["ch01"]["attempts"] = 3
        with self.assertRaisesRegex(ValueError,"上限"):
            self.adjust()

    def test_changed_draft_requires_assembly(self):
        report = self.root / "report"
        report.mkdir()
        chapters = []
        for name in ("ch01","ch02"):
            p = report / f"_draft_{name}_title.md"
            p.write_text("首版")
            p.with_suffix(".meta.json").write_text("{}")
            chapters.append({"chapter_id":name})
        first = adaptive.binding(self.root, self.brief, chapters)
        before = fingerprint(self.root)
        p.write_text("新证据")
        self.assertNotEqual(before, fingerprint(self.root))
        self.assertNotEqual(first, adaptive.binding(self.root, self.brief, chapters))
        with self.assertRaisesRegex(ValueError, "登记"):
            adaptive.binding(self.root, self.brief, chapters[1:])

    def test_counts_are_advisory_only_in_adaptive_mode(self):
        meta = self.root / "data/chapter_meta.json"
        meta.write_text('[{"chapter_id":"ch01","data_points":[{}]}]')
        for mode in ("classic","adaptive"):
            self.path.write_text(json.dumps(self.brief | {"research_policy":mode}))
            result = Report()
            check_research_completeness(result, self.root, "深度", True)
            self.assertEqual(bool(result.errors), mode == "classic")
        result = Report()
        check_chapter_structure(result, "# 第 1 章 测试\n", [{"chapter_id":"ch01","sources":[
            {"organization":s} for s in "甲乙丙"]}], "深度", True, flexible=True)
        self.assertIn("证据边界", str(result.errors))
        self.assertIn("比较表", str(result.warnings))


class InquiryTests(unittest.TestCase):
    def test_finds_unjustified_conclusions_and_excludes_references(self):
        cases = ["名单没有任何客户进出，说明名单固化。", "改判信号是年度复核后名单没有任何客户进出。",
                 "主管参与讨论，所以拥有审批权。", "公开材料未披露，说明该制度不存在。", "平均工时足以保证提前完工。",
                 "签约额增长说明激励有效。", "改革后订单变多，所以政策有效。"]
        for line in cases:
            with self.subTest(line=line):
                self.assertTrue(inquiry.challenges(line))
                self.assertFalse(inquiry.challenges(f"<!-- {line} -->\n## 参考文献\n{line}"))
        for line in ["名单没有变化，不能说明名单固化。", "目标平均 4 小时，并承诺为续约提供保护。",
                     "改判信号是回款没有改善，就调整比例。"]:
            self.assertFalse(inquiry.challenges(line))

    def test_review_requires_distinguishing_record_and_visible_evidence(self):
        body = "名单不变说明客户经营良好。也可能是客户遴选流程失效。"
        rows = inquiry.challenges(body)
        form, result = {}, {"follow_up":[], "errors":[]}
        inquiry.prepare_review(form, rows)
        item, = form["challenges"].values()
        item.update(alternative="旧客户得到额外照顾", test="复核落选名单", if_true="继续观察",
                    if_false="调整复核程序", verdict="bounded", basis="也可能是客户遴选流程失效")
        inquiry.validate_review(form, rows, body, result)
        for changed in ({"basis":"不存在的摘录"}, {"test":""}, {"if_false": item["if_true"]}):
            with self.assertRaises(ValueError):
                inquiry.validate_review({"challenges":{next(iter(rows)):item | changed}}, rows, body, result)
        item["verdict"] = "rework"
        inquiry.validate_review(form, rows, body, result)
        self.assertTrue(result["follow_up"])
        with self.assertRaises(ValueError):
            inquiry.validate_review({}, rows, body, result)

    def test_custom_objection_exact_quote(self):
        request = [{"passage":"名单保持稳定", "check":"有没有被忽略的候选人？"}]
        self.assertTrue(inquiry.challenges("今年名单保持稳定。", request))
        with self.assertRaises(ValueError):
            inquiry.challenges("<!-- 名单保持稳定 -->", request)

    def test_one_next_step_after_reserve_and_retry_limits(self):
        spec = sample("budget")
        result = inquiry.allocate(spec)
        self.assertEqual(result["next"]["id"], "边界客户")
        self.assertEqual(result["remaining"], dict(tokens=5000, tool_calls=5, seconds=300))
        self.assertEqual(len(result["held"]), 2)
        spec["used"]["tokens"] = 9200
        self.assertEqual(inquiry.allocate(spec)["next"]["id"], "高管时间")
        spec["used"]["tokens"] = None
        self.assertIsNone(inquiry.allocate(spec)["next"])
        spec["reserve"]["seconds"] = True
        with self.assertRaises(ValueError):
            inquiry.allocate(spec)

    def test_sensitivity_sign_and_input_validation(self):
        spec = sample("scenarios")
        result = inquiry.sensitivity(spec)
        self.assertEqual(result["break_even_prior_gap"],"8")
        self.assertEqual([r["residual"] for r in result["scenarios"]], ["8","4","0","-4"])
        for bad in (True,"1e9999999","NaN",1.0,"Infinity"):
            with self.assertRaises(ValueError):
                inquiry.sensitivity(spec | {"observed":bad})

    def test_shared_report_is_one_origin_even_with_mirror(self):
        ch = {"chapter_id":"ch01", "claims":[{"claim_id":"C1", "priority":"P0",
              "supporting_evidence_ids":["E1"]}], "data_points":[{"evidence_id":"E1","source_ids":["S1"]}],
              "sources":[{"source_id":"S1","url":"https://org.example/brief?utm_medium=foo"}]}
        other = deepcopy(ch)
        other["chapter_id"] = "ch02"
        other["sources"][0].update(url="https://mirror.example", origin_url="https://org.example/brief")
        shared, = inquiry.repeated_evidence([ch,other])
        self.assertEqual(set(shared["links"]), {"ch01","ch02"})
        self.assertFalse(list(inquiry.repeated_evidence([ch])))

    def test_resource_probe_needs_an_allocation_or_a_constraint(self):
        questions = [
            ("网关的凭据能否用于下游资源？", "由资源服务核对。"),
            ("怎样编制馆藏目录？", "数字资源可以在线查阅。"),
            ("如何识别资源", "不足之处是记录不完整。"),
            ("如何分配有限的资源？", ""),
            ("是否需要增加社区门诊的人员编制？", ""),
            ("旺季如何排班？", "可用时间有限。"),
            ("仓储能否承担新业务？", "当前资源紧张。"),
        ]
        chapter = {"chapter_id": "ch01", "research_questions": [
            {"priority": "P0", "question_id": f"Q{i}", "question": q, "answer": a}
            for i, (q, a) in enumerate(questions, 1)]}
        self.assertEqual([p["question"] for p in inquiry.opportunities([chapter])
                          if p["kind"] == "resource"],
                         ["ch01/Q4", "ch01/Q5", "ch01/Q6", "ch01/Q7"])

    def test_discovers_hidden_questions(self):
        ch = {"chapter_id":"ch01","research_questions":[{"question_id":"Q1","priority":"P0",
              "question":"重点客户名单是否应强制调整，如何分配资源？"}]}
        self.assertEqual({p["kind"] for p in inquiry.opportunities([ch])}, {"selection","resource","incentive"})
