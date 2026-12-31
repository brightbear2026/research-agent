"""Read a saved source or a host-provided stream without launching a browser.

The JSON contains search excerpts, not verified citations. No network, script
execution, OCR, or writes to a project's evidence ledger.
"""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys

LIMIT = 32 * 1024 * 1024


def _clean(text):
    return " ".join(text.split())


class StaticText(HTMLParser):
    OMIT = {"head", "nav", "script", "style", "footer", "aside", "template", "svg", "canvas", "noscript"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    BREAK = {"main", "article", "div", "p", "li", "blockquote", "section", "dt", "dd",
             "h1", "h2", "h3", "h4", "h5", "h6", "pre", "hr", "table", "tr", "caption"}

    def __init__(self):
        super().__init__()
        self.blocks, self.parts = [], []
        self.skip, self.depth = None, 0
        self.table, self.row = False, False

    def flush(self):
        text = "".join(self.parts)
        if text.strip():
            self.blocks.append((f"HTML L{self.line}", text.strip() if self.table else _clean(text)))
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if self.skip:
            self.depth += int(self.skip == tag)
            return
        attrs = dict(attrs)
        if tag in self.OMIT or "hidden" in attrs or attrs.get("aria-hidden") == "true":
            if tag not in self.VOID:
                self.skip, self.depth = tag, 1
            return
        if tag in self.BREAK and not self.table:
            self.flush()
        if tag == "table":
            self.table = True
        if tag == "tr":
            self.row = True
            self.add("\n")
        elif tag in ("th", "td"):
            if not self.row:
                self.add(" | ")
            self.row = False
        elif tag == "br" or (self.table and tag in self.BREAK):
            self.add(" ")

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip == tag:
                self.depth -= 1
                if not self.depth:
                    self.skip = None
            return
        if tag == "table":
            self.flush()
            self.table = False
        elif tag in self.BREAK and not self.table:
            self.flush()

    def add(self, text):
        if not self.parts:
            if not text.strip():
                return
            self.line = self.getpos()[0] + text[:len(text)-len(text.lstrip())].count("\n")
        self.parts.append(text)

    def handle_data(self, data):
        if not self.skip:
            if self.table:
                if data.strip():
                    self.add(_clean(data) + " ")
            else:
                self.add(data)


def blocks(raw, fmt, *, coverage=None):
    if fmt == "pdf":
        import pymupdf
        try:
            with pymupdf.open(stream=raw, filetype="pdf") as doc:
                if doc.needs_pass:
                    raise ValueError("PDF 需要密码，请使用获准访问的明文副本")
                for n, page in enumerate(doc, 1):
                    chars = 0
                    for block in page.get_text("blocks", sort=True):
                        if block[6] == 0 and (body := _clean(block[4])):
                            chars += len(body)
                            yield f"PDF p.{n}", body
                    if coverage is not None:
                        coverage["page_count"] = n
                        if not chars:
                            coverage["no_text_pages"].append(n)
                        # A scanned page can have a digital header or page number.
                        # Use the crop box in unrotated page coordinates.
                        if chars < 100:
                            bounds = page.rect * page.derotation_matrix
                            area = bounds.get_area()
                            sizes = ((pymupdf.Rect(img["bbox"]) & bounds).get_area()
                                     for img in page.get_image_info())
                            if area and any(size > 0 and (not chars or size >= area * 0.5) for size in sizes):
                                coverage["scan_candidates"].append(n)
        except (pymupdf.FileDataError, RuntimeError) as exc:
            raise ValueError(f"无法读取 PDF：{exc}") from exc
    elif fmt == "html":
        parser = StaticText()
        parser.feed(raw.decode("utf-8-sig"))
        parser.close()
        parser.flush()
        yield from parser.blocks
    elif fmt in ("md", "txt"):
        for n, text in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
            if text.strip():
                yield f"L{n}", text.strip()
    else:
        raise ValueError("仅支持 HTML、MD、TXT、PDF，标准输入请指定 --format")


def read(raw, fmt, query="", limit=5000):
    if len(raw) > LIMIT or not 100 <= limit <= 100000:
        raise ValueError("单份原文最大 32 MiB，摘录上限请设在 100–100000 字符之间")
    query = query.strip()
    if len(query) > limit:
        raise ValueError("关键词长度超过摘录上限")
    pattern = re.compile(re.escape(query), re.I)
    excerpts = []
    returned = total = hits = 0
    truncated = False
    coverage = {"page_count": 0, "no_text_pages": [], "scan_candidates": []} if fmt == "pdf" else None
    for location, body in blocks(raw, fmt, coverage=coverage):
        total += len(body)
        match = pattern.search(body)
        if not match:
            continue
        hits += 1
        space = limit - returned
        if space < max(1, len(query)) or len(excerpts) >= 50:
            truncated = True
            continue
        start = max(0, min(len(body) - space, match.start() - (space - len(query)) // 2))
        piece = body[start:start+space]
        partial = len(piece) < len(body)
        excerpts.append({"location": location, "text": piece, "partial": partial})
        returned += len(piece)
        truncated |= partial
    status = "ok" if hits else "no_match"
    if not total or (fmt == "html" and total < 160 and re.search(rb"<script\b", raw, re.I)):
        status = "check_render" if fmt == "html" else "check_scan" if fmt == "pdf" else "empty"
    if coverage and coverage["scan_candidates"]:
        status = "check_scan"
    return {"status": status, "sha256": hashlib.sha256(raw).hexdigest(),
            **({"pdf_coverage": coverage} if coverage else {}),
            "extracted_chars": total, "returned_chars": returned, "matched_blocks": hits,
            "truncated": truncated, "excerpts": excerpts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="本地文件，或 - 从标准输入读取")
    parser.add_argument("--format", choices=["html", "pdf", "txt", "md"])
    parser.add_argument("--query", default="", help="按段落查找字面短语，忽略大小写")
    parser.add_argument("--max-chars", default=5000, type=int)
    args = parser.parse_args()
    try:
        fmt = args.format or Path(args.source).suffix.lower().lstrip(".")
        if args.source == "-":
            raw = sys.stdin.buffer.read(LIMIT + 1)
        else:
            with Path(args.source).open("rb") as f:
                raw = f.read(LIMIT + 1)
        result = read(raw, fmt, args.query, args.max_chars)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"✗ {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
