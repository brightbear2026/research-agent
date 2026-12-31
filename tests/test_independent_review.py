import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.test_research_quality import recorded_chapter
from tools.delivery import fingerprint
from tools.independent_review import FILE, evaluate, prepare
from tools.scaffold import scaffold


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "topic"
        scaffold(self.root, False, allowed_parent=self.root.parent)
        self.brief = json.loads((self.root / "sources/delivery_brief.json").read_text())
        self.assertEqual(self.brief["review_policy"], "standard")
        self.assertIs(self.brief["semantic_review"], True)
        # These fixtures exercise the 4.0 contract. The current scaffold is run in test_e2e_workflow.
        self.assertTrue(self.brief.pop("synthesis_review"))
        self.assertTrue(self.brief.pop("editorial_review"))
        self.assertEqual(self.brief.pop("question_understanding"), {})
        (self.root / "sources/delivery_brief.json").write_text(json.dumps(self.brief))
        self.chapter = recorded_chapter()
        self.q = self.chapter["research_questions"][0]
        self.q.update(priority="P0", answer="市场规模为 10 亿元")
        self.meta = self.root / "data/chapter_meta.json"
        self.file = self.root / FILE
        self.write_meta()
        for rel in ["report/_assembled_report.md", "report/research_report.md"]:
            (self.root / rel).write_text(self.q["answer"])
        (self.root / "data/claim_ledger.json").write_text("{}")
        (self.root / "data/citations.csv").write_text("id,url\n1,https://one.example/a\n")

    def write_meta(self):
        self.meta.write_text(json.dumps([self.chapter]))

    def check(self, form=None, depth="标准"):
        if form is not None:
            self.file.write_text(json.dumps(form))
        return evaluate(self.root, self.brief, {}, depth)

    def filled(self):
        form = prepare(self.root)
        form.update(mode="independent", author="writer", reviewer="reviewer")
        form["items"]["ch01/Q1"].update(verdict="supported", basis="original", source_index=0,
            reason="两表统计范围一致", alternative="排查渠道重复统计", change_if="供应商追溯调整收入")
        for item in form.get("support", {}).values():
            for check in item["checks"]:
                check.update(source_index=0, basis="original", scope="目标市场同期销售金额",
                             reason="与规模表本期列一致", verdict="supported" if self.q["status"] == "answered" else "limited")
        return form

    def test_adaptive_challenge_requires_review_even_in_quick_mode(self):
        body = "有人认为名单没有变化，说明现有客户更好。初筛记录没有保存落选原因，现有材料无法区分两种解释。"
        (self.root / "report/research_report.md").write_text(body)
        self.assertTrue(self.check(depth="快速")["errors"])
        form = self.filled()
        self.assertTrue(self.check(form)["errors"])
        challenge, = form["challenges"].values()
        challenge.update(verdict="rework", test="查看候选人名单", if_false="重新初筛")
        self.assertTrue(self.check(form)["follow_up"])
        challenge.update(verdict="bounded", alternative="名单可能受到例外保护",
                         if_true="复核例外理由", basis="初筛记录没有保存落选原因")
        self.assertFalse(self.check(form)["errors"])
        challenge["context"]["passage"] = "替换原句"
        self.assertTrue(self.check(form)["errors"])

    def test_v40_defaults_and_legacy_compatibility(self):
        self.assertTrue(self.check()["errors"])
        self.assertTrue(self.check(depth="深度")["errors"])
        self.assertFalse(self.check(depth="快速")["errors"])
        self.assertFalse(evaluate(self.root, {}, {}, "深度")["errors"])
        self.assertTrue(evaluate(self.root, {}, {"outline_review_policy": "standard"}, "深度")["errors"])
        self.assertTrue(evaluate(self.root, {"review_policy": False}, {}, "标准")["errors"])

    def test_template_is_pending_and_never_overwrites(self):
        form = prepare(self.root)
        self.assertTrue(self.check()["errors"])
        self.assertEqual(len(form["items"]["ch01/Q1"]["context"]["sources"]), 1)
        original = self.file.read_bytes()
        with self.assertRaises(FileExistsError):
            prepare(self.root)
        self.assertEqual(self.file.read_bytes(), original)

    def test_authorship_and_self_review_disclosure(self):
        form = self.filled()
        self.assertFalse(self.check(form)["errors"])
        form["reviewer"] = " WRITER "
        self.assertTrue(self.check(form)["errors"])
        form["mode"] = "self"
        result = self.check(form)
        self.assertFalse(result["errors"])
        self.assertIn("自审", result["warnings"][0])

    def test_reject_missing_question_and_changed_source(self):
        form = self.filled()
        item = form["items"]["ch01/Q1"]
        for value in [True, None, -1, 1, "0"]:
            item["source_index"] = value
            self.assertTrue(self.check(form)["errors"])
        item["source_index"] = 0
        item["context"]["sources"][0]["excerpt"] = "未经登记的摘录"
        self.assertTrue(self.check(form)["errors"])
        form["items"].clear()
        self.assertTrue(self.check(form)["errors"])

    def test_missing_locator_and_non_cited_source(self):
        self.chapter["data_points"][0]["provenance"] = []
        self.write_meta()
        form = self.filled()
        self.assertFalse(form["items"]["ch01/Q1"]["context"]["sources"])
        self.assertTrue(self.check(form)["errors"])

    def test_changed_draft_or_evidence_invalidates_review(self):
        form = self.filled()
        self.assertFalse(self.check(form)["errors"])
        old = fingerprint(self.root)
        for rel in ["report/research_report.md", "data/citations.csv", "data/glossary.md",
                    "data/chapter_meta.json", "report/_assembled_report.md"]:
            path = self.root / rel
            content = path.read_bytes()
            path.write_bytes(content + b" ")
            self.assertTrue(self.check()["errors"])
            path.write_bytes(content)
        self.file.unlink()
        self.assertNotEqual(old, fingerprint(self.root))

    def test_excerpt_requires_limiting_the_answer(self):
        form = self.filled()
        item = form["items"]["ch01/Q1"]
        item["basis"] = "excerpt"
        self.assertTrue(self.check(form)["errors"])
        self.file.unlink()
        self.q.update(status="partial", gap_reason="缺少原表", decision_impact="暂缓扩展")
        self.write_meta()
        form = self.filled()
        form["items"]["ch01/Q1"].update(verdict="limited", basis="excerpt")
        result = self.check(form)
        self.assertFalse(result["errors"])
        self.assertIn("摘录", result["warnings"][0])

    def test_unanswered_keeps_gap_and_does_not_invent_evidence(self):
        self.q.update(status="unanswered", gap_reason="未找到披露", decision_impact="暂缓扩展",
                      evidence_ids=[], answer="")
        self.write_meta()
        form = self.filled()
        self.assertTrue(self.check(form)["errors"])
        item = form["items"]["ch01/Q1"]
        item.update(verdict="limited", source_index=None, basis="", reason="无披露，保留缺口")
        self.assertFalse(self.check(form)["errors"])

    def test_local_only(self):
        elsewhere = self.root.parent / "another.json"
        elsewhere.write_text("{}")
        self.file.symlink_to(elsewhere)
        self.assertTrue(self.check()["errors"])
        with self.assertRaises(ValueError):
            prepare(self.root)
        self.assertEqual(elsewhere.read_text(), "{}")
