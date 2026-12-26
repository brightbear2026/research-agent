"""Project terms, private suggestions and advisory editing are separate concerns."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import qc, terminology as t


class ProfessionalWritingTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        self.root = repo / "topic"
        self.root.mkdir()
        (self.root / "data").mkdir()
        self.glossary = self.root / "data/glossary.md"
        self.personal = repo / "glossary.local.md"
        self.template = (t.HINTS.parents[1] / "templates/glossary.md").read_text()
        hints = repo / "config/terminology.yaml"
        hints.parent.mkdir()
        hints.write_bytes(t.HINTS.read_bytes())
        override = patch.object(t, "HINTS", hints)
        override.start()
        self.addCleanup(override.stop)

    def audit(self, *texts):
        return t.check(self.root, [(f"ch{i}.md", text) for i, text in enumerate(texts, 1)])

    def test_suggest_before_drafting_is_read_only(self):
        output = StringIO()
        with patch("sys.argv", ["terms", "--root", str(self.root), "--suggest", "安全运营",
                                "--suggest", "AI 智能体", "--suggest", "安全运营"]), redirect_stdout(output):
            self.assertEqual(t.main(), 0)
        self.assertEqual(output.getvalue().count("## 安全运营"), 1)
        for word in ("告警分诊", "token　保留原文", "访问令牌", "授权范围"):
            self.assertIn(word, output.getvalue())
        self.assertNotIn("良率", output.getvalue())
        self.assertFalse(self.glossary.exists())
        with self.assertRaisesRegex(ValueError, "可选领域"):
            t.suggestions(self.root, ["没有这个领域"])

    def test_english_can_be_the_primary_term_without_redundant_expansion(self):
        text = t.suggestions(self.root, ["AI 智能体"])
        self.assertNotIn("词元", text)
        self.assertNotIn("token　token", text)
        self.glossary.write_text(self.template + "| token | 模型用量 | token | | | 读者习惯 |\n"
                                 "| access token | 访问凭据 | 访问令牌 | | | 课题约定 |\n"
                                 "| RAG | 检索增强生成 | RAG | | | 读者习惯 |\n")
        audit = self.audit("模型推理每百万 token 的费用。RAG 检索时使用访问令牌。`access_token`")
        self.assertEqual((audit.errors, audit.warnings), ([], []))
        self.assertIn("token（模型用量）　保留原文〔课题〕", t.suggestions(self.root, ["AI 智能体"]))
        self.assertTrue(self.audit("模型推理按每百万词元计费。").warnings)
        self.assertFalse(self.audit("分词算法将原文切分为词元。").warnings)

    def test_personal_requires_opt_in_and_cannot_override_project(self):
        self.personal.write_text(self.template + "| token | 计量 | 私有用词 | | | 个人惯例 |\n")
        self.assertNotIn("私有用词", t.suggestions(self.root, ["AI 智能体"]))
        self.assertIn("私有用词", t.suggestions(self.root, ["AI 智能体"], True))
        original = self.template + "| Token | 计量 | 用量单位 | | | 课题约定 |\n"
        self.glossary.write_text(original)
        text = t.suggestions(self.root, ["AI 智能体"], True)
        self.assertIn("用量单位〔课题〕", text)
        self.assertNotIn("私有用词", text)
        self.assertEqual(self.glossary.read_text(), original)
        self.assertNotIn("私有用词", t.suggestions(self.root, ["安全运营"], True))

    def test_malformed_and_external_personal_files(self):
        self.personal.write_text(self.template + "| Token | 计量 | | | | 个人惯例 |\n")
        self.assertIn("每百万 token", t.suggestions(self.root, ["AI 智能体"]))
        with self.assertRaisesRegex(ValueError, "glossary.local.md"):
            t.suggestions(self.root, ["AI 智能体"], True)
        with patch("sys.argv", ["terms", "--root", str(self.root), "--personal"]), redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                t.main()
        self.personal.unlink()
        self.personal.symlink_to(Path(__file__).resolve())
        with self.assertRaisesRegex(ValueError, "目录外"):
            t.suggestions(self.root, ["AI 智能体"], True)

    def test_context_is_local_to_each_section_and_each_draft(self):
        warnings = self.audit("# 客户经理\n银行账户计划\n## 储蓄\n账户计划", "账户计划",
                              "# 智能体\n多代理服务器\n## 网络\n多代理", "多代理").warnings
        self.assertEqual(warnings, [])
        warnings = self.audit("# 客户经理\n账户计划", "# 智能体\n多代理协作").warnings
        self.assertEqual(len(warnings), 2)
        self.assertIn("ch1.md:2", warnings[0])
        self.assertIn("ch2.md:2", warnings[1])

    def test_each_topic_has_contextual_prompts_and_literal_checks(self):
        for topic, text, term in [
            ("企业销售", "渠道伙伴完成交易注册", "Deal Registration"),
            ("安全运营", "SOC 的安全姿势", "Security Posture"),
            ("AI 智能体", "智能体的工具呼叫", "Tool Calling"),
            ("半导体与算力", "芯片设计胜利", "Design Win"),
            ("财务与经营", "财务报表中免费现金流", "Free Cash Flow"),
        ]:
            with self.subTest(topic=topic):
                self.assertIn(term, t.suggestions(self.root, [topic]))
                audit = self.audit(text)
                self.assertIn(term, " ".join(audit.warnings))
                self.assertFalse(audit.errors)

    def test_variant_locations_and_explicit_aliases(self):
        row = "| Alert | 运营 | 告警 | {} | | 本文约定 |\n"
        self.glossary.write_text(self.template + row.format(""))
        notes = self.audit("# 安全运营\n告警", "# 安全运营\n警报").warnings
        self.assertTrue(any("ch1.md:2" in n and "ch2.md:2" in n for n in notes))
        self.glossary.write_text(self.template + row.format("警报"))
        self.assertFalse(self.audit("安全运营中有告警和警报。").warnings)

    def test_style_preserves_original_context_and_approved_names(self):
        self.glossary.write_text(self.template + "| Agent | 任务 | 智能体 | | | 自拟 |\n"
                                 "| Test | 产品 | 赋能中心 | | | 产品原名 |\n")
        text = ("# 平台\n赋能中心\n“赋能”与《赋能》\n> 赋能\n\n`赋能`\n\n"
                "网关实现了对智能体的实时检测。\n\n## 参考文献\n赋能。")
        audit = self.audit(text)
        self.assertFalse(audit.errors)
        self.assertEqual(len(audit.style), 1)
        self.assertIn("ch1.md:8", audit.style[0])
        self.assertIn("实时检测", audit.style[0])
        self.assertFalse(self.audit("目标是缩短处理时间，尚无实测结果。").style)

    def test_style_is_advisory_and_separate_in_qc(self):
        final = self.root / "report/research_report.md"
        final.parent.mkdir()
        text = "系统被设计用于赋能企业。它被广泛认为是标杆。\n工具提供全面可见性。"
        final.write_text(text)
        with redirect_stdout(StringIO()):
            qc.run(self.root, final, True, True, "标准")
        record = json.loads((self.root / "data/qc_debt.json").read_text())
        notes = [n for n in record["debt"] if n["category"] == "chinese_style"]
        self.assertEqual(len(notes), 4)
        self.assertFalse(any("中文表达" in e for e in record["errors"]))
        self.assertEqual(final.read_text(), text)
