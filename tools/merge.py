#!/usr/bin/env python3
"""merge.py — 把章节草稿组装成报告，并生成全局引用索引。

本脚本只负责确定性组装，不承担总编辑工作。默认输出
``report/_assembled_report.md``，随后由 report-editor 将其压缩、去重并写成
``report/research_report.md``。这样可以避免把“章节拼接”误当成最终成稿。

兼容两种源标签：普通正文中的 ``[[SRC|...]]``，以及 Markdown 表格中为避免
列分隔而转义的 ``[[SRC\\|...]]``。旧草稿中的数据小表、截图登记和资料缺口
等生产过程章节会从读者正文移除；新草稿应把这些内容写入同名 ``.meta.json``。

用法:
  uv run python tools/merge.py <项目根> [--title <标题>] [--subtitle <副标题>]
      [--out report/_assembled_report.md]

标签格式（researcher 契约）:
  [[SRC|<类型>|<作者/机构>|<标题>|<出版物/网站>|<发布日期>|<url>|<访问日期>|<等级A/B/C/D>]]
同 url 复用同一 [n]；url 缺失则按整段标签文本去重。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

import yaml

try:
    from tools import visual_model, adaptive, analysis_review, discovery, report_visuals, terminology, synthesis as synthesis_review
    from tools.claim_ledger import build_ledger, write_ledger
    from tools.source_identity import canonical_url_key
except ModuleNotFoundError:  # 兼容直接执行 python tools/merge.py
    import adaptive
    import visual_model
    import analysis_review
    import discovery
    import report_visuals
    import terminology
    import synthesis as synthesis_review
    from claim_ledger import build_ledger, write_ledger
    from source_identity import canonical_url_key

TAG_RE = re.compile(r"\[\[SRC(?:\\?\|)(.*?)\]\]")
URL_RE = re.compile(r"https?://[^\s|]+")
TIER_RE = re.compile(r"\|([ABCD])\]\]\s*$")

# 旧版 researcher 会把下面这些生产过程内容附在章节草稿末尾。它们应进入
# CSV / meta.json，而不应出现在最终面向读者的叙事中。
INTERNAL_SECTION_RE = re.compile(
    r"(?ms)^##+\s+(?:\d+(?:\.\d+)*\s+)?(?:"
    r"数据小表(?:（[^\n]*）)?|"
    r"建议截图(?:项|登记)?(?:（[^\n]*）)?|"
    r"待补充内容(?:（[^\n]*）)?"
    r").*?(?=^##?\s+|\Z)"
)

META_REQUIRED_KEYS = {
    "schema_version", "sources", "claims",
    "chapter_id", "title", "reader_question", "thesis", "argument_role",
    "data_points", "screenshots", "controversies", "gaps", "chapter_conclusion",
}

CITATIONS_COLS = [
    "id", "type", "author_org", "title", "publication_site",
    "publish_date", "doi_or_id", "url", "access_date", "page_or_location", "tier",
]


def normalize_tag_inner(inner: str) -> str:
    """把 Markdown 表格中的 ``\\|`` 恢复成源标签字段分隔符。"""
    return inner.replace(r"\|", "|")


def extract_url(inner: str) -> str:
    inner = normalize_tag_inner(inner)
    m = URL_RE.search(inner)
    return m.group(0) if m else ""


def norm_key(url: str) -> str:
    return canonical_url_key(url)


def parse_fields(inner: str) -> list[str]:
    inner = normalize_tag_inner(inner)
    parts = inner.split("|")
    # 期望 8 段：type|author|title|pub|date|url|access|tier
    if len(parts) == 8:
        return parts
    # 容错：title 含 | 等导致段数异常——用 url/tier 正则兜底，前几段尽力取
    url = extract_url(inner)
    tier = ""
    m = re.search(r"([ABCD])\s*$", inner.strip())
    if m:
        tier = m.group(1)
    # 去掉末尾 url|access|tier，前面按 | 切前三段
    head = inner
    if url:
        head = inner.split(url)[0].rstrip("|")
    head_parts = [p.strip() for p in head.split("|")]
    while len(head_parts) < 4:
        head_parts.append("")
    access = ""
    if url:
        tail = inner.split(url, 1)[1].lstrip("|")
        # tail 形如 access|tier
        tail_parts = [t.strip() for t in tail.split("|")]
        if tail_parts:
            access = tail_parts[0]
    return head_parts[0], head_parts[1], head_parts[2], head_parts[3], "", url, access, tier  # type: ignore[return-value]


def strip_internal_sections(text: str) -> str:
    """移除旧草稿里不属于读者正文的生产过程章节。"""
    return re.sub(r"\n{3,}", "\n\n", INTERNAL_SECTION_RE.sub("", text)).strip() + "\n"


def build_row(n: int, parts: list[str]) -> dict:
    # parts: type, author_org, title, publication_site, publish_date, url, access_date, tier
    p = (parts + [""] * 8)[:8]
    return {
        "id": n,
        "type": p[0].strip(),
        "author_org": p[1].strip(),
        "title": p[2].strip(),
        "publication_site": p[3].strip(),
        "publish_date": p[4].strip(),
        "doi_or_id": "",
        "url": p[5].strip(),
        "access_date": p[6].strip(),
        "page_or_location": "",
        "tier": p[7].strip(),
    }


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").strip()


def build_refs_md(num_to_row: dict[int, dict]) -> str:
    """从 citations 数据生成 Markdown 参考文献 <ol>（带 id="ref-N" 锚点），写入 MD 使其自包含。"""
    if not num_to_row:
        return ""
    items = []
    for n in sorted(num_to_row):
        r = num_to_row[n]
        seg = []
        a = _esc(r.get("author_org", ""))
        if a:
            seg.append(a)
        t = _esc(r.get("title", ""))
        if t:
            seg.append(f"《{t}》" if not t.startswith("《") else t)
        pub = _esc(r.get("publication_site", ""))
        d = _esc(r.get("publish_date", ""))
        tail = [x for x in (pub, d) if x]
        if tail:
            seg.append("，".join(tail))
        url = (r.get("url", "") or "").strip()
        if url:
            seg.append(f'<a href="{url}">{url}</a>')
        extra = []
        ad = _esc(r.get("access_date", ""))
        if ad:
            extra.append(f"访问 {ad}")
        tier = _esc(r.get("tier", ""))
        if tier:
            extra.append(f"等级 {tier}")
        line = ". ".join(s for s in seg if s)
        if extra:
            line += "（" + "；".join(extra) + "）"
        items.append(f'<li value="{n}" id="ref-{n}">{line}.</li>')
    return "## 参考文献\n\n<ol>\n" + "\n".join(items) + "\n</ol>\n"


def check_synthesis_structure(synthesis: str, questions: list[str]) -> list[str]:
    """摘要必须按必答问题逐题作答：判断、为什么、证据边界（含改变判断的信号）。

    只在交付约定里登记了必答问题时启用；返回问题描述列表，空列表表示通过。
    """
    problems: list[str] = []
    blocks = re.split(r"^###\s+", synthesis, flags=re.MULTILINE)
    titled = [b for b in blocks[1:] if b.strip()]
    if not titled:
        return ["摘要没有按问题分节（缺少 ### 小标题）"]

    headings = [synthesis_review.question_key(b.splitlines()[0].replace("**", "")) for b in titled]
    for question in questions:
        count = headings.count(synthesis_review.question_key(question))
        if count == 0:
            problems.append(f"摘要缺少必答问题：{question}")
        elif count > 1:
            problems.append(f"摘要重复回答同一标题，请按原题分别作答：{question}")

    for block in titled:
        title = block.splitlines()[0].strip()[:30]
        for marker in ("**判断", "**为什么", "**证据边界"):
            if marker not in block:
                problems.append(f"「{title}」缺少 {marker.strip('*')} 段")
        boundary = ""
        m = re.search(r"\*\*证据边界[：:]\*\*(.*?)(?:\n\n|\Z)", block, flags=re.DOTALL)
        if m:
            boundary = m.group(1)
        if boundary and "改变判断" not in boundary and "信号" not in boundary:
            problems.append(f"「{title}」证据边界没有写什么信号会改变判断")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description="组装章节草稿 → _assembled_report.md + citations.csv")
    ap.add_argument("root", help="项目根目录")
    ap.add_argument("--title", default="深度研究报告")
    ap.add_argument("--subtitle", default="")
    ap.add_argument("--topic", default=None, help="研究课题（默认同 title）")
    ap.add_argument("--depth", default="标准", help="快速|标准|深度")
    ap.add_argument("--scope", default="", help="研究范围")
    ap.add_argument("--data-cutoff-date", type=date.fromisoformat, help="资料截止日期，默认为当天")
    ap.add_argument("--audience", default="", help="目标读者")
    ap.add_argument(
        "--out",
        default=None,
        help="组装稿路径（默认 <root>/report/_assembled_report.md）",
    )
    ap.add_argument("--require-synthesis", action="store_true",
                    help="多章任务必须提供带来源的 report/_synthesis.md")
    ap.add_argument("--require-meta", action="store_true",
                    help="要求每章都有字段完整的同名 .meta.json（新流程推荐）")
    args = ap.parse_args()
    topic = args.topic or args.title
    today = date.today().isoformat()

    root = Path(args.root).resolve()
    report_dir = root / "report"
    drafts = sorted(report_dir.glob("_draft_ch*.md"))
    if not drafts:
        sys.exit(f"✗ 在 {report_dir} 找不到 _draft_ch*.md 草稿")

    # 第一遍：按出现顺序收集标签、去重、分配 [n]
    key_to_num: dict[str, int] = {}
    num_to_row: dict[int, dict] = {}
    counter = 0
    chapter_texts: list[tuple[str, str]] = []
    chapter_meta: list[dict] = []
    missing_meta: list[str] = []
    for d in drafts:
        text = strip_internal_sections(d.read_text(encoding="utf-8"))
        chapter_texts.append((d.name, text))
        meta_path = d.with_suffix(".meta.json")
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(meta, dict):
                    raise ValueError("顶层必须是 JSON object")
                missing_keys = sorted(META_REQUIRED_KEYS - set(meta))
                if missing_keys and args.require_meta:
                    raise ValueError(f"缺少字段: {missing_keys}")
                if args.require_meta and meta.get("schema_version") != 2:
                    raise ValueError("schema_version 必须为 2；旧元数据请先运行 migrate_chapter_meta.py")
                meta["_draft_file"] = d.name
                chapter_meta.append(meta)
            except (json.JSONDecodeError, ValueError) as e:
                sys.exit(f"✗ 无法解析章节元数据 {meta_path}: {e}")
        else:
            missing_meta.append(d.name)
        for m in TAG_RE.finditer(text):
            inner = normalize_tag_inner(m.group(1).strip())
            url = extract_url(inner)
            key = norm_key(url) or inner
            if key not in key_to_num:
                counter += 1
                key_to_num[key] = counter
                num_to_row[counter] = build_row(counter, list(parse_fields(inner)))

    if missing_meta and args.require_meta:
        sys.exit(f"✗ 以下章节缺少同名 .meta.json：{missing_meta}")

    # 第二遍：替换标签为 [n]，组装正文
    def repl(m: re.Match) -> str:
        inner = normalize_tag_inner(m.group(1).strip())
        url = extract_url(inner)
        key = norm_key(url) or inner
        return f"[{key_to_num[key]}]"

    body_chunks: list[str] = []
    toc_lines: list[str] = []
    for name, text in chapter_texts:
        new_text = TAG_RE.sub(repl, text)
        # 取首个一级标题作为目录项
        hm = re.search(r"^#\s+(.+)$", new_text, re.MULTILINE)
        if hm:
            toc_lines.append(f"- {hm.group(1).strip()}")
        body_chunks.append(new_text.rstrip())

    toc = "## 目录\n\n" + "\n".join(toc_lines) + "\n\n---\n\n" if toc_lines else ""
    synthesis_file = report_dir / "_synthesis.md"
    brief_path = root / "sources/delivery_brief.json"
    try:
        brief = json.loads(brief_path.read_text(encoding="utf-8")) if brief_path.is_file() else {}
        if not isinstance(brief, dict):
            raise ValueError("交付约定须为对象")
        if brief.get("analysis_plan") and missing_meta:
            raise ValueError(f"跨章分析缺少章节元数据：{missing_meta}")
        entries = analysis_review.load(root, brief, chapter_meta, list(num_to_row.values()))
        if discovery.policy(brief):
            discovery_report = discovery.inspect(chapter_meta, list(num_to_row.values()), brief.get("p0_questions"))
            if discovery_report["follow_up"]:
                raise ValueError(" / ".join(f"{t['question']} {t['reason']}" for t in discovery_report["follow_up"]))
            by_draft = {ch["_draft_file"]: ch for ch in chapter_meta}
            for i, (name, _) in enumerate(chapter_texts):
                if name in by_draft:
                    body_chunks[i] = discovery.insert(body_chunks[i], by_draft[name], discovery_report["blocks"])
    except (OSError, ValueError) as exc:
        sys.exit(f"✗ 分析验收失败：{exc}")
    if (entries or ((args.require_synthesis or brief_path.is_file()) and len(drafts) > 1)) and not synthesis_file.is_file():
        sys.exit("✗ 缺少跨章综合 report/_synthesis.md")
    if synthesis_file.exists():
        synthesis = synthesis_file.read_text(encoding="utf-8").strip()
        if not synthesis or re.search(r"\[\d{1,4}\]", synthesis):
            sys.exit("✗ 综合摘要不能写空稿或手填引用编号")
        if not TAG_RE.search(synthesis) and not any(e["facts"] for e in entries.values()):
            sys.exit("✗ 综合摘要需要复用章节源标签")
        brief_questions = [str(q) for q in (brief.get("questions") or [])]
        if brief_questions:
            problems = check_synthesis_structure(synthesis, brief_questions)
            if problems:
                sys.exit("✗ 综合摘要结构不完整：\n  - " + "\n  - ".join(problems))
        for match in TAG_RE.finditer(synthesis):
            inner = normalize_tag_inner(match.group(1).strip())
            if (norm_key(extract_url(inner)) or inner) not in key_to_num:
                sys.exit("✗ 综合摘要引用了章节未登记的来源，请先回到研究阶段核证")
        try:
            answers = TAG_RE.sub(repl, synthesis)
            for note in synthesis_review.summary_signals(answers):
                print(f"摘要复核：{note}", file=sys.stderr)
            summary = analysis_review.insert(
                answers, entries,
                reader_first=brief.get("synthesis_review") is True and len(brief_questions) > 1,
            )
            errors = analysis_review.verify_visible(entries, summary)
            if errors:
                raise ValueError(" / ".join(errors))
        except ValueError as exc:
            sys.exit(f"✗ 分析验收失败：{exc}")
        body_chunks.insert(0, summary)
    body = ("\n\n---\n\n".join(body_chunks)) + "\n"

    try:
        body = visual_model.expand(root, body, {str(n) for n in num_to_row})
    except (OSError, ValueError) as exc:
        sys.exit(f"✗ 图形模型：{exc}")

    frontmatter_data = {
        "title": args.title,
        "subtitle": args.subtitle,
        "research_topic": topic,
        "version": "1.0",
        "created_date": today,
        "data_cutoff_date": args.data_cutoff_date.isoformat() if args.data_cutoff_date else today,
        "depth": args.depth,
        "research_scope": args.scope,
        "target_audience": args.audience,
        "language": "zh-CN",
        "visuals": True,
    }
    frontmatter = "---\n" + yaml.safe_dump(
        frontmatter_data,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ) + "---\n\n"

    refs_md = build_refs_md(num_to_row)
    tail = ("\n---\n\n" + refs_md) if refs_md else ""
    report_md = Path(args.out).resolve() if args.out else report_dir / "_assembled_report.md"
    # Resolve terminology before freezing the statements and their citations.
    assembled = frontmatter + toc + body + tail
    audit = terminology.check(root, [(report_md.name, assembled)])
    for message in audit.warnings:
        print(f"术语待核：{message}", file=sys.stderr)
    for message in audit.style:
        print(f"中文表达：{message}", file=sys.stderr)
    if audit.errors:
        sys.exit("✗ 组装前请核对术语。按草稿定位请运行 tools/terminology.py --root <课题目录> --drafts：\n  - " + "\n  - ".join(audit.errors))
    try:
        ledger = build_ledger(assembled, chapter_meta, str(report_md))
        if model_digest := visual_model.digest(root):
            ledger["visual_model_digest"] = model_digest
        # Text-only editorial previews do not constitute a research delivery.
        binding = adaptive.binding(root, brief, chapter_meta) if chapter_meta or args.require_meta else None
        if binding:
            ledger["research_binding"] = binding
        if chapter_meta and brief.get("question_understanding"):
            for note in synthesis_review.alignment_notes(brief, assembled):
                print(f"题意复核：{note}", file=sys.stderr)
        if ledger.get("visual_rows"):
            report_visuals.validate(body, {str(n) for n in num_to_row})
    except ValueError as exc:
        sys.exit(f"✗ 请核对研究记录、图表和原始数据：{exc}")
    report_md.parent.mkdir(parents=True, exist_ok=True)
    report_md.write_text(assembled, encoding="utf-8")

    # 写 citations.csv
    citations_path = root / "data" / "citations.csv"
    with citations_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CITATIONS_COLS)
        w.writeheader()
        for n in sorted(num_to_row):
            w.writerow(num_to_row[n])

    chapter_meta_path = root / "data" / "chapter_meta.json"
    chapter_meta_path.write_text(
        json.dumps(chapter_meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    claim_ledger_path = root / "data" / "claim_ledger.json"
    if entries:
        ledger["analysis_digest"] = analysis_review.digest(entries)
    write_ledger(claim_ledger_path, ledger)

    print(f"✓ 合并 {len(chapter_texts)} 章 → {report_md}")
    print(f"✓ 去重源标签 → {counter} 条引用写入 {citations_path}")
    print(f"✓ 汇总 {len(chapter_meta)} 份章节元数据 → {chapter_meta_path}")
    print(f"✓ 生成编辑前声明账本 → {claim_ledger_path}")
    if missing_meta:
        print(f"  ⚠ 有 {len(missing_meta)} 章缺少同名 .meta.json（旧草稿兼容模式）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
