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
    style: list[str] = field(default_factory=list)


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

    return _parse_table(text, required, audit)


def _parse_table(text: str, required: bool, audit: Audit) -> list[Term]:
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


def _sections(text: str):
    """Yield physical lines in visible prose, headings, captions and table cells."""
    if front := FRONT.match(text):
        for i, line in enumerate(front[1].splitlines(), 2):
            if match := re.match(r"^(?:title|subtitle):\s*(.+)", line):
                yield i, match[1].strip("'\""), -1
        text = "\n" * front[0].count("\n") + text[front.end():]
    quoted = 0
    skip_level = 0
    heading = 0
    section = 0
    for tok in MarkdownIt("commonmark", {"html": True}).enable("table").parse(SOURCE.sub("", text)):
        if tok.type in ("blockquote_open", "blockquote_close"):
            quoted += tok.nesting
        elif tok.type in ("heading_open", "heading_close"):
            heading = int(tok.tag[1:]) if tok.nesting == 1 else 0
        elif tok.type == "inline" and not quoted:
            if heading:
                section += 1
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
                    yield i, clean, section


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


def _profiles() -> list[dict]:
    return yaml.safe_load(HINTS.read_text(encoding="utf-8"))


def suggestions(root: Path, topics: list[str], personal: bool = False) -> str:
    """Read only the selected topics. No automatic adoption, even of personal choices."""
    if not root.is_dir():
        raise ValueError("请先创建课题目录")
    catalog = {p["topic"]: p for p in _profiles()}
    if not topics or set(topics) - set(catalog):
        raise ValueError("可选领域：" + "、".join(catalog))
    by_origin = defaultdict(list)
    files = [("课题", root, "data/glossary.md")]
    if personal:
        files.append(("个人候选", HINTS.parents[1], "glossary.local.md"))
    for label, folder, name in files:
        text = _local_text(folder, name)
        if not structured(text):
            if label == "个人候选":
                raise ValueError("请按 templates/glossary.md 的格式填写仓库根目录 glossary.local.md")
            continue
        audit = Audit()
        terms = _parse_table(text, False, audit)
        if audit.errors:
            raise ValueError("、".join(audit.errors).replace("data/glossary.md", name))
        for term in terms:
            by_origin[term.original.casefold()].append((label, term))

    lines = ["候选用语仅供选词。先查原文和行业中文用例，再把采用的义项和依据登记到课题术语表。"]
    for topic in dict.fromkeys(topics):
        profile = catalog[topic]
        lines.extend(["", "## " + topic, ""])
        lines.extend("- " + q for q in profile["questions"])
        lines.append("")
        for original, preferred, _, note in profile["terms"]:
            choices = by_origin[original.casefold()]
            registered = [t for label, t in choices if label == "课题"]
            if choices:
                for label, t in choices:
                    if label == "课题" or not registered:
                        if original.casefold() == t.preferred.casefold():
                            lines.append(f"- {t.preferred}（{t.sense}）　保留原文〔{label}〕")
                        else:
                            lines.append(f"- {original}（{t.sense}）　{t.preferred}〔{label}〕")
            elif original.casefold() == preferred.casefold():
                lines.append(f"- {preferred}　保留原文。{note}")
            else:
                lines.append(f"- {original}　{preferred}。{note}")
    return "\n".join(lines)


# Phrase-level coaching, never a mechanical rewrite. Preserve modality and evidence limits.
EDITING = [
    (r"进一步做好各项工作|(?:根据|结合)实际情况灵活应对",
     "列出具体行动和触发条件。材料未给出执行标准时，说明还缺哪项信息"),
    (r"暂缓扩围|稳步扩围|有序扩围|启动扩围|扩大试点范围后再行研判",
     "写清具体做法、适用对象与重新决定的条件。例如先不向其他产线推广，核对两份复机记录后再决定"),
    (r"持续赋能|形成抓手|落实闭环|做实抓手|强化协同联动|后续视情况推进",
     "写明谁要做什么、依据哪份记录判断是否完成，以及什么情况下改变做法"),
    (r"被设计(?:成用来|用于|用来|为能够)|被构建用于", "说明设计目标。可写“设计目标是……”，没有实测依据时保留目标与实际效果的区别"),
    (r"被广泛认为是|被普遍认为是|被视作为", "具体是谁这样判断？列出判断者及依据，避免把个别观点扩大为共识"),
    (r"赋能|使能企业|提供全方位的支持", "补全谁做什么、作用于谁。材料只给出目标时说明尚未披露实现方式"),
    (r"实现(?:了)?对[^，。！？；\n]{1,20}的(?:全面|全方位|实时|统一)?(?:监控|检测|分析|管理|防护|识别|管控)",
     "用具体动词交代操作主体，保留条件与频率。例如“网关实时检查请求”"),
    (r"(?:进行|实施)(?:了)?(?:相应的|相关的|有效的|必要的)?(?:分析|检测|检查|监控|管理|评估|识别|验证)(?:操作|工作)",
     "直接写分析、检查或验证的对象。若表示已完成，保留“已”及完成时间"),
    (r"在[^，。！？；\n]{2,12}方面(?:发挥|扮演)(?:了|着)?(?:至关重要|举足轻重|重要|关键)的(?:作用|角色)",
     "说明影响哪个环节、如何影响，缺少因果证据时只描述已观察到的变化"),
    (r"提供(?:了)?(?:端到端|全栈|全链路|全面|细粒度|实时)的?可见性",
     "写清谁能看到哪些请求、日志或状态，哪些环节看不到。可见范围不能代替处置效果"),
]


def _editor_notes(lines, protected, all_locations):
    mask = _pattern(protected) if protected else None
    positions = defaultdict(list)
    for loc, line in lines:
        spans = [m.span() for m in mask.finditer(line)] if mask else []
        for pattern, note in EDITING:
            for hit in re.finditer(pattern, line):
                if not any(start <= hit.start() and hit.end() <= end for start, end in spans):
                    positions[note].append((loc, hit[0]))
                    break
    for note, hits in positions.items():
        places = _where([loc for loc, _ in hits], all_locations)
        yield f"{places} 核对“{hits[0][1]}”。{note}"


def _domain_notes(scopes, profiles, approved, avoided, all_locations):
    """Limit each cue to one Markdown section in one document, including its heading."""
    for profile in profiles:
        cues = _pattern(profile["cues"])
        forms = {word: (original, note) for original, _, words, note in profile["terms"] for word in words}
        pairs = profile.get("variants", [])
        variants = {word for pair in pairs for word in pair}
        protected = approved | avoided
        matcher = _pattern(protected | set(forms) | variants | set(profile.get("ignore", [])))
        positions = defaultdict(list)
        for lines in scopes:
            if not any(cues.search(line) for _, line in lines):
                continue
            for loc, line in lines:
                for hit in matcher.finditer(line):
                    word = hit[0]
                    if word in variants or (word in forms and word not in protected):
                        positions[word].append(loc)
        for word, locations in positions.items():
            if word in forms and word not in protected:
                original, note = forms[word]
                yield f"{_where(locations, all_locations)} 核对“{word}”的含义。{profile['topic']} · {original}，{note}"
        for left, right in pairs:
            if left in positions and right in positions and not {left, right} <= protected:
                yield (f"{positions[left][0]} “{left}”与 {positions[right][0]} “{right}”同时出现。"
                       "若表示同一概念请统一，若对象不同请说明区别")


def check(root: Path, documents: list[tuple[str, str]], *, all_locations: bool = False,
          writing_skill: Path | None = None) -> Audit:
    audit = Audit()
    try:
        terms = _glossary(root, audit)
        profiles = _profiles()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        audit.errors.append(f"无法读取术语表或配置：{exc}")
        return audit
    audit.terms = len(terms)
    scopes = defaultdict(list)
    for i, (name, text) in enumerate(documents):
        for n, line, section in _sections(text):
            scopes[i, section].append((f"{name}:{n}", line))
    lines = [row for group in scopes.values() for row in group]
    for profile in profiles:
        for original, _, forms, note in profile["terms"]:
            for term in terms:
                if term.original.casefold() == original.casefold() and term.preferred in forms:
                    audit.warnings.append(f"术语表将 {original} 写作“{term.preferred}”，请复核依据。{note}")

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

    audit.warnings.extend(_domain_notes(scopes.values(), profiles, approved, set(avoid), all_locations))
    audit.style.extend(_editor_notes(lines, approved, all_locations))
    if writing_skill is not None:
        if __package__:
            from .skill_support import writing_notes
        else:
            from skill_support import writing_notes
        try:
            notes = writing_notes(writing_skill, lines, approved)
            audit.style.extend(notes if all_locations else notes[:20])
            if not all_locations and len(notes) > 20:
                audit.style.append(f"还有 {len(notes)-20} 条外部建议，使用 --all-locations 查看")
        except (ValueError, OSError) as exc:
            audit.warnings.append(f"外部中文检查未完成，已保留内置检查。{exc}")
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description="检查本课题术语，不修改报告或术语表")
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--writing-skill", type=Path, help="仅指定受信的 no-ai-style-writing 根目录。只给建议")
    parser.add_argument("--drafts", action="store_true", help="检查章节草稿和跨章综合")
    parser.add_argument("--all-locations", action="store_true", help="列出每个待核词的全部命中行")
    parser.add_argument("--suggest", action="append", metavar="领域",
                        help="列出候选译名和调研问题。可重复指定企业销售、AI 智能体、安全运营、半导体与算力、财务与经营")
    parser.add_argument("--personal", action="store_true", help="仅为选词显式读取个人 glossary.local.md")
    args = parser.parse_args()
    if args.suggest:
        if args.drafts or args.all_locations or args.writing_skill:
            parser.error("--suggest 用于选词，请另行检查稿件")
        try:
            print(suggestions(args.root, args.suggest, args.personal))
        except (ValueError, OSError, yaml.YAMLError) as exc:
            parser.error(str(exc))
        return 0
    if args.personal:
        parser.error("--personal 只能与 --suggest 一起使用")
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
    audit = check(args.root, documents, all_locations=args.all_locations, writing_skill=args.writing_skill)
    for detail in audit.errors:
        print("错误：", detail)
    for detail in audit.warnings:
        print("待核：", detail)
    for detail in audit.style:
        print("中文表达：", detail)
    print(f"术语 {audit.terms} 条，错误 {len(audit.errors)} 项，术语待核 {len(audit.warnings)} 项，表达建议 {len(audit.style)} 项")
    return int(bool(audit.errors))


if __name__ == "__main__":
    raise SystemExit(main())
