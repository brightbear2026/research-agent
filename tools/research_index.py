#!/usr/bin/env python3
"""Build a portable, read-only index of final reports and their evidence.

uv run python tools/research_index.py [--projects projects] [--out projects/research-index.html]
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from urllib.parse import quote, urlsplit

from markdown_it import MarkdownIt

if __package__:
    from .delivery import acceptance
    from .research_quality import role_note
    from .render_html import TEMPLATE_DIR, split_frontmatter
    from .source_identity import canonical_url_key, independent_source_groups
else:
    from delivery import acceptance
    from research_quality import role_note
    from render_html import TEMPLATE_DIR, split_frontmatter
    from source_identity import canonical_url_key, independent_source_groups

MD = MarkdownIt("commonmark", {"html": True}).enable("table")
CITE = re.compile(r"\[(\d{1,4})\]")
SECTION_END = re.compile(r"^(?:目录|参考文献|参考资料|参考来源|引用来源|来源清单)$")
CHAPTER_PREFIX = re.compile(
    r"^(?:第\s*[\d一二三四五六七八九十]+\s*章|[一二三四五六七八九十]+、|ch\d+\b)[\s·：:|｜]*", re.I
)


def plain(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value).strip()


def items(value) -> list:
    return value if isinstance(value, list) else []


def strings(value) -> list[str]:
    values = value if isinstance(value, list) else [value]
    return list(dict.fromkeys(plain(s) for s in values if plain(s)))


def web_url(raw) -> str:
    url = plain(raw)
    if re.search(r'[\x00-\x20<>"\\]', url):
        return ""
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ("https", "http") and parsed.hostname and parsed.username is None:
            return url
    except ValueError:
        pass
    return ""


def read_json(path: Path, warnings: list[str], default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as exc:
        warnings.append(f"{path.name} 无法读取（{type(exc).__name__}）")
        return default


def unique_map(rows, key: str, warnings: list[str]) -> dict:
    """Duplicate identifiers are ambiguous. Leave references unresolved."""
    result, duplicates = {}, set()
    for row in items(rows):
        if not isinstance(row, dict) or not (ident := plain(row.get(key))):
            continue
        if ident in result:
            duplicates.add(ident)
        result[ident] = row
    if duplicates:
        warnings.append(f"{key} 重复，跳过 {len(duplicates)} 个编号")
        for ident in duplicates:
            del result[ident]
    return result


class Headings(HTMLParser):
    """Link only to headings actually present in the sibling HTML."""

    def __init__(self):
        super().__init__()
        self.anchors = {}
        self.chapter_anchors = {}
        self.tag = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3"):
            self.tag, self.anchor, self.parts = tag, dict(attrs).get("id"), []

    def handle_data(self, data):
        if self.tag:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == self.tag:
            title = "".join(self.parts).strip()
            self.anchors[title] = self.anchor if title not in self.anchors else None
            if self.anchor and CHAPTER_PREFIX.match(title):
                key = self.chapter_key(title)
                self.chapter_anchors[key] = self.anchor if key not in self.chapter_anchors else None
            self.tag = ""

    @staticmethod
    def chapter_key(title):
        title = unicodedata.normalize("NFKC", CHAPTER_PREFIX.sub("", title))
        return re.sub(r'[\s"“”]', "", title).replace("–", "-")

    def chapter_anchor(self, title):
        return self.anchors.get(title) or self.chapter_anchors.get(self.chapter_key(title))


class Bibliography(HTMLParser):
    """Some older standalone reports have only the original numbered bibliography."""

    def __init__(self):
        super().__init__()
        self.rows, self.current = [], None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "li" and (match := re.fullmatch(r"ref-(\d+)", fields.get("id") or "")):
            self.current = {"id": match[1], "title": ""}
        if self.current and tag == "a" and "url" not in self.current:
            self.current["url"] = fields.get("href") or ""

    def handle_data(self, data):
        if self.current and data != self.current.get("url"):
            self.current["title"] += data

    def handle_endtag(self, tag):
        if tag == "li" and self.current:
            self.rows.append(self.current)
            self.current = None


def paragraphs(body: str):
    """Extract narrative paragraphs, retaining real inline citations, not code or links."""
    titles = {}
    block, skip = "", False
    for token in MD.parse(body):
        if token.type in ("heading_open", "paragraph_open"):
            block = token.tag
        elif token.type in ("heading_close", "paragraph_close"):
            block = ""
        elif token.type == "inline" and block:
            parts, cites, link_depth = [], [], 0
            for child in token.children or []:
                if child.type in ("softbreak", "hardbreak"):
                    parts.append(" ")
                elif child.type == "link_open":
                    link_depth += 1
                elif child.type == "link_close":
                    link_depth -= 1
                elif child.type in ("text", "code_inline"):
                    parts.append(child.content)
                    if child.type == "text" and not link_depth:
                        cites.extend(CITE.findall(child.content))
            text = "".join(parts).strip()
            if block.startswith("h"):
                level = int(block[1])
                titles = {k: v for k, v in titles.items() if k < level}
                titles[level] = text
                skip = bool(SECTION_END.fullmatch(text))
            elif text and not skip:
                yield list(titles.values()), text, list(dict.fromkeys(cites))


def report_header(folder: Path, md: Path, override: dict):
    meta, body = split_frontmatter(md.read_text(encoding="utf-8-sig"))
    title = plain(override.get("title") or meta.get("title"))
    readme = folder / "README.md"
    if not title and readme.is_file() and readme.resolve().is_relative_to(folder.resolve()):
        heading = re.search(r"^#\s+(.+)", readme.read_text(encoding="utf-8"), re.M)
        title = heading[1].strip() if heading else ""
    cutoff = plain(meta.get("data_cutoff_date"))
    if not cutoff and (match := re.search(r"数据截止日期[：:]\s*(\d{4}-\d\d-\d\d)", body[:1000])):
        cutoff = match[1]
    return title, cutoff, body


class Index:
    def __init__(self):
        self.reports = []
        self.entries = []
        self.points = []
        self.sources = []
        self.works = {}

    def source(self, raw: dict) -> int:
        url = web_url(raw.get("url"))
        # A work is a canonical URL, not an independent producer or a verdict.
        key = canonical_url_key(url) if url else ""
        self.sources.append({
            "id": plain(raw.get("source_id") or raw.get("id")),
            "title": plain(raw.get("title")),
            "org": plain(raw.get("organization") or raw.get("author_org") or raw.get("publisher")),
            "url": url, "work": self.works.setdefault(key, len(self.works)) if key else None,
            "tier": plain(raw.get("tier")), "date": plain(raw.get("publish_date")),
            "access": plain(raw.get("access_date")), "location": plain(raw.get("page_or_location")),
            "limits": strings(raw.get("limitations")) + strings(raw.get("note")),
        })
        return len(self.sources) - 1

    def point(self, point: dict, source_ids: dict) -> int:
        refs, missing = [], []
        for sid in strings(point.get("source_ids")):
            if sid not in source_ids:
                missing.append(sid)
                continue
            locations = [
                {k: plain(p.get(k)) for k in ("locator", "excerpt", "access_date")}
                for p in items(point.get("provenance"))
                if isinstance(p, dict) and plain(p.get("source_id")) == sid
            ]
            refs.append({"source": source_ids[sid], "locations": locations})
        self.points.append({
            "id": plain(point["evidence_id"]), "refs": refs, "missing": missing,
            "limits": strings(point.get("limitations")),
            **{key: plain(point.get(key)) for key in (
                "definition", "value", "unit", "stat_time", "region", "population_or_scope"
            )},
        })
        return len(self.points) - 1

    def chapter(self, ch: dict, headings: Headings, warnings: list[str]):
        title = plain(ch.get("title"))
        chapter_id = plain(ch.get("chapter_id"))
        raw_sources = unique_map(ch.get("sources"), "source_id", warnings)
        raw_points = unique_map(ch.get("data_points"), "evidence_id", warnings)
        sources = {sid: self.source(raw) for sid, raw in raw_sources.items()}
        points = {eid: self.point(p, sources) for eid, p in raw_points.items()}
        conclusion = ch.get("chapter_conclusion")
        claims = unique_map(ch.get("claims"), "claim_id", warnings)
        # A chapter synthesis can have different evidence and conditions from the
        # claim sharing its ID. Keep the two views independent.
        for kind, row in [("chapter", conclusion), *(("claim", c) for c in claims.values())]:
            if not isinstance(row, dict):
                continue
            text = plain(row.get("judgment" if kind == "chapter" else "text"))
            if not text:
                continue
            positive = strings(row.get("supporting_evidence_ids"))
            negative = strings(row.get("opposing_evidence_ids"))
            overlap = set(positive) & set(negative)
            roles = {eid: role_note(row, eid) for eid in sorted(overlap)}
            gaps = [f"正反重复 {i}" for i, note in roles.items() if not note]
            gaps += [f"找不到证据 {i}" for i in positive + negative if i not in points]
            support = [points[i] for i in positive if i in points and i not in overlap]
            oppose = [points[i] for i in negative if i in points and i not in overlap]
            conflict = [points[i] for i in positive if i in points and i in overlap]
            for i in support + oppose + conflict:
                point = self.points[i]
                if not point["refs"] or point["missing"]:
                    gaps.append(f"{point['id']} 的来源不完整")
            # Never count claim.source_ids or the opposing side as support.
            linked = {r["source"] for i in support for r in self.points[i]["refs"]}
            groups = independent_source_groups(
                [raw_sources[sid] for sid in sources if sources[sid] in linked]
            )
            other = strings(row.get("source_ids")) if not support and not oppose and not conflict else []
            gaps += [f"找不到来源 {i}" for i in other if i not in sources]
            self.entries.append({
                "report": len(self.reports), "kind": kind, "heading": title,
                "anchor": headings.chapter_anchor(title), "text": text, "chapter": chapter_id,
                "id": plain(row.get("claim_id")), "priority": plain(row.get("priority")),
                "conditions": plain(row.get("conditions")),
                "limits": strings(row.get("limitations")) + [note for note in roles.values() if note],
                "decision": plain(row.get("decision_implication")), "time": plain(row.get("time_range")),
                "support": support, "oppose": oppose, "conflict": conflict, "groups": len(groups),
                "strong": sum(any(s.get("tier") in ("A", "B") for s in group) for group in groups),
                "refs": [sources[i] for i in other if i in sources], "gaps": gaps,
            })

    def report(self, folder: Path, md: Path, override: dict, out: Path):
        warnings = []
        title, cutoff, body = report_header(folder, md, override)
        data = folder / "data"
        qc = read_json(data / "qc_debt.json", warnings, {})
        qc = qc if isinstance(qc, dict) else {}
        passed = qc.get("core_passed")
        if passed is True and "strict" in qc and acceptance(folder)[0] != "accepted":
            passed = None
            warnings.append("未完成严格质检或报告有变更，请重新验收")
        html = md.with_suffix(".html")
        headings = Headings()
        if html.is_file() and html.resolve().is_relative_to(folder.resolve()):
            headings.feed(html.read_text(encoding="utf-8", errors="replace"))
            target = html
        else:
            target = md
        document = read_json(data / "chapter_meta.json", warnings, [])
        chapters = document.get("chapters") if isinstance(document, dict) else document
        start = len(self.entries)
        for ch in items(chapters):
            if isinstance(ch, dict):
                self.chapter(ch, headings, warnings)
        citation_rows = []
        if (data / "citations.csv").is_file():
            with (data / "citations.csv").open(encoding="utf-8-sig", newline="") as f:
                citation_rows = list(csv.DictReader(f))
        if not citation_rows:
            bibliography = Bibliography()
            for line in body.splitlines():
                if line.startswith("<li ") and 'id="ref-' in line:
                    bibliography.feed(line)
            citation_rows = bibliography.rows
        raw = unique_map(citation_rows, "id", warnings)
        citations = {key: self.source(row) for key, row in raw.items()}
        for path, text, ids in paragraphs(body):
            anchor = next((headings.anchors[t] for t in reversed(path) if headings.anchors.get(t)), None)
            self.entries.append({
                "report": len(self.reports), "kind": "paragraph", "text": text,
                "heading": " / ".join(path), "anchor": anchor,
                "refs": [citations[i] for i in ids if i in citations],
                "gaps": [f"文献 [{i}] 未登记" for i in ids if i not in citations],
            })
        counts = Counter(e["kind"] for e in self.entries[start:])
        self.reports.append({
            "slug": folder.name, "title": title or folder.name, "cutoff": cutoff,
            "replaced": plain(override.get("superseded_by")), "warnings": warnings,
            "path": quote(os.path.relpath(target, out.parent), safe="/"),
            "qc": passed if isinstance(passed, bool) else None,
            "checked": plain(qc.get("generated_at"))[:10], "counts": counts,
        })

    def payload(self):
        return {key: getattr(self, key) for key in ("reports", "entries", "points", "sources")}


def archives(root: Path):
    warnings = []
    overrides = read_json(root / "knowledge_overrides.json", warnings, {})
    if warnings or not isinstance(overrides, dict):
        raise ValueError("无法解析 knowledge_overrides.json，保留上次生成的索引")
    for folder in sorted(root.iterdir()):
        if folder.is_symlink() or not folder.is_dir() or folder.name.startswith("."):
            continue
        for md in (folder / "report" / "research_report.md", folder / "research_report.md"):
            if md.is_file() and md.stat().st_size and md.resolve().is_relative_to(folder.resolve()):
                override = overrides.get(folder.name)
                yield folder, md, override if isinstance(override, dict) else {}
                break


def collect(root: Path, out: Path) -> Index:
    index = Index()
    for folder, md, override in archives(root):
        index.report(folder, md, override, out)
    if not index.reports:
        raise ValueError("没有找到 research_report.md 终稿，保留上次生成的索引")
    return index


def build(root: Path, out: Path) -> Index:
    if out.suffix.lower() != ".html" or out.is_symlink() or out.name.lower() == "research_report.html":
        raise ValueError("索引需要独立的 .html 文件")
    marker = "<!-- research-agent:research-index -->"
    if out.exists():
        with out.open("rb") as f:
            if marker.encode() not in f.read(256):
                raise ValueError("目标已有其他文件，请用 --out 指定新文件")
    index = collect(root.resolve(), out.resolve())
    template = (TEMPLATE_DIR / "research-index.html").read_text(encoding="utf-8")
    app = (TEMPLATE_DIR / "research-index.js").read_text(encoding="utf-8")
    template = template.replace("/* INDEX_APP */", app)
    data = json.dumps(index.payload(), ensure_ascii=False, separators=(",", ":"))
    data = data.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=out.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with tmp:
            tmp.write(template.replace("/* INDEX_DATA */", data))
        os.replace(tmp.name, out)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", type=Path, default=Path("projects"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    out = args.out or args.projects / "research-index.html"
    try:
        index = build(args.projects, out)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    counts = Counter(e["kind"] for e in index.entries)
    print(f"{out}  {len(index.reports)} 份报告，{counts['chapter']} 条章节结论，"
          f"{counts['claim']} 条主张，{len(index.points)} 条证据，{counts['paragraph']} 段正文")
    for report in index.reports:
        for warning in report["warnings"]:
            print(f"{report['slug']}  {warning}")


if __name__ == "__main__":
    main()
