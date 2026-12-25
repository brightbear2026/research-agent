"""Read-only checks on Chinese terminology for one project, with Markdown locations."""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
import json
from pathlib import Path
import re

from markdown_it import MarkdownIt
import yaml

HEADER = ["原词", "语境与含义", "正文用语", "可用简称", "避免译法", "用词依据"]
HINTS = Path(__file__).resolve().parents[1] / "config/terminology.yaml"
MARKER = "<!-- terminology-v1 -->"
# Explicit quotations and titles can legitimately differ from the author's wording.
QUOTED = re.compile(r'“[^”\n]*”|「[^」\n]*」|《[^》\n]*》|"[^"\n]*"|https?://[^\s\u4e00-\u9fff]+')
SOURCE = re.compile(r"\[\[SRC\\?\|.*?\]\]")
FRONT = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", re.S)


@dataclass
class Audit:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    terms: int = 0


@dataclass(frozen=True)
class Term:
    original: str
    sense: str
    preferred: str
    aliases: tuple[str, ...]
    avoid: tuple[str, ...]


def _local_text(root: Path, rel: str) -> str:
    path = root / rel
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"{rel} 位于课题目录外")
    return path.read_text(encoding="utf-8-sig") if path.exists() else ""


def structured(text: str) -> bool:
    return MARKER in text or any("|" in s and "正文用语" in s and "避免译法" in s for s in text.splitlines())


def _variants(cell: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in re.split("[、;；]", cell) if x.strip() not in {"", "-", "—", "无"})


def _glossary(root: Path, audit: Audit) -> list[Term]:
    text = _local_text(root, "data/glossary.md")
    brief = json.loads(_local_text(root, "sources/delivery_brief.json") or "{}")
    required = brief.get("glossary_required", MARKER in text) if isinstance(brief, dict) else False
    if not isinstance(required, bool):
        raise ValueError("glossary_required 必须为布尔值")
    if not structured(text):
        if required:
            audit.errors.append("请按 templates/glossary.md 填写 data/glossary.md")
        elif text.strip():
            audit.warnings.append("旧版术语表未声明正文用语和避免译法，仅提示疑似问题")
        return []

    terms = []
    seen = {}
    found = False
    active = False
    cells = None
    lines = text.splitlines()
    for token in MarkdownIt("commonmark").enable("table").parse(text):
        if token.type == "table_open":
            active = False
        elif token.type == "tr_open":
            line = token.map[0]
            cells = []
        elif token.type == "inline" and cells is not None:
            cells.append(token.content.strip())
        elif token.type == "tr_close":
            row, cells = cells, None
            if row == HEADER:
                active = found = True
                continue
            if not active:
                continue
            loc = f"data/glossary.md:{line + 1}"
            raw = lines[line].strip().removeprefix("|").removesuffix("|")
            if len(row) != len(HEADER) or len(re.split(r"(?<!\\)\|", raw)) != len(HEADER):
                audit.errors.append(f"{loc} 请核对术语表列数")
                continue
            original, sense, preferred, aliases, avoid, basis = row
            if any(not _variants(s) for s in (original, sense, preferred, basis)) or len(_variants(preferred)) != 1:
                audit.errors.append(f"{loc} 需填写原词、语境与含义、唯一正文用语及用词依据")
                continue
            key = (original.casefold(), sense)
            if key in seen:
                audit.errors.append(f"{loc} 与第 {seen[key]} 行重复定义 {original}（{sense}），请合并为一行")
                continue
            seen[key] = line + 1
            term = Term(original, sense, preferred, _variants(aliases), _variants(avoid))
            if set(term.avoid).intersection((preferred, *term.aliases)):
                audit.errors.append(f"{loc} 同一译法不能同时允许和排除")
                continue
            terms.append(term)
    if not found:
        audit.errors.append("data/glossary.md 表头与 templates/glossary.md 不一致")
    elif required and not terms and not audit.errors:
        audit.errors.append("data/glossary.md 尚未登记本课题的核心术语")
    return terms


def _visible(text: str):
    """Yield physical lines in visible prose, headings, captions and table cells."""
    if front := FRONT.match(text):
        for i, line in enumerate(front[1].splitlines(), 2):
            if match := re.match(r"^(?:title|subtitle):\s*(.+)", line):
                yield i, match[1].strip("'\"")
        text = "\n" * front[0].count("\n") + text[front.end():]
    quoted = 0
    skip_level = 0
    heading = 0
    for tok in MarkdownIt("commonmark", {"html": True}).enable("table").parse(SOURCE.sub("", text)):
        if tok.type in ("blockquote_open", "blockquote_close"):
            quoted += tok.nesting
        elif tok.type in ("heading_open", "heading_close"):
            heading = int(tok.tag[1:]) if tok.nesting == 1 else 0
        elif tok.type == "inline" and not quoted:
            if heading and (not skip_level or heading <= skip_level):
                excluded = {"目录", "参考文献", "参考资料", "参考来源", "术语表", "证据与方法附件"}
                skip_level = heading if tok.content.strip() in excluded else 0
            if skip_level:
                continue
            parts = []
            for child in tok.children or ():
                if child.type in ("text", "image"):
                    parts.append(child.content)
                elif child.type in ("hardbreak", "softbreak"):
                    parts.append("\n")
                elif child.type in ("code_inline", "html_inline"):
                    parts.append(" ")
            for i, line in enumerate("".join(parts).split("\n"), tok.map[0] + 1):
                clean = QUOTED.sub(" ", line).strip()
                if clean:
                    yield i, clean


def _pattern(words):
    # Longest literal first so an approved compound protects its shorter components.
    def literal(word):
        start = r"(?<![A-Za-z0-9_])" if re.match("[A-Za-z0-9_]", word) else ""
        end = r"(?![A-Za-z0-9_])" if re.search("[A-Za-z0-9_]$", word) else ""
        return start + re.escape(word) + end

    return re.compile("|".join(literal(word) for word in sorted(words, key=lambda s: (-len(s), s))))


def _where(locations, all_locations):
    if all_locations or len(locations) <= 3:
        return "、".join(dict.fromkeys(locations))
    return "、".join(list(dict.fromkeys(locations))[:3]) + f" 等 {len(locations)} 处"


def _check_bilingual(lines, terms, avoid, audit):
    """Review labelled translations against their own concept, including multi-sense terms."""
    known = defaultdict(set)
    for term in terms:
        for form in (term.original, *term.aliases):
            known[form.casefold()].update((term.preferred, *term.aliases))
    pairs = defaultdict(dict)
    label = re.compile(
        r"(?:^|[、：。；]|称为|译为|即)\s*([\u4e00-\u9fff]{2,12})\s*[（(]\s*"
        r"([A-Za-z][A-Za-z0-9.+-]*(?:[ \t]+[A-Za-z0-9.+-]+){0,6})"
        r"(?:\s*[,，]\s*[A-Z][A-Z0-9.-]+)?\s*[）)]"
    )
    for loc, line in lines:
        for zh, en in label.findall(line):
            # Unknown acronyms in parentheses are often teams, sources or units.
            if len(en) < 2 or zh in avoid or (en.isupper() and en.casefold() not in known):
                continue
            pairs[en.casefold()].setdefault(zh, (loc, en))
    for key, meanings in pairs.items():
        if key in known:
            other = [zh for zh in meanings if zh not in known[key]]
            if other:
                loc, en = meanings[other[0]]
                suggestions = "、".join(sorted(known[key]))
                audit.warnings.append(
                    f"{loc} “{en}”标作“{other[0]}”，请与术语表的“{suggestions}”核对。"
                    "若属于其他义项，请分行登记"
                )
        elif len(meanings) > 1:
            first, second = list(meanings)[:2]
            loc, en = meanings[first]
            audit.warnings.append(
                f"“{en}”有不同中文表述：{loc} “{first}”、{meanings[second][0]} “{second}”。"
                "核对是否同义，若含义不同请说明语境"
            )


def check(root: Path, documents: list[tuple[str, str]], *, all_locations: bool = False) -> Audit:
    audit = Audit()
    try:
        terms = _glossary(root, audit)
        profiles = yaml.safe_load(HINTS.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        audit.errors.append(f"无法读取术语表或配置：{exc}")
        return audit
    audit.terms = len(terms)
    lines = [(f"{name}:{n}", line) for name, text in documents for n, line in _visible(text)]
    corpus = "\n".join(line for _, line in lines)
    hints = {}
    for profile in profiles:
        relevant = any(cue in corpus for cue in profile["cues"])
        for original, forms, note in profile["hints"]:
            for term in terms:
                if term.original.casefold() == original.casefold() and term.preferred in forms:
                    audit.warnings.append(f"术语表将 {original} 写作“{term.preferred}”，请复核依据。{note}")
            if relevant:
                for form in forms:
                    hints[form] = f"{profile['topic']} · {original}，{note}"

    approved = {word for term in terms for word in (term.preferred, *term.aliases)}
    avoid = defaultdict(list)
    for term in terms:
        for word in term.avoid:
            avoid[word].append(term)
    _check_bilingual(lines, terms, avoid, audit)
    # Do not let a broad advisory phrase mask a shorter project-specific rule.
    hits = defaultdict(list)
    first = {}
    words = approved | set(avoid) | {term.original for term in terms}
    if words:
        pattern = _pattern(words)
        for index, (loc, line) in enumerate(lines):
            for match in pattern.finditer(line):
                hits[match[0]].append(loc)
                first.setdefault(match[0], index)
    for word, choices in avoid.items():
        if hits[word]:
            alternatives = "、".join(f"{t.preferred}（{t.sense}）" for t in choices)
            if word in approved or len(choices) > 1:
                audit.warnings.append(f"{_where(hits[word], all_locations)} “{word}”涉及多个义项，按语境核对 {alternatives}")
            else:
                audit.errors.append(f"{_where(hits[word], all_locations)} “{word}”与课题约定不符，建议用“{choices[0].preferred}”（{choices[0].original}，{choices[0].sense}）")
    # One original can refer to several distinct concepts. An occurrence only
    # needs the corresponding Chinese term, not every other registered meaning.
    expansions = defaultdict(set)
    for term in terms:
        for word in (term.original, *term.aliases):
            expansions[word].add(term.preferred)
    for word, names in expansions.items():
        if word not in first or word in names or word in avoid:
            continue
        if all(first[word] < first.get(name, len(lines)) for name in names):
            options = "、".join(sorted(names))
            audit.warnings.append(f"{hits[word][0]} 首次使用“{word}”时请说明含义。术语表用语：{options}")

    if hints:
        # A longer registered phrase may contain a shorter literal from the hint list.
        review = hints.keys() - approved - avoid.keys()
        candidates = _pattern(approved | set(avoid) | set(hints))
        positions = defaultdict(list)
        for loc, line in lines:
            for match in candidates.finditer(line):
                if match[0] in review:
                    positions[match[0]].append(loc)
        for word, locations in positions.items():
            audit.warnings.append(f"{_where(locations, all_locations)} 核对“{word}”的含义。{hints[word]}")
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description="检查本课题术语，不修改报告或术语表")
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--drafts", action="store_true", help="检查章节草稿和跨章综合")
    parser.add_argument("--all-locations", action="store_true", help="列出每个待核词的全部命中行")
    args = parser.parse_args()
    folder = args.root / "report"
    paths = sorted(folder.glob("_draft_ch*.md")) if args.drafts else [folder / "research_report.md"]
    if args.drafts and (folder / "_synthesis.md").exists():
        paths.insert(0, folder / "_synthesis.md")
    if not paths or any(not p.is_file() for p in paths):
        parser.error("未找到相应的报告或草稿")
    try:
        documents = [(p.name, _local_text(args.root, f"report/{p.name}")) for p in paths]
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    audit = check(args.root, documents, all_locations=args.all_locations)
    for detail in audit.errors:
        print("错误：", detail)
    for detail in audit.warnings:
        print("待核：", detail)
    print(f"术语 {audit.terms} 条，错误 {len(audit.errors)} 项，待核 {len(audit.warnings)} 项")
    return int(bool(audit.errors))


if __name__ == "__main__":
    raise SystemExit(main())
