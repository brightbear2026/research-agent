"""Round trips with real accepted fixtures and no access to user projects."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import requires_chromium
from tests.test_benchmark import report, write
from tools import benchmark, field_trial as trial
from tools.delivery import fingerprint
from tools import analysis_review as analysis


class TrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.a, self.b = (self.root / name for name in ("old", "new"))
        for folder in (self.a, self.b):
            report(folder)
        self.change(self.b, "先做一笔小额续签试验，保留原合同。")
        self.plan = self.root / "plan.json"
        self.row = dict(id="T1", left="old", right="new", decision="D1", baseline="旧版私有标记",
                        candidate="改稿私有标记", design="edit", scope="同量同期限的续签单价")
        self.prepare()

    def change(self, folder, action):
        data = folder / "data"
        result = json.loads((data / "analysis_review.json").read_text())
        result["D1"]["action"] = action
        write(data / "analysis_review.json", result)
        brief = json.loads((folder / "sources/delivery_brief.json").read_text())
        snap, chapters, refs = benchmark.compare._snapshot(folder)
        entries = analysis.load(folder, brief, chapters, refs)
        write(data / "claim_ledger.json", {"analysis_digest": analysis.digest(entries)})
        md = folder / "report/research_report.md"
        md.write_text("---\ntitle: 合同试点\ndata_cutoff_date: "
                      + snap["cutoff"] + "\n---\n" + analysis.render(entries["D1"]))
        qc = json.loads((data / "qc_debt.json").read_text())
        write(data / "qc_debt.json", dict(qc, delivery_digest=fingerprint(folder)))

    def prepare(self):
        write(self.plan, {"cases": [self.row]})
        self.cases = trial.load_plan(self.plan)
        self.key, self.form, self.packet = trial.prepare(self.cases)
        self.form.update(reviewer="审阅人甲", mode="self")

    def rate(self, grade="B"):
        sides = self.packet["cases"][0]["sides"]
        self.note = self.form["cases"]["T1"]["ratings"]["decision"]
        self.note.update(choice=grade, reason="对照行动条件。", A=sides["A"]["analysis"]["action"],
                         B=sides["B"]["analysis"]["action"])

    def score(self):
        return trial.score(self.cases, self.key, self.form)

    def test_hidden_order_and_unmask_both_ways(self):
        for swap in (False, True):
            with patch.object(trial, "reverse_order", return_value=swap):
                self.prepare()
            self.rate()
            body = trial.html(self.packet)
            form = json.dumps(self.form, ensure_ascii=False)
            for private in ("旧版私有标记", "改稿私有标记", str(self.root)):
                self.assertNotIn(private, body + form)
            for side in ("left", "right"):
                self.assertNotIn(f'"{side}"', form)
            data = self.score()
            group = data["groups"]["edit"]
            self.assertEqual(group["decision"]["left" if swap else "right"], 1)
            self.assertEqual(group["clarity"]["pending"], 1)
            self.assertIn("改稿私有标记", trial.html(data))
            self.assertNotIn(str(self.root), trial.html(data))

    def test_changed_inputs_invalidate_key_and_form(self):
        self.rate()
        self.change(self.b, "先核对签约日期，暂缓续约。")
        self.cases = trial.load_plan(self.plan)
        with self.assertRaises(ValueError):
            self.score()
        self.prepare()
        self.key["order"]["T1"] = not self.key["order"]["T1"]
        with self.assertRaises(ValueError):
            self.score()

    def test_no_changed_subquestions_in_existing_benchmark(self):
        original = benchmark.compare._arm
        def arm(root, corpus, decision):
            data = original(root, corpus, decision)
            if root == self.b:
                data["review"]["checks"] = [{"id": "Q1", "question": "新增问题"}]
            return data
        with patch.object(benchmark.compare, "_arm", side_effect=arm), self.assertRaisesRegex(ValueError, "子问题"):
            benchmark.prepare(self.a, self.b, "D1")

    def test_changed_scopes_and_duplicate_questions_fail(self):
        for row in (self.row, dict(self.row, id="T2", right="old", left="new")):
            write(self.plan, {"cases": [self.row, row]})
            with self.assertRaises(ValueError):
                trial.load_plan(self.plan)
        for k, val in (("scope", " "), ("design", "custom"), ("id", "../folder")):
            write(self.plan, {"cases": [dict(self.row, **{k:val})]})
            with self.assertRaises(ValueError):
                trial.load_plan(self.plan)

    def test_stale_or_invisible_passage_is_rejected(self):
        md = self.b / "report/research_report.md"
        md.write_text(md.read_text().replace("一笔小额", "一笔大额"))
        with self.assertRaises(ValueError):
            trial.load_plan(self.plan)
        record = self.b / "data/qc_debt.json"
        write(record, dict(json.loads(record.read_text()), delivery_digest=fingerprint(self.b)))
        with self.assertRaises(ValueError):
            trial.load_plan(self.plan)

    def test_mismatched_quotes_and_incomplete_verdicts(self):
        self.rate()
        for field, val in (("A", self.note["B"]), ("B", ""), ("reason", " "), ("choice", "excellent")):
            saved = self.note[field]
            self.note[field] = val
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.score()
            self.note[field] = saved
        self.form["cases"]["T1"]["ratings"].pop("domain")
        with self.assertRaises(ValueError):
            self.score()

    def test_archive_and_original_are_not_pooled(self):
        self.rate("tie")
        notes = list(self.form["cases"]["T1"]["facts"]["A"].values())
        notes[0].update(basis="archive", result="supported", reason="核对存档")
        notes[1].update(basis="original", result="contradicted", reason="数字不同", checked_on="2026-12-26",
                        version_on="2026-12-12")
        result = self.score()
        side = "right" if self.key["order"]["T1"] else "left"
        metrics = result["cases"][0]["sides"][side]["audit"]
        self.assertEqual(metrics["accuracy"], benchmark.rate(0, 1))
        self.assertEqual(metrics["archive_support"], benchmark.rate(1, 1))
        self.assertEqual(metrics["dated_coverage"]["n"], 0)
        self.assertIn("冲突", trial.html(result))
        notes[1]["finding"] = "不是原句"
        with self.assertRaises(ValueError):
            self.score()

    def test_edit_cannot_change_observation_set(self):
        real = benchmark.prepare
        def with_extra(*args):
            data = real(*args)
            data["sides"]["right"]["analysis"]["facts"].pop()
            return data
        with patch.object(benchmark, "prepare", side_effect=with_extra), self.assertRaises(ValueError):
            trial.load_plan(self.plan)

    def test_no_self_comparison_win_or_reused_output(self):
        report(self.b)
        self.prepare()
        self.rate()
        with self.assertRaises(ValueError):
            self.score()
        for folder in (self.a / "out", self.b, self.root, self.root / "old" / ".." / "old" / "trial"):
            with self.assertRaises(ValueError):
                trial.check_out(self.cases, folder)

    def test_no_automatic_grade_and_html_escapes_review(self):
        self.form["reviewer"] = '<script>alert(42)</script>'
        result = self.score()
        html = trial.html(result)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("未核对原文", html)
        self.assertEqual(result["groups"]["edit"]["domain"]["pending"], 1)
        self.assertEqual(result["groups"]["edit"]["domain"]["right"], 0)

    def test_old_fact_review_is_bound_and_attributed(self):
        data = benchmark.prepare(self.a, self.b, "D1")
        prior = benchmark.review_form(data)
        prior["reviewer"] = "旧档案复核者"
        f = next(iter(prior["sides"]["left"]["facts"].values()))
        f.update(basis="original", checked_on="2026-10-02", version_on="2026-09-20",
                 reason="已核对续签记录", result="supported")
        write(self.root / "prior.json", prior)
        self.row.update(design="archive", fact_review="prior.json")
        self.prepare()
        self.assertEqual(self.form["cases"]["T1"]["facts"], {})
        self.assertNotIn("旧档案复核者", trial.html(self.packet))
        data = self.score()
        self.assertIn("旧档案复核者", trial.html(data))
        self.assertEqual(data["cases"][0]["sides"]["left"]["audit"]["accuracy"]["n"], 1)
        self.form["cases"]["T1"]["facts"] = {"A": "replace"}
        with self.assertRaises(ValueError):
            self.score()
        self.change(self.b, "本轮不采用任何续约建议。")
        with self.assertRaises(ValueError):
            trial.load_plan(self.plan)

    def test_cli_roundtrip_and_no_writes_to_reports(self):
        packet, result = self.root / "packet", self.root / "result"
        sources = {p:p.read_bytes() for base in (self.a, self.b) for p in base.rglob("*") if p.is_file()}
        trial.main(["prepare", "--plan", str(self.plan), "--out", str(packet)])
        form = trial.read(packet / "trial-form.json")
        form.update(mode="peer", reviewer="评阅者")
        write(self.root / "trial-review.json", form)
        trial.main(["score", "--plan", str(self.plan), "--key", str(packet / "trial-key.json"),
                    "--review", str(self.root / "trial-review.json"), "--out", str(result)])
        self.assertEqual(set(p.name for p in result.iterdir()), {"trial-result.html","trial-result.json"})
        self.assertEqual(sources, {p:p.read_bytes() for base in (self.a, self.b)
                                   for p in base.rglob("*") if p.is_file()})

    def test_modes_and_missing_answers(self):
        self.form.update(mode="guess")
        with self.assertRaises(ValueError):
            self.score()
        self.form.update(mode="peer")
        self.form["cases"].clear()
        with self.assertRaises(ValueError):
            self.score()

    def test_second_question_in_distinct_design_has_separate_totals(self):
        other_a, other_b = self.root / "third", self.root / "fourth"
        for folder in (other_a, other_b):
            report(folder, question="是否适合扩大到其他地区？")
        write(self.plan, {"cases": [self.row, dict(self.row, left="third", right="fourth",
                                                   id="T2", design="rebuild")]})
        self.cases = trial.load_plan(self.plan)
        self.key, self.form, self.packet = trial.prepare(self.cases)
        self.form.update(reviewer="作者", mode="self")
        self.rate("tie")
        data = self.score()
        self.assertEqual(data["groups"]["edit"]["decision"]["tie"], 1)
        self.assertEqual(data["groups"]["rebuild"]["decision"]["pending"], 1)
        self.assertEqual(data["groups"]["rebuild"]["decision"]["tie"], 0)

    @requires_chromium
    def test_offline_reader_and_results_on_mobile_and_desktop(self):
        from playwright.sync_api import sync_playwright, expect
        from tools.browser_runtime import launch_chromium
        self.rate("tie")
        with sync_playwright() as pw:
            browser = launch_chromium(pw)
            try:
                for data in (self.packet, self.score()):
                    page = browser.new_page(offline=True)
                    page.set_content(trial.html(data))
                    for width in (1280, 375):
                        page.set_viewport_size({"width":width, "height":820})
                        page.locator("nav a").first.click()
                        expect(page.locator("#T1 h2")).to_be_visible()
                        for summary in page.locator("summary").all():
                            if not summary.evaluate("e => e.parentElement.open"):
                                summary.click()
                        expect(page.locator(".fact").first).to_be_visible()
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    page.close()
            finally:
                browser.close()
