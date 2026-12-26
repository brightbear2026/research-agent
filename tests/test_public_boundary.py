"""Catch forced staging of local archives as well as missing ignore rules."""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSTATION_FILES = {"tools/sync_to_obsidian.sh", ".claude/.write-test"}
LOCAL_FILES = {
    "trial-plan.json", "trial-reader.html", "trial-key.json", "trial-form.json",
    "trial-review.json", "trial-result.json", "trial-result.html",
    "glossary.local.md", "independent_review.json", "independent_review.previous.json",
    "research_watch.json", "research-memory.html", "research-index.html",
    "prior_research.md", ".research-workflow.json", "research-benchmark.html",
    "research-benchmark.json", "benchmark-review.json", "benchmark-review-template.json",
}


@unittest.skipUnless((ROOT / ".git").exists(), "仅在 Git 工作树内检查公开边界")
class PublicBoundaryTests(unittest.TestCase):
    def test_no_tracked_archive_or_personal_watch(self):
        files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
        private = [f for f in files if f in WORKSTATION_FILES or Path(f).match("independent_review*.json") or (Path(f).name in LOCAL_FILES and f != "templates/research-index.html") or
                   set(Path(f).parts) & {"projects", "deliverables", ".research-memory"}]
        self.assertEqual(private, [], "仓库包含本地研究材料，请在发布前核对暂存区")

    def test_generated_files_are_ignored_even_outside_projects(self):
        paths = [*WORKSTATION_FILES, "projects/test/report/report.md", "deliverables/test/result.json",
                 "other/.research-memory/state.json", *[f"other/{name}" for name in LOCAL_FILES]]
        ignored = subprocess.check_output(["git", "check-ignore", "--no-index", *paths], cwd=ROOT, text=True)
        self.assertEqual(set(ignored.splitlines()), set(paths))
