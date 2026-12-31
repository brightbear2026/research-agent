import csv
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

from tools import analysis_review, benchmark, blind_trial, compare_analysis
from tools.delivery import fingerprint
from tests.test_benchmark import write

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class TrialTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "results"
        protocol = json.loads((EXAMPLES / "account-review/protocol.json").read_text())
        protocol["model"] = "synthetic"
        write(self.root / "protocol.json", protocol)
        (self.root/"question.md").write_text("题目")
        for arm in blind_trial.ARMS:
            sub = self.root / arm
            sub.mkdir()
            write(sub / "run.json", {"model":"synthetic", "controls":blind_trial.digest(["题目", protocol]),
                                     "status":"completed","tokens":10,"seconds":2,"tool_calls":0})
            (sub / "report.md").write_text("具名原文" + str(ord(arm)))

    def fill(self):
        key, blind, form = blind_trial.prepare(self.root, self.out)
        self.assertNotIn("synthetic", json.dumps(blind))
        self.assertNotIn("order", form)
        form["reviewer"] = "模拟评审"
        for name, item in form["items"].items():
            item.update(critical_error=False, reason="示例")
            for grade in item["grades"].values():
                grade.update(grade="met", excerpt=blind["reports"][name], reason="测试用")
        self.save(form)
        return key, form

    def save(self, form):
        write(self.out / "blind-review.json", form)

    def test_native_report_needs_no_qc_receipt(self):
        self.fill()
        result = blind_trial.assess(self.root, self.out)
        self.assertTrue(result["comparable"])
        self.assertEqual(result["design"], "prompt")
        with self.assertRaisesRegex(ValueError, "空目录"):
            blind_trial.prepare(self.root, self.out)

    def test_changed_manuscript_or_review_invalid(self):
        key, form = self.fill()
        name = next(iter(key["order"]))
        item = form["items"][name]
        item["critical_error"] = True
        self.save(form)
        self.assertFalse(blind_trial.assess(self.root, self.out)["comparable"])
        item["grades"]["mechanism"]["excerpt"] = "虚构摘录"
        self.save(form)
        with self.assertRaisesRegex(ValueError, "摘录"):
            blind_trial.assess(self.root, self.out)
        (self.root / "A/report.md").write_text("其他版本")
        with self.assertRaisesRegex(ValueError, "变化"):
            blind_trial.assess(self.root, self.out)

    def test_no_anonymous_default_model_or_silent_material_change(self):
        self.assertRaises(ValueError, blind_trial.controls, EXAMPLES / "account-review")
        (self.root/"question.md").write_text("另一个问题")
        with self.assertRaisesRegex(ValueError, "设置不一致"):
            blind_trial.prepare(self.root, self.out)

    def test_controls_must_match(self):
        for f in ("model", "controls"):
            path = self.root / "A/run.json"
            run = json.loads(path.read_text())
            write(path, run | {f:"different"})
            with self.assertRaisesRegex(ValueError, "设置不一致"):
                blind_trial.prepare(self.root, self.out)
            write(path, run)

    def test_no_grade_for_failure_overrun_or_unknown_usage(self):
        for arm, change in zip(blind_trial.ARMS, [{"seconds":None},{"tokens":99999},{"status":"failed","reason":"超时"}]):
            path = self.root / arm / "run.json"
            write(path, json.loads(path.read_text()) | change)
        _, form = self.fill()
        self.assertEqual(len(form["items"]), 2)
        result = blind_trial.assess(self.root, self.out)
        self.assertFalse(result["comparable"])
        self.assertFalse(any(row["within_budget"] for row in result["results"].values()))
        self.assertNotIn("review", result["results"]["C"])

    def test_unsafe_report_path(self):
        path = self.root / "B/report.md"
        path.unlink()
        path.symlink_to(self.root / "A/report.md")
        with self.assertRaises(ValueError):
            blind_trial.snapshot(self.root)

    def test_threshold_change_is_not_a_method_gain(self):
        # Real example evidence, synthetic acceptance records as in test_benchmark.
        for arm, threshold in [("left","90%"), ("right","85%")]:
            root = self.root / arm
            copytree(EXAMPLES / "source-check", root)
            path = root / "sources/delivery_brief.json"
            brief = json.loads(path.read_text())
            brief["analysis_plan"]["D1"]["decision_rule"]["threshold"] = threshold
            write(path, brief)
            chapters = json.loads((root / "data/chapter_meta.json").read_text())
            with (root/"data/citations.csv").open(encoding="utf-8-sig") as handle:
                entries = analysis_review.load(root, brief, chapters, list(csv.DictReader(handle)))
            write(root / "data/claim_ledger.json", {"analysis_digest":analysis_review.digest(entries)})
            (root/"report/research_report.md").write_text("---\ntitle: 试点\ndata_cutoff_date: 2026-12-01\n---\n"
                                                         + analysis_review.render(entries["D1"]))
            write(root/"data/qc_debt.json", {"strict":True,"exit_code":0,"core_passed":True,
                                             "delivery_digest":fingerprint(root),"summary":{"warnings":0}})
        with self.assertRaisesRegex(ValueError, "门槛"):
            benchmark.prepare(self.root/"left", self.root/"right", "D1")

    def test_no_missing_or_reversed_rules(self):
        def entry(direction):
            return {"cross_source":{"decision":{"rule":{"direction":direction}}}}
        compare_analysis.same_rule({}, {})
        for right in ({}, entry("at_most")):
            with self.assertRaisesRegex(ValueError, "门槛"):
                compare_analysis.difference(entry("at_least"), right)
