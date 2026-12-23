"""Archive indexing and read-only search, with synthetic projects only."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tools.research_index import build, collect, paragraphs, web_url


def chapter():
    return {
        "chapter_id": "ch01", "title": "第一章 采购口径",
        "sources": [
            {"source_id": "A", "title": "原始数据", "url": "https://a.example/a", "tier": "A"},
            {"source_id": "B", "title": "转载", "url": "https://b.example/copy",
             "origin_url": "http://www.a.example/a/?utm_source=again", "tier": "B"},
            {"source_id": "C", "title": "独立研究", "url": "https://c.example/a", "tier": "B"},
            {"source_id": "D", "title": "反方资料", "url": "https://d.example/debate", "tier": "A"},
        ],
        "data_points": [
            {"evidence_id": "x", "source_ids": ["A", "B"], "value": 0, "unit": "元",
             "definition": "服务费", "stat_time": "2025", "region": "深圳",
             "population_or_scope": "试点", "limitations": ["首月"],
             "provenance": [{"source_id": "A", "locator": "表三", "excerpt": "仅限测试"},
                            {"source_id": "D", "locator": "错误关联", "excerpt": "不应关联"}]},
            {"evidence_id": "y", "source_ids": ["C"], "value": "外部验证"},
            {"evidence_id": "z", "source_ids": ["D"], "definition": "配额限制"},
        ],
        "claims": [
            {"claim_id":"c", "text":"AI SOC 计价", "source_ids":["A","B","C","D"],
             "supporting_evidence_ids":["x","y"], "opposing_evidence_ids":["z"]},
        ],
        "chapter_conclusion": {
            "claim_id": "c", "judgment": "按量收费", "conditions": "仅限境内",
            "limitations": ["只看首期"], "supporting_evidence_ids": ["x"],
            "opposing_evidence_ids": ["z"],
        },
    }


class ResearchIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "index.html"

    def add(self, slug="a", chapters=None, body="主体[1]"):
        folder = self.root / slug
        (folder / "report").mkdir(parents=True)
        data = folder / "data"
        data.mkdir()
        md = folder / "report/research_report.md"
        md.write_text("---\ntitle: 报告\ndata_cutoff_date: 2025-03-10\n---\n# 第 1 章｜采购口径\n\n" + body,
                      encoding="utf-8")
        md.with_suffix(".html").write_text('<h1 id="sec-7">第 1 章｜采购口径</h1>', encoding="utf-8")
        if chapters is not None:
            (data / "chapter_meta.json").write_text(json.dumps(chapters), encoding="utf-8")
        (data / "citations.csv").write_text(
            "\ufeffid,title,url\n1,资料,https://a.example/a?utm_source=test\n", encoding="utf-8"
        )
        return folder

    def test_support_is_scoped_and_chapter_does_not_inherit_claim_sources(self):
        self.add(chapters=[chapter()])
        index = collect(self.root, self.out)
        summary, claim, paragraph = index.entries
        self.assertEqual((summary["groups"], summary["strong"]), (1, 1))
        self.assertEqual((claim["groups"], claim["strong"]), (2, 2))
        self.assertEqual((claim["anchor"], paragraph["anchor"]), ("sec-7", "sec-7"))
        self.assertEqual(index.points[0]["value"], "0")
        self.assertEqual(index.points[0]["refs"][0]["locations"][0]["locator"], "表三")
        self.assertNotIn("错误关联", str(index.points))
        self.assertEqual(index.sources[paragraph["refs"][0]]["work"], index.sources[0]["work"])

    def test_overlap_missing_and_ambiguous_evidence_are_never_double_counted(self):
        ch = chapter()
        ch["chapter_conclusion"]["supporting_evidence_ids"] = ["z","z","x","missing"]
        ch["data_points"].append(ch["data_points"][0])
        self.add(chapters=[ch])
        index = collect(self.root, self.out)
        first = index.entries[0]
        self.assertEqual((first["support"], first["oppose"], first["groups"]), ([], [], 0))
        self.assertEqual(len(first["conflict"]), 1)
        self.assertIn("正反重复 z", first["gaps"])
        self.assertIn("找不到证据 missing", first["gaps"])
        self.assertIn("重复", index.reports[0]["warnings"][0])

    def test_mixed_role_notes_and_expired_qc_in_index(self):
        ch = chapter()
        conclusion = ch["chapter_conclusion"]
        conclusion["supporting_evidence_ids"].append("z")
        conclusion["evidence_role_notes"] = {"z": {"support": "试点可用", "oppose": "推广受限"}}
        folder = self.add(chapters=[ch])
        (folder / "data/qc_debt.json").write_text(json.dumps({
            "core_passed": True, "strict": True, "exit_code": 0, "delivery_digest": "stale"
        }))
        index = collect(self.root, self.out)
        self.assertIsNone(index.reports[0]["qc"])
        self.assertIn("推广受限", str(index.entries[0]["limits"]))
        self.assertEqual(index.entries[0]["groups"], 1)
        self.assertFalse(index.entries[0]["gaps"])

    def test_same_ids_are_local_to_a_chapter_and_report(self):
        other = chapter()
        other["sources"][0]["title"] = "另一份材料"
        self.add("a", [chapter(), other])
        self.add("b", [chapter()])
        index = collect(self.root, self.out)
        names = []
        for row in index.entries:
            if row["kind"] == "chapter":
                ref = index.points[row["support"][0]]["refs"][0]
                names.append(index.sources[ref["source"]]["title"])
        self.assertEqual(names, ["原始数据", "另一份材料", "原始数据"])

    def test_only_final_reports_and_legacy_bibliography(self):
        old = self.root / "old"
        old.mkdir()
        (old / "research_report.md").write_text(
            '# 旧报告\n\n正文[1]与[2]\n\n## 参考文献\n\n<ol>\n'
            '<li value="1" id="ref-1">原文 <a href="https://a.example/a">链接</a></li>\n</ol>',
            encoding="utf-8")
        self.add("new")
        (self.root / "new/research_report.md").write_text("不得重复", encoding="utf-8")
        (self.root / "draft").mkdir()
        (self.root / "draft/_assembled_report.md").write_text("草稿", encoding="utf-8")
        (self.root / "knowledge_overrides.json").write_text('{"old":{"superseded_by":"new"}}')
        (self.root / "new/data/qc_debt.json").write_text('{"core_passed":false}')
        index = collect(self.root, self.out)
        self.assertEqual(len(index.entries), 2)
        self.assertEqual(index.reports[1]["replaced"], "new")
        self.assertIsNone(index.reports[1]["qc"])
        self.assertIs(index.reports[0]["qc"], False)
        self.assertEqual(index.sources[index.entries[1]["refs"][0]]["url"], "https://a.example/a")
        self.assertEqual(index.entries[1]["gaps"], ["文献 [2] 未登记"])

    def test_code_links_and_contents_do_not_create_citations(self):
        body = "## 目录\n\n摘要[1]\n\n# 正文\n\n段落[1]和[1]，\x60[2]\x60及[[3]](https://a.example)\n\n~~~\n[4]\n~~~"
        self.assertEqual([p[2] for p in paragraphs(body)], [["1"]])

    def test_script_safety_bad_metadata_and_atomic_output(self):
        ch = chapter()
        ch["claims"][0]["text"] = "</script><script>alert(1)</script>"
        folder = self.add("a", [ch])
        (folder / "data/qc_debt.json").write_text("{")
        index = build(self.root, self.out)
        self.assertTrue(index.reports[0]["warnings"])
        page = self.out.read_text(encoding="utf-8")
        self.assertNotIn(ch["claims"][0]["text"],page)
        payload = json.loads(re.search(r'type="application/json">(.*?)</script>', page).group(1))
        self.assertEqual(payload["entries"][1]["text"], ch["claims"][0]["text"])
        self.assertNotIn("/* INDEX_APP */", page)
        for url in ("javascript:alert(1)", "file:///abc", "https://name:pw@foo.com", "//host", "data:abc"):
            self.assertEqual(web_url(url), "")
        with self.assertRaises(ValueError):
            build(self.root, folder / "report/research_report.html")
        self.assertIn("sec-7", (folder / "report/research_report.html").read_text())
        (self.root / "knowledge_overrides.json").write_text("invalid")
        with self.assertRaises(ValueError):
            build(self.root, self.out)
        self.assertEqual(self.out.read_text(encoding="utf-8"), page)

    @unittest.skipUnless(shutil.which("node"), "optional Node.js CLI unavailable")
    def test_browser_search_engine_and_cli_export_share_the_same_data(self):
        self.add("one", [chapter()], "图 1 计费方式\n\n计费方式已经披露[1]")
        self.add("two", [chapter()])
        (self.root / "one/data/qc_debt.json").write_text('{"core_passed":true}')
        (self.root / "knowledge_overrides.json").write_text('{"two":{"superseded_by":"one"}}')
        build(self.root, self.out)
        command = [shutil.which("node"), str(Path(__file__).parents[1] / "tools/search_research.cjs"),
                   "--index", str(self.out)]

        def run(*args):
            return subprocess.check_output([*command, *args], text=True, encoding="utf-8")

        text = run("ＡＩ", "配额限制", "--kind", "claim", "--proof", "both", "--quality", "pass")
        self.assertIn("共匹配 1 条", text)
        self.assertIn("2 组独立支持来源", text)
        self.assertIn(str(self.root / "one/report/research_report.html") + "#sec-7", text)
        ranked = run("计费方式", "--kind", "paragraph", "--limit", "1")
        self.assertIn("计费方式已经披露[1]", ranked)
        self.assertNotIn("图 1 计费方式", ranked)
        self.assertIn("共匹配 0 条", run("不存在的词"))
        self.assertIn("共匹配 0 条", run("--proof", "strong"))
        exported = run("--quality", "all", "--brief")
        for expected in ("首月", "配额限制", "表三", "仅限境内", "只看首期", "已有后续版本",
                         "记录值　0", "单位或类型　元", "反方材料", "归档摘录　仅限测试"):
            self.assertIn(expected, exported)
        self.assertEqual(exported.count("<https://a.example/a>"), 1)
        self.assertNotIn("错误关联", exported)
