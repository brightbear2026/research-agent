"""Static HTML checks and a content-bound record of strict delivery acceptance."""
from __future__ import annotations

from collections import Counter
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

if __package__:
    from .terminology import structured
else:
    from terminology import structured


class _Document(HTMLParser):
    def __init__(self, markup: str):
        super().__init__()
        self.ids: Counter[str] = Counter()
        self.links: list[str] = []
        self.images: list[str] = []
        self.parts: list[str] = []
        self.ignored = 0
        self.feed(markup)
        self.close()
        self.text = re.sub(r"\s+", "", "".join(self.parts))

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag in ("script", "style", "head", "template", "noscript"):
            self.ignored += 1
        if self.ignored:
            return
        if fields.get("id"):
            self.ids[fields["id"]] += 1
        if tag == "a" and fields.get("href"):
            self.links.append(fields["href"])
        if tag == "img":
            self.images.append(fields.get("src") or "")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "template", "noscript"):
            self.ignored = max(0, self.ignored - 1)

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def _local_images(doc: _Document, html: Path, root: Path):
    # Long screenshots can be linked as originals instead of embedded inline.
    originals = [link for link in doc.links if unquote(link).startswith("../images/")]
    for src in doc.images + originals:
        if src.startswith(("data:", "http://", "https://", "//")):
            continue
        path = (html.parent / unquote(urlsplit(src).path)).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"HTML 图片缺失、为空或越界：{src[:150]}")
        yield path


def html_errors(md: Path, root: Path) -> list[str]:
    """Check static content, not browser layout, scripts or remote connectivity."""
    if __package__:
        from .render_html import render_body
    else:
        from render_html import render_body
    html = md.with_suffix(".html")
    if not html.is_file():
        return ["HTML 未生成，请运行 render_html.py"]
    problems = []
    try:
        markup = html.read_text(encoding="utf-8")
        actual = _Document(markup)
        if not actual.text:
            return ["HTML 正文为空"]
        meta, nav, body, refs, _ = render_body(md, root)
        expected = _Document(body)
        # Geometry carries meaning. A swapped band or a shortened column leaves text intact.
        visuals = r'<figure class="report-visual".*?</figure>'
        if re.findall(visuals, body, re.S) != re.findall(visuals, markup, re.S):
            problems.append("HTML 图解与原始数据表不一致，请重新渲染")
        if not expected.text or expected.text not in actual.text:
            problems.append("HTML 与 Markdown 正文不一致，请重新渲染")
        title = re.sub(r"\s+", "", str(meta.get("title") or ""))
        if title and title not in actual.text:
            problems.append("HTML 报告标题未同步")
        bibliography = _Document(refs)
        if refs and bibliography.text not in actual.text:
            problems.append("HTML 参考文献缺失或未同步")
        if Counter(expected.images) - Counter(actual.images):
            problems.append("HTML 未保留正文图片")
        needed = expected.links + bibliography.links + ["#" + row["id"] for row in nav]
        if Counter(needed) - Counter(actual.links):
            problems.append("HTML 缺少正文、目录或参考文献中的链接")
        broken = {unquote(a[1:]) for a in actual.links if a.startswith("#") and len(a) > 1
                  and actual.ids[unquote(a[1:])] != 1}
        if broken:
            problems.append(f"HTML 跳转目标缺失或重复：{sorted(broken)[:8]}")
        list(_local_images(actual, html, root))
    except (OSError, ValueError) as exc:
        problems.append(f"HTML 核验失败：{exc}")
    return problems


# Only delivered files and QC inputs. Do not include the mutable workflow,
# timing, quality scorecard or QC results in their own fingerprint.
INPUTS = (
    "report/research_report.md", "report/research_report.html", "report/_assembled_report.md",
    "data/claim_ledger.json", "data/chapter_meta.json", "data/citations.csv",
    "data/figures.csv", "data/diagram_manifest.csv", "data/source_data.csv",
    "evidence/evidence_matrix.csv", "evidence/controversy_matrix.csv", "evidence/research_gaps.md",
    "data/analysis_review.json", "sources/delivery_brief.json", "data/paper_list.csv", "data/paper_verification.json",
)


def fingerprint(root: Path) -> str:
    root = root.resolve()
    html = root / "report/research_report.html"
    paths = {root / rel for rel in INPUTS}
    rates = root / "data/rate_checks.json"
    if rates.is_symlink() or not rates.resolve().is_relative_to(root):
        raise ValueError("比例复算输入须为课题内的普通文件")
    if rates.is_file():
        paths.add(rates)
    model = root / "data/visual_model.json"
    if model.is_file() or model.is_symlink():
        paths.add(model)
    # Earlier reports never included their free-form notes in the delivery digest.
    glossary = root / "data/glossary.md"
    if not glossary.resolve().is_relative_to(root):
        raise ValueError("术语表位于课题目录外")
    if glossary.is_file() and structured(glossary.read_text(encoding="utf-8-sig")):
        paths.add(glossary)
    # Preserve old acceptance digests when the project has never recorded a review.
    review = root / "data/independent_review.json"
    if review.is_symlink():
        raise ValueError("评审记录不能是符号链接")
    if review.is_file():
        paths.add(review)
    if html.is_file():
        doc = _Document(html.read_text(encoding="utf-8"))
        paths.update(_local_images(doc, html, root))
    digest = hashlib.sha256()
    # A modified source draft must invalidate the receipt, even with an unchanged final report.
    brief = root / "sources/delivery_brief.json"
    if brief.is_file() and brief.resolve().is_relative_to(root):
        try:
            config = json.loads(brief.read_text(encoding="utf-8"))
        except ValueError:
            config = {}
        if isinstance(config, dict) and config.get("research_policy") == "adaptive":
            for pattern in ("_draft_ch*.md", "_draft_ch*.meta.json", "_synthesis.md"):
                paths.update((root / "report").glob(pattern))
    # Only the revision history is stable across stage transitions. Ignore running telemetry.
    state_path = root / ".research-workflow.json"
    if state_path.is_file():
        if state_path.is_symlink() or not state_path.resolve().is_relative_to(root):
            raise ValueError("工作流状态越界")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("工作流状态无效")
        if state.get("research_revisions"):
            digest.update(json.dumps(state["research_revisions"], sort_keys=True).encode())
    for path in sorted(paths):
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"交付文件越界：{path.name}")
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        if not path.is_file():
            digest.update(b"absent\0")
            continue
        with path.open("rb") as f:
            digest.update(hashlib.file_digest(f, "sha256").digest())
    return digest.hexdigest()


def acceptance(root: Path) -> tuple[str, dict]:
    """A diagnostic check, stale snapshot or another report cannot unlock delivery."""
    try:
        record = json.loads((root / "data/qc_debt.json").read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("strict") is not True:
            return "qc_required", {}
        if record.get("core_passed") is not True or record.get("exit_code") != 0:
            return "qc_failed", {}
        if not record.get("delivery_digest"):
            return "qc_required", {}
        try:
            if record["delivery_digest"] != fingerprint(root):
                return "qc_stale", {}
        except (OSError, ValueError):
            return "qc_stale", {}
        return "accepted", record
    except (OSError, ValueError):
        return "qc_required", {}
