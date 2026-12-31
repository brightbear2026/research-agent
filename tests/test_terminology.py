from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import merge, qc, terminology
from tools.delivery import fingerprint, html_errors
from tools.render_html import TEMPLATE_DIR, render
from tools.scaffold import scaffold
from tools.workflow_policy import advance_state, initial_state, load_config


PLAN = "| Account Plan | 企业客户经营 | 客户经营计划 | 客户计划 | 账户计划、帐户计划 | 本报告约定 |\n"
TEAM = "| Multi-agent | AI 任务协作 | 多智能体 | | 多代理框架 | 研究卡用语 |\n"


class TerminologyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "topic"
        with redirect_stdout(StringIO()):
            scaffold(self.root, False, allowed_parent=self.root.parent)
        self.file = self.root / "data/glossary.md"
        self.template = self.file.read_text()
        self.brief = self.root / "sources/delivery_brief.json"
        self.file.write_text(self.template + PLAN)

    def check(self, text):
        return terminology.check(self.root, [("report.md", text)])

    def test_new_project_needs_terms_before_chapter_work(self):
        self.file.write_text(self.template)
        brief = json.loads(self.brief.read_text())
        self.assertTrue(brief["glossary_required"])
        brief["p0_questions"] = {"ch01": ["Q1"]}
        brief["question_understanding"]["M1"] = {
            "intent": "describe", "reading": "确定 Account Plan 在本项目中的译名",
            "purpose": "统一项目中的中文表达", "terms": {"Account": "企业客户"},
            "near_miss": "如何撰写客户经营计划？", "focus": {"翻译": {"aliases": ["译名"]}}}
        brief.update(questions=["如何翻译 Account Plan？"], p0_question_text={"ch01/Q1": "哪个译名适合本项目？"},
                     question_map={"M1": {"parts": ["ch01/Q1"], "intent": "describe", "visual": "text"}})
        self.brief.write_text(json.dumps(brief))
        config = load_config()
        state = initial_state("execution", config)
        state["phase"] = "outline"
        with self.assertRaisesRegex(ValueError, "术语"):
            advance_state(state, config, root=self.root)
        self.file.unlink()
        self.assertTrue(self.check("报告").errors)
        self.file.write_text(self.template + PLAN)
        self.assertEqual(advance_state(state, config, root=self.root)[1], "advanced")

    def test_explicit_term_free_project(self):
        self.brief.write_text('{"glossary_required": false}')
        self.file.write_text(self.template)
        self.assertFalse(self.check("纯中文短文").errors)

    def test_legacy_glossary_reports_only_hints_without_changing_receipt(self):
        self.brief.write_text('{}')
        self.file.unlink()
        old = fingerprint(self.root)
        self.file.write_text("# 术语表\n\n|原词|说明|\n|---|---|\n|Account|客户|")
        result = self.check("客户经理持有大客户，维护账户计划。")
        self.assertFalse(result.errors)
        self.assertTrue(any("客户经营计划" in w for w in result.warnings))
        self.assertEqual(fingerprint(self.root), old)

    def test_bad_header_duplicate_sense_or_conflicting_alias(self):
        for table in (self.template.replace("正文用语", "翻译") + PLAN,
                      self.template + PLAN + PLAN.replace("客户经营计划", "大客户计划"),
                      self.template + PLAN.replace("客户计划 |", "账户计划 |"),
                      self.template + PLAN.replace("本报告约定", ""),
                      self.template + PLAN.replace("本报告约定", "来源|多列")):
            with self.subTest(table=table):
                self.file.write_text(table)
                self.assertTrue(self.check("正文").errors)

    def test_original_quotes_urls_examples_toc_and_bibliography_are_not_prose(self):
        text = """---
author: 账户计划
---
## 目录
- 账户计划
# 第一章
> 账户计划

“账户计划”和《账户计划》保留原字。行内 `账户计划`。
[原文](https://example.org/账户计划)
[[SRC|网页|机构|账户计划|站点|日期|地址|日期|B]]
```txt
账户计划
```
## 参考文献
### 原始文件
账户计划
"""
        self.assertFalse(self.check(text).errors)

    def test_title_chapter_table_and_caption_locations(self):
        text = """---
title: "账户计划"
---
# 账户计划
| 口径 |
|---|
| **账户**计划 |

![账户计划](../images/a.png)
"""
        msg = self.check(text).errors[0]
        self.assertIn("report.md:2", msg)
        self.assertIn("report.md:4", msg)
        self.assertIn("report.md:7", msg)
        self.assertIn("4 处", msg)
        self.assertIn("客户经营计划", msg)

    def test_separate_meanings_and_protected_longer_terms(self):
        self.file.write_text(self.template +
                            "| Agent | AI 任务 | 智能体 | | 代理 | 项目约定 |\n"
                            "| Reverse Proxy | 网络转发 | 反向代理 | | | 项目约定 |\n")
        self.assertFalse(self.check("智能体经反向代理访问服务。").errors)
        self.assertTrue(self.check("任务分给代理。").errors)
        with self.file.open("a") as f:
            f.write("| Agent | 经销关系 | 代理 | | | 项目约定 |\n")
        ambiguous = self.check("代理")
        self.assertFalse(ambiguous.errors)
        self.assertTrue(any("多个义项" in w for w in ambiguous.warnings))

    def test_sales_language_is_not_applied_to_unrelated_accounts(self):
        self.file.write_text(self.template + TEAM)
        self.assertFalse(self.check("银行账户计划于明日启用。网络代理转发请求。").warnings)
        result = self.check("渠道伙伴提交交易注册，客户经理持有大客户。")
        self.assertFalse(result.errors)
        self.assertTrue(any("商机报备" in x for x in result.warnings))

    def test_selected_literal_itself_is_flagged_for_review(self):
        self.file.write_text(self.template + "| Account Plan | 销售 | 账户计划 | | | 产品原名 |\n")
        report = self.check("账户计划")
        self.assertTrue(any("术语表将" in m for m in report.warnings))
        self.assertFalse(report.errors)

    def test_cross_chapter_pairs_and_unknown_team_abbreviations(self):
        documents = [("ch01", "客户分层（Account Tiering）\n客户经理（ATU）"),
                     ("ch02", "客户分级（account tiering）\n技术专家（ATU）")]
        result = terminology.check(self.root, documents)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("ch01:1", result.warnings[0])
        self.assertIn("ch02:1", result.warnings[0])

    def test_single_unlisted_label_checked_even_when_another_term_uses_it(self):
        with self.file.open("a") as f:
            f.write("| Customer Profile | 销售档案 | 客户画像 | | | 研究卡 |\n")
        result = self.check("客户经营计划已经拟订。\n\n客户画像（Account Plan，AP）")
        self.assertFalse(result.errors)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("report.md:3", result.warnings[0])
        self.assertIn("客户经营计划", result.warnings[0])
        self.assertIn("客户画像", result.warnings[0])

    def test_alternate_senses_and_short_form_do_not_trigger_drift(self):
        with self.file.open("a") as f:
            f.write("| Account Plan | 产品界面 | 客户规划 | | | 产品原名 |\n")
        result = self.check("客户经营计划（Account Plan）\n客户规划（Account Plan）\n客户计划（account plan）")
        self.assertFalse(result.errors)
        self.assertFalse(result.warnings)

    def test_alias_order_case_sensitive_word_boundaries_and_allowed_short_form(self):
        self.file.write_text(self.template + "| Key Account Management | 销售组织 | 大客户管理 | KAM | | 研究卡 |\n")
        self.assertTrue(self.check("KAM\n大客户管理").warnings)
        self.assertFalse(self.check("大客户管理（KAM）\nKAM").warnings)
        self.assertFalse(self.check("AKAM3，KAM_id").warnings)

    def test_refuse_glossary_from_another_project(self):
        other = self.root.parent / "other.md"
        other.write_text(self.template + PLAN)
        self.file.unlink()
        self.file.symlink_to(other)
        self.assertTrue(self.check("客户经营计划").errors)
        with self.assertRaises(ValueError):
            fingerprint(self.root)

    def test_merge_rejects_conflict_before_overwriting_previous_report(self):
        assembled = self.root / "report/_assembled_report.md"
        assembled.write_text("原文")
        (self.root / "report/_draft_ch01_sales.md").write_text("# 第一章\n\n账户计划")
        with patch("sys.argv", ["merge.py", str(self.root)]):
            with self.assertRaisesRegex(SystemExit, "账户计划"):
                merge.main()
        self.assertEqual(assembled.read_text(), "原文")
        self.assertFalse((self.root / "data/claim_ledger.json").exists())

    def test_cli_is_read_only_and_lists_drafts(self):
        draft = self.root / "report/_draft_ch02_sales.md"
        draft.write_text("# 客户经营\n\n账户计划")
        snapshot = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with patch("sys.argv", ["terminology", "--root", str(self.root), "--drafts"]), redirect_stdout(StringIO()) as output:
            self.assertEqual(terminology.main(), 1)
        self.assertIn(draft.name + ":3", output.getvalue())
        self.assertEqual(snapshot, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_full_locations_and_approved_compounds(self):
        self.file.write_text(self.template + "| Multi-Proxy | 网络 | 多代理服务器 | | | 项目约定 |\n")
        text = "智能体通过多代理服务器访问服务。\n" + "多代理协作。\n" * 5
        result = terminology.check(self.root, [("ch", text)], all_locations=True)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("ch:2、ch:3、ch:4、ch:5、ch:6", result.warnings[0])
        self.assertNotIn("ch:1", result.warnings[0])

    def test_sales_revision_preserves_citation_and_original_title_in_html(self):
        draft = self.root / "report/_draft_ch01_sales.md"
        tag = "[[SRC|网页|示例机构|账户计划|示例站点|2026-01-01|https://example.org/plan|2026-01-02|B]]"
        draft.write_text("# 第一章\n\n客户经理持有大客户，制定账户计划。" + tag)
        bad = self.check(draft.read_text())
        self.assertTrue(bad.errors)
        self.assertTrue(bad.warnings)
        revised = "客户经理负责维护大客户关系，制定客户经营计划。"
        draft.write_text("# 第一章\n\n" + revised + tag)
        self.assertFalse(self.check(draft.read_text()).errors)
        with patch("sys.argv", ["merge.py", str(self.root)]), redirect_stdout(StringIO()):
            self.assertEqual(merge.main(), 0)
            final = self.root / "report/research_report.md"
            final.write_bytes((final.parent / "_assembled_report.md").read_bytes())
            render(final, final.with_suffix(".html"), self.root, TEMPLATE_DIR / "report.html.j2")
        html = final.with_suffix(".html").read_text()
        self.assertIn(revised + "[1]", final.read_text())
        self.assertIn(revised, html)
        self.assertIn("账户计划", html)
        self.assertIn("https://example.org/plan", html)
        self.assertFalse(self.check(final.read_text()).errors)
        self.assertEqual(html_errors(final, self.root), [])

    def test_qc_strict_and_advisory_are_separate(self):
        final = self.root / "report/research_report.md"
        final.write_text("客户经理持有大客户，按账户计划跟进。")
        for strict in (False, True):
            with redirect_stdout(StringIO()):
                qc.run(self.root, final, True, strict, "标准")
            debt = json.loads((self.root / "data/qc_debt.json").read_text())
            self.assertEqual(any("账户计划" in e for e in debt["errors"]), strict)
            self.assertTrue(any(d["category"] == "terminology" and "持有大客户" in d["detail"] for d in debt["debt"]))


if __name__ == "__main__":
    unittest.main()
