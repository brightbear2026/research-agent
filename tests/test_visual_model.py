import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from tools import delivery, export_diagrams as export, merge, qc, visual_model as vm


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/service-delivery"
BODY = "**视图** overview[1]\n\n**视图** incident[2]\n"
REFS = {"1", "2"}


class ViewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "study"
        (self.root / "data").mkdir(parents=True)
        (self.root / "report").mkdir()
        self.path = self.root / vm.MODEL
        self.model = json.loads((EXAMPLE / vm.MODEL).read_text(encoding="utf-8"))
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.model, ensure_ascii=False), encoding="utf-8")

    def test_merge_with_real_citation_tags_and_ledger(self):
        draft = self.root / "report/_draft_ch01_intro.md"
        text = BODY
        for n in REFS:
            tag = f"[[SRC|网页|机构|文档{n}|官网|2025-01-01|https://example.com/{n}|2026-01-01|A]]"
            text = text.replace(f"[{n}]", tag)
        draft.write_text("# 第一章\n\n"+text, encoding="utf-8")
        with patch("sys.argv", ["merge.py", str(self.root)]):
            self.assertEqual(merge.main(), 0)
        baseline = self.root / "report/_assembled_report.md"
        md = baseline.read_text(encoding="utf-8")
        self.assertNotIn(vm.MARKER, md)
        self.assertEqual(vm.verify(self.root, md, REFS), 2)
        ledger = self.root / "data/claim_ledger.json"
        self.assertEqual(len(json.loads(ledger.read_text(encoding="utf-8"))["visual_rows"]), 2)
        report = qc.Report()
        self.assertIsNotNone(qc.check_claim_ledger(report, md, ledger, True, baseline, root=self.root))
        self.assertFalse(report.errors)
        self.path.unlink()
        qc.check_claim_ledger(report, md, ledger, True, baseline, root=self.root)
        self.assertIn("图形模型", str(report.errors))

    def test_shared_label_propagates_and_invalidates_delivery(self):
        before = delivery.fingerprint(self.root)
        self.model["nodes"]["gateway"] = "报障网关"
        self.save()
        self.assertNotEqual(before, delivery.fingerprint(self.root))
        md = vm.expand(self.root, BODY, REFS)
        views = list(vm.relations(md, REFS))
        self.assertEqual(views[0].rows[2][:3], views[1].rows[0][:3])
        self.assertEqual(views[1].rows[0][1], "报障网关")
        with self.assertRaisesRegex(ValueError, "不一致"):
            vm.verify(self.root, md.replace("报障网关", "第二网关"), REFS)

    def test_dropped_or_duplicate_view(self):
        for body in (BODY.split("\n\n")[0], BODY+"\n"+BODY):
            with self.assertRaisesRegex(ValueError, "一次"):
                vm.expand(self.root, body, REFS)

    def test_unknown_source_or_id(self):
        for body in (BODY.replace("overview", "other"), BODY.replace("[1]", ""), BODY.replace("[1]", "[4]")):
            with self.assertRaises(ValueError):
                vm.expand(self.root, body, REFS)

    def test_required_node_and_direction(self):
        self.model["views"]["incident"]["requires"].append("desk")
        self.save()
        with self.assertRaisesRegex(ValueError, "必要节点"):
            vm.load(self.root)
        self.model["views"]["incident"]["requires"].pop()
        self.model["edges"]["receipt"][0:2] = ["terminal", "gateway"]
        self.save()
        with self.assertRaisesRegex(ValueError, "反向"):
            vm.load(self.root)

    def test_reject_invalid_labels_duplicate_keys_and_invalid_references(self):
        for label in ("派单服务", "网|关", "a\nb", None, 12):
            self.model["nodes"]["desk"] = label
            self.save()
            with self.assertRaises(ValueError):
                vm.load(self.root)
        self.path.write_text('{"a":1,"a":2}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重复"):
            vm.load(self.root)
        self.model["nodes"]["desk"] = "终端"
        self.model["edges"]["manual"][0] = "unknown"
        self.save()
        with self.assertRaisesRegex(ValueError, "已登记节点"):
            vm.load(self.root)

    def test_no_model_leaves_examples_unchanged(self):
        self.path.unlink()
        body = "~~~md\n" + BODY + "~~~\n\n> **视图** overview[1]\n"
        self.assertEqual(vm.expand(self.root, body, REFS), body)
        with self.assertRaises(ValueError):
            vm.expand(self.root, BODY, REFS)

    def test_export_cited_editable_shapes_without_renderer_or_model(self):
        self.path.unlink()
        for rel in ("report/research_report.md", "data/citations.csv"):
            shutil.copy(EXAMPLE / rel, self.root / rel)
        dest = self.root / "figures"
        with patch.object(export, "find_d2", side_effect=AssertionError):
            self.assertEqual(export.export(self.root, dest), 4)
        self.assertFalse(list(dest.glob("*.png")))
        data = json.loads((dest/"index.json").read_text(encoding="utf-8"))
        self.assertEqual([x["id"] for x in data[-1]["sources"]], ["4", "5"])
        pages = ET.parse(dest / "diagrams.drawio").findall("diagram")
        self.assertEqual(len(pages), 4)
        for meta, page in zip(data, pages, strict=True):
            cells = {c.get("id"): c for c in page.iter("mxCell")}
            edges = [c for k,c in cells.items() if k.startswith("e")]
            self.assertEqual(len(edges), len(meta["rows"]))
            for cell, row in zip(edges, meta["rows"], strict=True):
                names = [cells[cell.get(k).replace("life", "n")].get("value") for k in ("source", "target")]
                self.assertEqual(names, row[:2])
        self.assertIn("endArrow=none", cells["e2"].get("style"))
        self.assertIn(" -- ", (dest/"figure-04.d2").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "已存在"):
            export.export(self.root, dest)

    def test_no_partial_export_on_failure(self):
        dest = self.root / "figures"
        with patch.object(export, "find_d2", return_value=None), self.assertRaisesRegex(ValueError, "D2"):
            export.export(EXAMPLE, dest, render=True)
        with patch.object(export, "find_d2", return_value="d2"), \
                patch.object(export, "_render", side_effect=ValueError("interrupted")), \
                self.assertRaisesRegex(ValueError, "interrupted"):
            export.export(EXAMPLE, dest, render=True)
        self.assertFalse(dest.exists())

    def test_missing_source_fails_before_export(self):
        shutil.copy(EXAMPLE / "report/research_report.md", self.root / "report")
        (self.root/"data/citations.csv").write_text("id,title\n1,demo\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "未登记"):
            export.export(self.root, self.root/"out")

    def test_diagram_text_is_quoted(self):
        self.assertEqual(export._quote("A's $x"), "'A''s $x'")
        with self.assertRaises(ValueError):
            export._quote("bad\nshape")
