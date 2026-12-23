from __future__ import annotations

from base64 import b64decode
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from PIL import Image

from tools.delivery import _Document, html_errors
from tools.export_report import embed_images, export
from tools.render_html import TEMPLATE_DIR, chapter_groups, link_citations, render, render_body


class ReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("report", "data", "images"):
            (self.root / folder).mkdir()
        self.md = self.root / "report/research_report.md"
        self.html = self.md.with_suffix(".html")
        self.portable = self.root / "share.html"

    def report(self, body):
        self.md.write_text(body, encoding="utf-8")
        render(self.md, self.html, self.root, TEMPLATE_DIR / "report.html.j2")
        return self.html.read_text(encoding="utf-8")

    def test_long_report_preserves_old_anchors_and_collapses_generated_contents(self):
        text = self.report("---\ntitle: 'A & B <script>x</script>'\n---\n"
                           "## 目录\n\n- 第 1 章 范围\n- 第 2 章 判断\n\n---\n\n"
                           "# 综合摘要\n\n**决策问题** 该扩大试点吗？\n\n**研究判断** 先复核。\n\n"
                           "# 第 1 章 范围\n\n## 本章结论\n\n有限。\n\n## 证据边界\n\n缺数据。\n\n"
                           "# 第 2 章 判断\n\n## 对决策的含义\n\n暂缓。\n\n## 参考文献\n")
        self.assertIn("A &amp; B &lt;script&gt;", text)
        self.assertNotIn("<li>第 1 章 范围</li>", text)
        self.assertIn('id="sec-1"', text)
        self.assertIn('id="sec-3">第 1 章', text)
        self.assertIn('class="line judgment"', text)
        self.assertIn('href="#sec-5">证据边界', text)
        self.assertIn('href="#sec-6">下一章', text)
        self.assertIn("min-width:1500px", text)
        self.assertEqual(text.count('<section class="group">'), 4)
        self.assertFalse(html_errors(self.md, self.root))

    def test_custom_contents_and_short_reports_are_preserved(self):
        text = self.report("## 目录\n\n- 手写导读\n\n---\n\n# 正文\n\n实际内容。")
        self.assertIn("<li>手写导读</li>", text)
        self.report("## 范围\n\n### 检验\n\n## 假设\n\n### 成本")
        _, nav, *_ = render_body(self.md, self.root)
        self.assertEqual([len(g["children"]) for g in chapter_groups(nav)], [1, 1])
        self.report("无标题的短文。")
        self.assertFalse(html_errors(self.md, self.root))

    def test_labels_and_metrics_keep_citation_next_to_its_observation(self):
        (self.root / "data/citations.csv").write_text('id,title,url\n3,<img src=x>,https://example.test/a\n')
        text = self.report("# 综合摘要\n\n| 观察值 | 统计口径 | 证据与限制 |\n|---|---|---|\n"
                           "| 13% | 订单占比 | 实验组 13%。[3] |\n")
        self.assertIn('class="table-wrap metric-table"', text)
        self.assertIn('13%。<sup class="cite"><a href="#ref-3"', text)
        self.assertIn("&lt;img src=x&gt;", text)
        self.assertEqual(text.count('id="ref-3"'), 1)
        self.assertNotIn('src="https://cdn.', text)
        self.assertFalse(html_errors(self.md, self.root))

    def test_code_and_attributes_are_not_references(self):
        sample = '<code>a[1]</code><img alt="图[2]"><a href="x[3]">[4]</a>'
        markup, ids = link_citations(sample + '[5]')
        self.assertEqual(ids, {5})
        self.assertTrue(markup.startswith(sample))

    def test_inline_and_linked_originals_roundtrip_once_with_native_fallback(self):
        image = self.root / "images/a.png"
        linked = self.root / "images/长图.png"
        Image.new('RGB', (2, 2), 'red').save(image)
        Image.new('RGB', (2, 5), 'blue').save(linked)
        (self.root / 'data/figures.csv').write_text("local_path,status,title\nimages/a.png,已截图,<raw>\n")
        original = self.report("![原图](images/a.png)\n\n[长图](../images/长图.png)\n\n[网页](https://example.test)")
        self.assertIn("&lt;raw&gt;", original)
        export(self.root, self.portable)
        self.assertEqual(self.html.read_text(), original)
        markup = self.portable.read_text()
        doc = _Document(markup)
        self.assertEqual(len(doc.images), 2)
        self.assertEqual({b64decode(s.split(",", 1)[1]) for s in doc.images},
                         {image.read_bytes(), linked.read_bytes()})
        self.assertEqual(doc.ids["original-1"], 1)
        self.assertEqual(doc.ids["original-2"], 1)
        self.assertIn("#original-1", doc.links)
        self.assertIn("#original-2", doc.links)
        self.assertIn("https://example.test", doc.links)
        self.assertNotIn("../images/", markup)
        self.assertIn('class="linked-original"', markup)
        with self.assertRaises(ValueError):
            export(self.root, self.html)
        self.md.write_text('正文有变化。')
        with self.assertRaises(ValueError):
            export(self.root, self.portable)

    def test_export_blocks_escaped_image_paths_and_remote_assets(self):
        outside = self.root / "private.png"
        Image.new('RGB', (1, 1)).save(outside)
        (self.root / "images/link.png").symlink_to(outside)
        for src in ('../images/%2E%2E/private.png', '../images/link.png', 'file:///tmp/a.png',
                    '../images/missing.png', 'https://example.test/a.png'):
            with self.subTest(src=src), self.assertRaises(ValueError):
                embed_images(f'<body><img src="{src}"></body>', self.root)
        text = self.report("~~~mermaid\ngraph TD\nA-->B\n~~~\n")
        self.assertIn('src="https://cdn.', text)
        with self.assertRaisesRegex(ValueError, '依赖资源'):
            export(self.root, self.portable)

    @unittest.skipUnless(shutil.which("node"), "Node.js 未安装")
    def test_rendered_scripts_are_valid_javascript(self):
        markup = self.report("# 报告\n\n正文")
        scripts = re.findall(r"<script>(.*?)</script>", markup, re.DOTALL)
        self.assertTrue(scripts)
        subprocess.run(["node", "--check", "-"], input="\n".join(scripts), text=True, check=True)


if __name__ == '__main__':
    unittest.main()
