#!/usr/bin/env python3
"""render_html.py — 把 Markdown 报告渲染为 HTML，默认保留项目图片相对路径。

单一事实源：`report.md` 为规范叙事；引用 `[n]`、图片元数据、表格均从
`data/citations.csv` 与 `data/figures.csv` 派生，保证 MD 与 HTML 一致。

用法:
  uv run python tools/render_html.py <report.md> [out.html] [--root <项目根>] [--template <html.j2>]
默认 out = 与 md 同名的 .html（report/ 目录下）。
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from html import escape as html_escape, unescape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from markdown_it import MarkdownIt
import yaml

if __package__:
    from . import report_visuals
else:
    import report_visuals

TEMPLATE_DIR = (Path(__file__).resolve().parent.parent / "templates")


def split_frontmatter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.DOTALL)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return meta, m.group(2)


def load_csv_dicts(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def assign_heading_ids(body_html: str) -> tuple[str, list[dict]]:
    """给 h1-h3 加 id 并收集导航项。"""
    nav: list[dict] = []
    counter = 0

    def repl(m: re.Match) -> str:
        nonlocal counter
        counter += 1
        level = int(m.group(1))
        inner = m.group(2)
        hid = f"sec-{counter}"
        text = unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        if text:
            nav.append({"level": level, "text": text, "id": hid})
        return f'<h{level} id="{hid}">{inner}</h{level}>'

    new_html = re.sub(r"<h([1-3])>(.*?)</h\1>", repl, body_html, flags=re.DOTALL)
    return new_html, nav


def chapter_groups(nav: list[dict]) -> list[dict]:
    """Use the highest available heading level and keep the bibliography independent."""
    groups = []
    top = min((item["level"] for item in nav), default=1)
    for item in nav:
        if (item["level"] == top or item["text"] == "参考文献"
                or not groups or groups[-1]["level"] != top):
            title = item["text"]
            match = re.match(r"^第\s*(\d+)\s*章\s*[：:]?\s*(.+)$", title)
            groups.append({**item, "children": [], "label": match[2] if match else title,
                           "folio": match[1].zfill(2) if match else ""})
        else:
            groups[-1]["children"].append(item)
    return groups


def format_reading(body: str, nav: list[dict]) -> str:
    """Keep old anchors. Suppress only a plain list duplicating the actual chapter names."""
    toc = re.match(r'^<h2 id="sec-1">目录</h2>\s*<ul>\s*((?:<li>[^<]*</li>\s*)+)</ul>\s*<hr />\s*', body)
    if toc:
        titles = [unescape(t) for t in re.findall(r"<li>([^<]*)</li>", toc[1])]
        headings = [r["text"] for r in nav if r["level"] == 1]
        if headings == titles or headings == ["综合摘要", *titles]:
            nav.pop(0)
            body = '<span id="sec-1"></span>\n' + body[toc.end():]
    body = re.sub(r'(<h1 id="sec-\d+")>综合摘要</h1>', r'\1 class="summary">综合摘要</h1>', body)
    # A short reading path through a long chapter, without hiding any evidence.
    paths = {}
    chapters = chapter_groups(nav)
    for i, chapter in enumerate(chapters):
        if not chapter["folio"]:
            continue
        targets = [(c["id"], c["text"]) for c in chapter["children"]
                   if c["level"] == 2 and c["text"] in {"证据边界", "对决策的含义"}]
        if i + 1 < len(chapters) and chapters[i + 1]["folio"]:
            targets.append((chapters[i + 1]["id"], "下一章"))
        if targets:
            links = "".join(f'<a href="#{hid}">{label}</a>' for hid, label in targets)
            paths[chapter["id"]] = f'<nav class="chapter-links" aria-label="章内速读">{links}</nav>'
    body = re.sub(r'<h1 id="(sec-\d+)">.*?</h1>', lambda m: m[0] + paths.get(m[1], ""), body)
    body = re.sub(r'(<h2 id="sec-\d+")>(本章结论|证据边界|对决策的含义)</h2>',
                  r'\1 class="landmark">\2</h2>', body)
    roles = {
        "决策问题": "question", "研究判断": "judgment", "判断": "answer", "建议行动": "action",
        "尚未证实": "limit", "证据边界": "limit", "改判条件": "action", "综合分析": "analysis",
        "可能机制": "reason", "另一种解释": "reason", "如何验证": "test", "证据缺口": "limit",
        "为什么": "reason", "证据在哪一章": "locator",
        "对决定的影响": "limit", "研究推断": "reason", "其他机构的做法": "locator",
        "人数测算": "analysis", "其他选择": "action",
        "决策门槛": "threshold", "核对结果": "answer", "敏感区间": "analysis",
        "同源材料": "locator", "证据分歧": "limit", "关键证据": "reason", "如何看待反证": "reason",
        "运行机制": "question", "根因分析": "question", "当前判断": "judgment", "尚未定论": "limit",
        "起始条件": "reason", "过程": "reason", "结果": "reason", "资料范围": "limit", "判断边界": "limit",
    }
    def label(match: re.Match) -> str:
        kind = roles.get(match[1].rstrip("：:"))
        if kind:
            return f'<p class="line {kind}"><strong>{match[1]}</strong>'
        if re.match(r"^\d{2}　", match[1]):
            return f'<p class="check-title"><strong>{match[1]}</strong>'
        return match[0]

    return re.sub(r"<p><strong>([^<\n]+)</strong>", label, body)


TAG_MAP = {  # 行内标签 → HTML span
    "【事实】": '<span class="tag tag-fact">事实</span>',
    "【机构观点": None,  # 特殊：带参数
    "【观点": None,
    "【争议】": '<span class="tag tag-dispute">争议</span>',
    "【研究判断】": '<span class="tag tag-judge">研究判断</span>',
    "【推测】": '<span class="tag tag-guess">推测</span>',
}


def render_inline_tags(html: str) -> str:
    """把行内标签渲染为彩色 chip。支持 【观点·姓名·机构·日期】 / 【机构观点·机构·日期】。"""
    def repl_view(m: re.Match) -> str:
        inner = m.group(1)
        return f'<span class="tag tag-opinion">观点·{inner}</span>'

    def repl_org(m: re.Match) -> str:
        inner = m.group(1)
        return f'<span class="tag tag-org">机构观点·{inner}</span>'

    html = re.sub(r"【观点·([^】]*)】", repl_view, html)
    html = re.sub(r"【机构观点·([^】]*)】", repl_org, html)
    html = re.sub(r"【机构观点】", '<span class="tag tag-org">机构观点</span>', html)
    html = html.replace("【来源自述】", '<span class="tag tag-org">来源自述</span>')
    html = html.replace("【待验证】", '<span class="tag tag-guess">待验证</span>')
    html = html.replace("【事实】", TAG_MAP["【事实】"])
    html = html.replace("【争议】", TAG_MAP["【争议】"])
    html = html.replace("【研究判断】", TAG_MAP["【研究判断】"])
    html = html.replace("【推测】", TAG_MAP["【推测】"])
    return html


def enhance_figures(body_html: str, figures: list[dict]) -> str:
    """把 <p><img></p> 或 <img> 包成 <figure>，并用 figures.csv 补 figcaption。"""
    by_name = {}
    by_id = {}
    for row in figures:
        lp = (row.get("local_path") or "").strip()
        if lp:
            by_name[Path(lp).name] = row
        fid = (row.get("fig_id") or "").strip()
        if fid:
            by_id[fid] = row

    def fig_for(src: str) -> dict | None:
        name = Path(src.split("?")[0]).name
        if name in by_name:
            return by_name[name]
        # src 可能含 fig_id
        m = re.search(r"(FIG-\d+)", src)
        if m and m.group(1) in by_id:
            return by_id[m.group(1)]
        return None

    def doc_disp(doc: str) -> str:
        doc = (doc or "").strip()
        if not doc:
            return ""
        return doc if doc.startswith("《") else f"《{doc}》"

    def build_figure(img_tag: str) -> str:
        sm = re.search(r'src="([^"]+)"', img_tag)
        am = re.search(r'alt="([^"]*)"', img_tag)
        src = sm.group(1) if sm else ""
        alt = am.group(1) if am else ""
        row = fig_for(src)
        title = html_escape((row.get("title") if row else "") or unescape(alt) or Path(src).name)
        cap_parts = [f"<b>{title}</b>"]
        if row and row.get("source_org"):
            seg = f"来源：{row['source_org']}"
            dd = doc_disp(row.get("source_doc", ""))
            if dd:
                seg += f"，{dd}"
            if row.get("publish_date"):
                seg += f"，{row['publish_date']}"
            cap_parts.append(html_escape(seg))
        caption = "。".join(cap_parts)
        if not caption.endswith("。"):
            caption += "。"
        status = row.get("status", "") if row else ""
        note = ' <span style="color:#b91c1c">（占位图，非原始截图）</span>' if "占位" in status else ""
        # HTML 位于 report/，图片位于项目根 images/，相对路径需上溯一层
        if src and not src.startswith(("http", "//", "/", "../")):
            display_src = "../" + src
        else:
            display_src = src
        image = f'<img src="{display_src}" alt="{alt or title}" decoding="async">'
        if status == "已截图":
            image = f'<a class="source-capture" href="{display_src}" aria-label="查看原图">{image}</a>'
        if len(cap_parts) > 1 and len(cap_parts[1]) > 90:
            caption = (f'{cap_parts[0]}<details><summary>查看图表来源</summary>'
                       f'{cap_parts[1]}</details>')
        return f'<figure>{image}<figcaption>{caption}{note}</figcaption></figure>'

    # <p><img ...></p>  →  <figure>（重建干净的 img 标签）
    body_html = re.sub(
        r'<p>\s*(<img[^>]*>)\s*</p>',
        lambda m: build_figure(m.group(1)),
        body_html, flags=re.DOTALL,
    )
    return body_html


def wrap_tables(body_html: str) -> str:
    """给每个 <table> 包 <div class="table-wrap">：宽表横向滚动，不撑破布局。"""
    def wrap(match: re.Match) -> str:
        table = match[1]
        if table.startswith('<table class="evidence-map">'):
            # The plot already scrolls, expands and has its own accessible label.
            return table
        metrics = re.match(r"<table>\s*<thead>\s*<tr>\s*<th>观察值</th>\s*<th>统计口径</th>\s*<th>证据与限制</th>", table)
        threshold = re.match(r"<table>\s*<thead>\s*<tr>\s*<th>数据记录</th>\s*<th>读数</th>\s*<th>与门槛对照</th>", table)
        kind = " metric-table" if metrics else " threshold-table" if threshold else ""
        return f'<div class="table-wrap{kind}" tabindex="0" role="region" aria-label="数据表">{table}</div>'
    return re.sub(
        r"(<table\b.*?</table>)",
        wrap,
        body_html, flags=re.DOTALL,
    )


def enhance_timelines(body_html: str) -> str:
    """把「以年份开头为主」的 <ul> 列表转成竖向时间轴 <ol class="timeline">。
    年份格式包容：2012 / 约2016 / 2022末 / 2023-07 / 2024-09/12 / 2027 H2 等；
    ul 内匹配年份的 li ≥3 个即转时间轴——匹配项带时间点，不匹配项原样作为轴内普通条目；
    纯普通列表（匹配<3）不误伤，保持 <ul>。"""
    ul_re = re.compile(r"<ul>\s*((?:<li>.*?</li>\s*)+)</ul>", re.DOTALL)
    li_re = re.compile(r"<li>(.*?)</li>", re.DOTALL)
    head_re = re.compile(
        r"^\s*((?:约|大约)?\s*\d{4}(?:[-/]\d{1,2}(?:[-/]\d{1,2})?)?"
        r"(?:\s*/\s*\d{1,2})?(?:\s*(?:末|初|上|下|上半年|下半年|H[12]|Q[1-4]))?)\s*[：:]",
        re.DOTALL,
    )

    def convert(m: re.Match) -> str:
        raw = li_re.findall(m.group(1))
        parsed = []  # (matched, when, body)
        matched = 0
        for li in raw:
            s = li.strip()
            hm = head_re.match(s)
            if hm:
                matched += 1
                parsed.append((True, hm.group(1).strip(), s[hm.end():].lstrip()))
            else:
                parsed.append((False, "", s))
        if matched < 3:
            return m.group(0)
        items = []
        for ok, when, body in parsed:
            if ok:
                items.append(f'<li><span class="t-time">{when}</span><div class="t-body">{body}</div></li>')
            else:
                items.append(f'<li><div class="t-body">{body}</div></li>')
        return '<ol class="timeline">' + "".join(items) + "</ol>"

    return ul_re.sub(convert, body_html)


def link_citations(body_html: str) -> tuple[str, set[int]]:
    """把 [n] 转成锚链接，返回被引用的 id 集合。"""
    cited: set[int] = set()

    def repl(m: re.Match) -> str:
        n = int(m.group(1))
        cited.add(n)
        return (f'<sup class="cite"><a href="#ref-{n}" '
                f'aria-label="参考文献 {n}">{n}</a></sup>')

    pattern = r'(<(?:pre|code|a)\b[^>]*>.*?</(?:pre|code|a)>|<!--.*?-->|<[^>]+>)'
    pieces = re.split(pattern, body_html, flags=re.DOTALL)
    pieces[::2] = [re.sub(r"\[(\d{1,4})\]", repl, piece) for piece in pieces[::2]]
    body_html = "".join(pieces)
    return body_html, cited


def build_refs(citations: list[dict], cited: set[int]) -> str:
    if not citations:
        return ""
    rows = {}
    for r in citations:
        rid = r.get("id", "").strip()
        try:
            rows[int(rid)] = r
        except (ValueError, TypeError):
            continue
    # 渲染被引用的（若全无被引用信息，则渲染全部）
    target = sorted(cited) if cited else sorted(rows)
    items = []
    for n in target:
        if n not in rows:
            items.append(f'<li value="{n}"><i>引用 {n}：暂未在 citations.csv 登记</i></li>')
            continue
        r = {k: html_escape(v) if isinstance(v, str) else "" for k, v in rows[n].items()}
        seg = []
        author = r.get("author_org", "").strip()
        if author:
            seg.append(author)
        title = r.get("title", "").strip()
        if title:
            seg.append(f"《{title}》" if not title.startswith("《") else title)
        pub = r.get("publication_site", "").strip()
        date = r.get("publish_date", "").strip()
        tail = []
        if pub:
            tail.append(pub)
        if date:
            tail.append(date)
        if tail:
            seg.append(", ".join(tail))
        url = r.get("url", "").strip()
        if url.startswith(("https://", "http://")):
            seg.append(f'<a href="{url}" target="_blank" rel="noopener">{url}</a>')
        extra = []
        doi = r.get("doi_or_id", "").strip()
        if doi:
            extra.append(f"DOI/ID: {doi}")
        ad = r.get("access_date", "").strip()
        if ad:
            extra.append(f"访问 {ad}")
        pg = r.get("page_or_location", "").strip()
        if pg:
            extra.append(pg)
        tier = r.get("tier", "").strip()
        if tier:
            extra.append(f"等级 {tier}")
        line = ". ".join(s for s in seg if s)
        if extra:
            line += "（" + "；".join(extra) + "）"
        items.append(f'<li value="{n}" id="ref-{n}">{line}.</li>')
    return "<ol>\n" + "\n".join(items) + "\n</ol>"


def render_body(md_path: Path, root: Path) -> tuple[dict, list[dict], str, str, set[int]]:
    text = md_path.read_text(encoding="utf-8")
    meta, body_md = split_frontmatter(text)

    md = MarkdownIt("commonmark", {"html": True}).enable("table")
    # ```mermaid 代码块 → <div class="mermaid">，交由模板里的 Mermaid.js 渲染成拓扑图。
    # 时间线和较复杂的横向图需要比正文更宽的画布；给它们附加语义 class，
    # 由模板提供横向滚动和放大查看，而不是把整张图压缩到正文宽度。
    _orig_fence = md.renderer.rules.get("fence")
    def _fence(tokens, idx, options, env):
        info = tokens[idx].info.strip().split()
        if info and info[0] == "mermaid":
            source = tokens[idx].content
            source_lines = [line.strip() for line in source.splitlines() if line.strip()]
            first_line = source_lines[0].lower() if source_lines else ""
            classes = ["mermaid"]
            if first_line == "timeline":
                classes.append("mermaid-timeline")
            elif (re.match(r"^(?:flowchart|graph)\s+(?:lr|rl)\b", first_line)
                  and len(source_lines) >= 12):
                classes.append("mermaid-wide")
            # 保留 mermaid 语法里的 "（label 用），仅转义会破坏 HTML 的 < > &
            return (f'<div class="{" ".join(classes)}">'
                    + html_escape(source, quote=False) + "</div>\n")
        return _orig_fence(tokens, idx, options, env)
    md.renderer.rules["fence"] = _fence
    citations = load_csv_dicts(root / "data" / "citations.csv")
    body_html = report_visuals.illustrate(md, body_md, {r.get("id") for r in citations})

    body_html, nav = assign_heading_ids(body_html)
    body_html = format_reading(body_html, nav)
    if meta.get("visuals") is True:
        body_html = report_visuals.reasoning(body_html)
    body_html = render_inline_tags(body_html)
    figures = load_csv_dicts(root / "data" / "figures.csv")
    body_html = enhance_figures(body_html, figures)
    body_html = enhance_timelines(body_html)
    body_html = wrap_tables(body_html)
    body_html, cited = link_citations(body_html)

    # 若 MD 已含参考文献（由 merge.py 写入），则不重复注入，避免 HTML 出现双份
    refs_html = "" if re.search(r'<li\b[^>]*\bid="ref-\d+"', body_html) else build_refs(citations, cited)

    return meta, nav, body_html, refs_html, cited


def render(md_path: Path, out_path: Path, root: Path, template_path: Path) -> None:
    meta, nav, body_html, refs_html, cited = render_body(md_path, root)
    env = Environment(loader=FileSystemLoader(str(template_path.parent)), autoescape=True,
                      trim_blocks=True, lstrip_blocks=True)
    tmpl = env.get_template(template_path.name)
    groups = chapter_groups(nav)
    if refs_html:
        groups.append({"id": "references-section", "label": "参考文献", "children": []})
    html = tmpl.render(meta=meta, nav=nav, groups=groups, body_html=body_html, refs_html=refs_html,
                       has_mermaid='<div class="mermaid' in body_html, cited_count=len(cited))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    print(f"✓ HTML 已生成: {out_path}（目录 {len(groups)} 组，标题 {len(nav)} 项，引用 {len(cited)} 个）")


def main() -> None:
    ap = argparse.ArgumentParser(description="Markdown 报告 → 项目 HTML")
    ap.add_argument("md", help="report.md 路径")
    ap.add_argument("out", nargs="?", default=None, help="输出 html 路径（默认同名 .html）")
    ap.add_argument("--root", default=None, help="项目根（默认 md 所在目录上溯到含 data/ 的目录）")
    ap.add_argument("--template", default=str(TEMPLATE_DIR / "report.html.j2"))
    args = ap.parse_args()

    md_path = Path(args.md).resolve()
    if not md_path.exists():
        sys.exit(f"✗ 找不到 markdown: {md_path}")

    out_path = Path(args.out).resolve() if args.out else md_path.with_suffix(".html")

    root = Path(args.root).resolve() if args.root else _infer_root(md_path)
    try:
        render(md_path, out_path, root, Path(args.template).resolve())
    except ValueError as exc:
        ap.error(str(exc))


def _infer_root(md_path: Path) -> Path:
    # md 在 <root>/report/ 下；否则用 md 所在目录
    if md_path.parent.name == "report":
        return md_path.parent.parent
    return md_path.parent


if __name__ == "__main__":
    main()
