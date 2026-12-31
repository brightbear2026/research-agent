"""Cross-source checks from chapter evidence to the distributed report."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.test_analysis_review import plan, result
from tests.test_research_quality import recorded_chapter
from tools import analysis_review, delivery, export_report, independent_review, merge
from tools import render_html, semantic_review, workflow_policy

DEMO = Path(__file__).resolve().parents[1] / "examples/source-check"
MD = DEMO / "report/research_report.md"
HTML = MD.with_suffix(".html")


def check_threshold(browser, folder):
    """Only two distinct comparable readings may affect the accessible what-if control."""
    from playwright.sync_api import expect
    page = browser.new_page(viewport={"width": 1180, "height": 1020}, device_scale_factor=1.5,
                            locale="zh-CN", offline=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_content(HTML.read_text(encoding="utf-8"))
    page.wait_for_selector("body.ready")
    page.evaluate("document.fonts.ready")
    lab = page.locator(".threshold-lab")
    slider = lab.locator("input")
    expect(lab.locator(".trial-scale span")).to_have_count(2)
    def check_labels():
        labels = lab.locator(".trial-scale b")
        expect(labels).to_have_text(["86%", "92%"])
        left, right = labels.evaluate_all("""nodes => nodes.map(n => {
          const r = n.getBoundingClientRect();
          return {height:r.height, lineHeight:parseFloat(getComputedStyle(n).lineHeight),
                  left:r.left, right:r.right, bottom:r.bottom};
        })""")
        assert left["right"] < right["left"]
        for label in (left, right):
            assert label["height"] <= label["lineHeight"] + 1
            assert label["bottom"] <= lab.locator(".trial-scale").bounding_box()["y"] + 1
    check_labels()
    expect(slider).to_have_value("90")
    rule = page.locator(".line.threshold")
    rule.evaluate("el => el.scrollIntoView({block:'start'})")
    last = page.locator(".line.analysis").first.evaluate("el => el.getBoundingClientRect().bottom")
    page.screenshot(path=folder / "threshold.png", animations="disabled",
                    clip={"x": 0, "y": 0, "width": 1180, "height": min(last + 18, 1020)})
    slider.focus()
    for _ in range(4):
        page.keyboard.press("ArrowLeft")
    expect(slider).to_have_value("86")
    expect(lab).to_contain_text("全部读数都达到门槛")
    for _ in range(6):
        page.keyboard.press("ArrowRight")
    expect(slider).to_have_value("92")
    expect(lab).to_contain_text("相反判断")
    page.keyboard.press("ArrowRight")
    expect(lab).to_contain_text("全部读数都未达到门槛")
    expect(rule).to_contain_text("90%")
    expect(page.locator(".line.judgment")).to_contain_text("先不把自动派单推广到其他产线")
    lab.locator("button").click()
    expect(slider).to_have_value("90")
    expect(lab).to_contain_text("相反判断")
    page.set_viewport_size({"width": 390, "height": 844})
    check_labels()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".threshold-table").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    lab.evaluate("el => el.scrollIntoView({block:'center'})")
    lab.screenshot(path=folder / "threshold-mobile.png", animations="disabled")
    assert not errors, errors
    page.close()


def read(name):
    return json.loads((DEMO / name).read_text())


class SourceComparisonTests(unittest.TestCase):
    def setUp(self):
        self.brief = read("sources/delivery_brief.json")
        self.plan = self.brief["analysis_plan"]
        self.rule = self.plan["D1"]["decision_rule"]
        self.chapters = read("data/chapter_meta.json")
        self.rows = read("data/analysis_review.json")
        self.row = self.rows["D1"]
        self.obs = self.row["observations"]
        with (DEMO / "data/citations.csv").open() as stream:
            self.refs = list(csv.DictReader(stream))

    def evaluate(self):
        return analysis_review.evaluate(self.plan, self.rows, self.chapters, self.refs, cross_source=True)["D1"]

    def decision(self):
        return self.evaluate()["cross_source"]["decision"]

    def test_split_is_not_a_majority_vote(self):
        entry = self.evaluate()
        review = entry["cross_source"]
        self.assertEqual(review["shared"], [[0, 1], [2, 4]])
        self.assertIn("达到（与资料[1]同源）", analysis_review.render(entry))
        self.assertEqual(review["decision"]["independent"], 2)
        self.assertEqual(review["decision"]["range"], ["86%", "92%"])
        self.assertEqual(review["decision"]["status"], "split")
        self.assertEqual([r["excluded"] for r in review["decision"]["readings"]],
                         [[], [], [], ["basis"], ["period"]])
        self.row["preferred"] = "H1"
        self.row["counterevidence"] = "简报转载服务台记录。"
        with self.assertRaisesRegex(ValueError, "门槛两侧"):
            self.evaluate()

    def test_threshold_boundaries_and_no_averaging(self):
        for direction, values in (("at_least", {"86%":"met", "92%":"split", "92.01%":"missed"}),
                                  ("at_most", {"85.99%":"missed", "86%":"split", "92%":"met"})):
            for cutoff, status in values.items():
                with self.subTest(direction=direction, cutoff=cutoff):
                    self.rule.update(direction=direction, threshold=cutoff)
                    self.assertEqual(self.decision()["status"], status)
        text = analysis_review.render(self.evaluate())
        self.assertIn("不低于 86% 且低于 92%", text)
        self.assertIn("具体读数有分歧", text)
        self.assertNotIn("89%", text)

    def test_reprints_and_statements_cannot_confirm_a_result(self):
        self.rule["threshold"] = "80%"
        self.obs[2]["kind"] = "reported"
        self.assertEqual(self.decision()["status"], "reported")
        self.obs[2]["measure"]["scope"] = "二号线"
        self.assertEqual(self.decision()["status"], "single")
        self.rule["indicator"] = "首修完成率"
        self.assertEqual(self.decision()["status"], "missing")

    def test_figure_must_be_an_exact_source_value(self):
        for wrong in ("192%", "92个百分点", "92.5%", "约92%", "不低于92%", "84%至92%", "92%–94%",
                      "不足 92%", "低于92%", ">= 92%", "介于86%和92%之间", "92% ± 2%", "up to 92%",
                      "No more than 92%", "92% or higher", "86% to 92%", "92% to 94%"):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.chapters[0]["data_points"][0]["provenance"][0]["excerpt"] = wrong
                self.evaluate()

    def test_no_silent_omission_or_unverified_estimate(self):
        measure = self.obs[2].pop("measure")
        with self.assertRaisesRegex(ValueError, "context_only"):
            self.evaluate()
        self.obs[2]["context_only"] = "只登记为辅助线索。"
        self.assertEqual(self.decision()["status"], "single")
        self.assertIn("只登记为辅助线索。[3]", analysis_review.render(self.evaluate()))
        self.obs[2]["measure"] = measure
        with self.assertRaises(ValueError):
            self.evaluate()
        del self.obs[2]["context_only"]
        self.obs[2].update(kind="inference", effects={"H1":"?", "H2":"?"})
        with self.assertRaisesRegex(ValueError, "事实或来源自述"):
            self.evaluate()

    def test_different_units_and_wrong_denominator_are_not_converted(self):
        self.rule["threshold"] = "90个百分点"
        self.assertEqual(self.decision()["readings"][0]["excluded"], ["unit"])
        self.rule["threshold"] = "90%"
        self.rule["basis"] = "分母为当月已结单工单"
        self.assertEqual(self.decision()["status"], "single")
        for threshold in ("90", "90%至95%", "2026年", "低于90%", "", "1e3", None):
            self.rule["threshold"] = threshold
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                analysis_review.validate_plan(self.plan)

    def legacy(self):
        self.plan = plan()
        self.rows = result()
        self.obs = self.rows["D1"]["observations"]
        for obs in self.obs:
            obs["kind"] = "fact"
        self.chapters = [recorded_chapter(), recorded_chapter()]
        self.chapters[1]["chapter_id"] = "ch02"
        self.refs = [{"id":"1","url":"https://one.example/a","tier":"A"},
                     {"id":"2","url":"https://two.example/b","tier":"B"}]

    def test_one_pivotal_source_and_backward_compatibility(self):
        self.legacy()
        old = analysis_review.evaluate(self.plan, self.rows, self.chapters, self.refs)["D1"]
        self.assertNotIn("cross_source", old)
        entry = self.evaluate()
        self.assertEqual(entry["cross_source"]["pivotal"], [{"alternative":"H1","indexes":[1]}])
        current = analysis_review.render(entry)
        self.assertIn("若去掉[2]", current)
        self.assertIn("单一来源限制", current)
        self.assertNotIn("不足以排除", current)
        claim = entry["hypotheses"]["H1"]["claim"].rstrip("。")
        legacy_line = f"**关键证据** 若去掉[2]及其同源材料，现有证据就不足以排除“{claim}”。"
        old_text = "\n".join(legacy_line if line.startswith("**单一来源限制**") else line
                             for line in current.split("\n"))
        self.assertFalse(analysis_review.verify_visible({"D1": entry}, old_text))
        tampered = old_text.replace("若去掉[2]", "若去掉[1]")
        self.assertTrue(analysis_review.verify_visible({"D1": entry}, tampered))
        self.obs[0]["effects"]["H1"] = "-"
        self.assertFalse(self.evaluate()["cross_source"]["pivotal"])

    def test_opposing_evidence_needs_visible_reason(self):
        self.legacy()
        self.obs[0]["effects"]["H2"] = "-"
        with self.assertRaisesRegex(ValueError, "反证"):
            self.evaluate()
        self.rows["D1"]["counterevidence"] = "首期价格只覆盖试点，续签不再适用。"
        entry = self.evaluate()
        text = analysis_review.render(entry)
        self.assertIn("如何看待反证", text)
        self.assertTrue(analysis_review.verify_visible({"D1": entry}, text.replace("反证", "支持")))

    def test_reviewer_cannot_cherry_pick_a_side(self):
        records, contexts = independent_review._snapshot(DEMO, self.brief, decision="D1")
        form = {}
        semantic_review.prepare(form, records, contexts)
        row = form["decisions"]["D1"]
        self.assertEqual(row["context"]["must_review"], ["D1/1", "D1/2", "D1/3"])
        self.assertEqual(row["context"]["excluded_from_decision"], ["D1/4", "D1/5"])
        row.update(basis=["D1/1","D1/2"], reason="服务台记录达标", limit="需要复算", verdict="bounded")
        errors = {"errors":[], "warnings":[], "follow_up":[]}
        semantic_review.validate(form, records, contexts, [], errors, bool)
        self.assertTrue(any("D1/3" in e for e in errors["errors"]))

        row["basis"] += ["D1/3", "D1/4"]
        errors["errors"].clear()
        semantic_review.validate(form, records, contexts, [], errors, bool)
        self.assertTrue(any("basis" in e for e in errors["errors"]))
        row["basis"].pop()
        errors["errors"].clear()
        semantic_review.validate(form, records, contexts, [], errors, bool)
        self.assertFalse(errors["errors"])

    def test_exclusions_cannot_discriminate_or_count_as_counterevidence(self):
        self.rule["threshold"] = "85%"
        self.obs[2]["effects"] = {"H1": "+", "H2": "-"}
        self.obs[3]["effects"] = {"H1": "-", "H2": "+"}
        self.assertFalse(self.evaluate()["cross_source"]["tensions"])
        self.row["preferred"] = "H1"
        with self.assertRaisesRegex(ValueError, "排除"):
            self.evaluate()
        self.obs[3]["effects"] = {"H1": "?", "H2": "?"}
        self.assertEqual(self.decision()["status"], "met")

    def test_outline_and_scaffold_policy_cannot_be_silently_removed(self):
        cfg = workflow_policy.load_config()
        state = workflow_policy.initial_state("execution", cfg)
        state["phase"] = "outline"
        state, _ = workflow_policy.advance_state(state, cfg, root=DEMO, confirmed=True)
        self.assertTrue(state["outline_cross_source_review"])
        self.brief.pop("cross_source_review")
        check = independent_review.evaluate(DEMO, self.brief, state, "标准")
        self.assertIn("跨来源", check["errors"][0])
        self.rule["threshold"] = "75%"
        with self.assertRaisesRegex(ValueError, "与大纲"):
            analysis_review.load(DEMO, self.brief, self.chapters, self.refs, outline=state["outline_analysis_plan"])

    def test_real_merge_and_edit_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("data","sources","report"):
                (root / name).mkdir()
            (root / "sources/delivery_brief.json").write_text(json.dumps(self.brief))
            (root / "data/analysis_review.json").write_text(json.dumps(self.rows))
            (root / "report/_synthesis.md").write_text("# 综合摘要\n\n<!-- analysis:D1 -->\n")
            for chapter in self.chapters:
                draft = root / "report" / ("_draft_" + chapter["chapter_id"] + "_sample.md")
                draft.with_suffix(".meta.json").write_text(json.dumps(chapter))
                draft.write_text("# 试点\n\n" + "\n\n".join(
                    f"材料[[SRC|模拟|机构|来源|资料|2026|{s['url']}|2026|B]]。" for s in chapter["sources"]))
            with patch("sys.argv", ["merge.py", tmp]):
                self.assertEqual(merge.main(), 0)
            text = (root / "report/_assembled_report.md").read_text()
            entries = {"D1":self.evaluate()}
            self.assertFalse(analysis_review.verify_visible(entries, text))
            self.assertTrue(analysis_review.verify_visible(entries, text.replace("86%", "96%", 1)))
            self.assertIn("analysis_digest", json.loads((root / "data/claim_ledger.json").read_text()))

    def test_offline_example_matches_all_source_files(self):
        entry = self.evaluate()
        self.assertIn(analysis_review.render(entry), MD.read_text())
        for fact in entry["facts"]:
            source = DEMO / "records" / Path(fact["url"]).name
            self.assertEqual(fact["excerpt"], source.read_text().splitlines()[1])
        self.assertFalse(delivery.html_errors(MD, DEMO))
        page = HTML.read_text()
        self.assertEqual(export_report.embed_images(page, DEMO), page)
        self.assertNotIn("<script src", page)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "demo.html"
            render_html.render(MD, out, DEMO, render_html.TEMPLATE_DIR / "report.html.j2")
            self.assertEqual(HTML.read_bytes(), out.read_bytes())
