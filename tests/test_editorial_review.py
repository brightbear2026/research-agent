"""Cross-domain reader checks, independent of source-count or word-count targets."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

from tests.test_synthesis import study
from tools import editorial_review as editor, independent_review, synthesis


class EditorReview(TestCase):
    brief = {
        "questions": ["试点能否扩展到其他学校？", "能否解释缺勤率的变化？"],
        "question_map": {"M1": {"intent": "evaluate"}, "M2": {"intent": "explain"}},
    }
    draft = """# 综合摘要

### 试点能否扩展到其他学校？

**判断** 暂时只在本校使用。

**为什么** 两个班级采用了不同的评分标准。[1]

**怎么用** 先统一评分标准再做试验。

**证据边界** 外校学生尚未参加。

### 能否解释缺勤率的变化？

**判断** 还不知道下降原因。

**为什么** 记录只涵盖春季学期。

**证据边界** 缺少冬季考勤记录。

# 第 1 章 数据

完整原始数据尚未提供。
"""

    def make(self, text=None):
        view = editor.inspect(self.brief, self.draft, text or self.draft)
        form = {"originals": {
            "M1": {"context": {"intent": "evaluate"}, "status": "partial",
                   "answer": "暂时只在本校使用", "limit": "外校学生尚未参加"},
            "M2": {"context": {"intent": "explain"}, "status": "unresolved",
                   "answer": "还不知道下降原因", "limit": "缺少冬季考勤记录"},
        }}
        editor.prepare(form, view)
        f1, f2 = [r["editorial"] for r in form["originals"].values()]
        f1.update(why="采用了不同的评分标准", implication="先统一评分标准再做试验")
        f2.update(why="记录只涵盖春季学期")
        if f1["unchanged"]:
            f1["keep_reason"] = "原文已解释评分差异并限定试点学校。"
        if f2["unchanged"]:
            f2["keep_reason"] = "已交代两个学期的数据缺口。"
        return form, view

    def test_formatting_citations_front_matter_and_chapter_edits_do_not_suffice(self):
        final = ("---\ntitle: 新版\n---\n" + self.draft.replace("本校使用。", "本校使用！")
                 .replace("[1]", "[11]").replace("班级", " **班级** ")
                 .replace("完整原始数据尚未提供", "现在增加了补充说明"))
        form, view = self.make(final)
        result = {}
        editor.validate(form, view, result)
        self.assertEqual(result["editorial"]["retained"], ["M1", "M2"])
        form["originals"]["M1"]["editorial"]["keep_reason"] = ""
        with self.assertRaisesRegex(ValueError, "keep_reason"):
            editor.validate(form, view, {})

    def test_each_question_must_stand_alone(self):
        changed = self.draft.replace("两个班级", "参加试点的两个班级")
        form, view = self.make(changed)
        self.assertNotIn("keep_reason", form["originals"]["M1"]["editorial"])
        self.assertTrue(view["M2"]["unchanged"])
        editor.validate(form, view, {})
        for quote in ("记录只涵盖春季学期", "完整原始数据尚未提供", "暂时只在本校使用", "只在本校使用"):
            form["originals"]["M1"]["editorial"]["why"] = quote
            with self.subTest(quote=quote), self.assertRaises(ValueError):
                editor.validate(form, view, {})

    def test_generated_evidence_quotes_and_comments_cannot_supply_answer(self):
        text = self.draft.replace("### 能否解释", """> 该引用不足以证明改进。

<!-- 外校测试已完成 -->

**决策问题** 为什么值得继续？

仅供审计的验证理由。

### 能否解释""")
        form, view = self.make(text)
        self.assertTrue(view["M1"]["unchanged"])
        for phrase in ("该引用不足以证明改进", "外校测试已完成", "仅供审计的验证理由"):
            form["originals"]["M1"]["editorial"]["why"] = phrase
            with self.assertRaises(ValueError):
                editor.validate(form, view, {})

    def test_flag_must_be_handled_and_cannot_be_removed(self):
        text = self.draft.replace("暂时只在", "与其他大型学校的情况仍难比较，暂时只在")
        form, view = self.make(text)
        edits = form["originals"]["M1"]["editorial"]
        self.assertEqual(len(edits["checks"]), 1)
        with self.assertRaisesRegex(ValueError, "大型学校"):
            editor.validate(form, view, {})
        edits["checks"][0].update(passage="与其他大型学校的情况仍难比较",
                                  reason="该词引用委托方使用的学校分类名称。")
        editor.validate(form, view, {})
        edits["checks"].clear()
        with self.assertRaisesRegex(ValueError, "提示不全"):
            editor.validate(form, view, {})

    def test_review_policy_frozen_and_legacy_contract_preserved(self):
        old = study()
        self.assertNotIn("editorial_review", synthesis.plan(old))
        current = dict(old, editorial_review=True)
        frozen = synthesis.plan(current)
        for state in ({"outline_synthesis": frozen}, {"kickoff_editorial_review": True}):
            with self.assertRaisesRegex(ValueError, "总编辑复核"):
                synthesis.plan(old, state, extending=True)
        with self.assertRaisesRegex(ValueError, "editorial_review"):
            synthesis.enabled(dict(current, editorial_review="true"))

    def test_preview_never_writes_a_review_or_needs_a_final_draft(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sources").mkdir()
            (root / "report").mkdir()
            brief = study()
            (root / "sources/delivery_brief.json").write_text(json.dumps(brief))
            baseline = root / "report/_assembled_report.md"
            baseline.write_text("# 综合摘要\n\n### 新设备的单位能耗如何？\n\n**判断** 数据尚未发布。\n")
            paths = list(root.rglob("*"))
            with patch("sys.argv", ["review", "--root", tmp, "--editorial"]), redirect_stdout(StringIO()) as out:
                self.assertEqual(independent_review.main(), 0)
            data = json.loads(out.getvalue())
            self.assertEqual(data["manuscript"], "assembled")
            self.assertIn("数据尚未发布", data["originals"]["M1"]["passages"][0])
            self.assertEqual(paths, list(root.rglob("*")))
