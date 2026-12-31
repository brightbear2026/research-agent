"""Trace the reader's questions through planning, writing and final review.

Text anchors and provenance are checkable. Choosing a scope, interpreting a source
and judging whether the answer is useful remain the author's and reviewer's jobs.
"""
from __future__ import annotations

from copy import deepcopy
import re

from markdown_it import MarkdownIt

if __package__:
    from . import question_alignment, report_visuals
    from .research_quality import planned_questions
else:
    import question_alignment
    import report_visuals
    from research_quality import planned_questions


# A single study can mix intents. These guide review, they do not dictate an outline.
INTENTS = {
    "describe": ("对象、时间与定义是否一致？哪些范围还没有覆盖？", "证据矩阵、对比图"),
    "compare": ("差异能否由口径或样本解释？移除参照对象后结论还成立吗？", "证据矩阵、对比图"),
    "explain": ("哪条过程记录能排除另一种解释？时间先后能否证明原因？", "因果图、时序图"),
    "evaluate": ("与谁、在什么条件下比较了哪项结果？替代指标能否代表结果？", "对比图、趋势图"),
    "forecast": ("哪些是已观察值？假设改变到什么程度会推翻预测？", "趋势图、决策图"),
    "design": ("哪些约束决定方案可行？哪些环节是建议，如何验证？", "架构图、时序图、决策图"),
    "explore": ("还存在哪些分歧或空白？什么新材料最可能改变认识？", "证据矩阵、产业链图"),
}
STATUSES = {"answered": "已回答", "partial": "部分回答", "inferred": "有依据的推断",
            "proposed": "待验证方案", "unresolved": "未解决"}


def _norm(value):
    return re.sub(r"\s+", "", value)


def question_key(value):
    """Compare the whole question, ignoring an optional heading number and final question mark."""
    title = re.sub(r"^\s*(?:\d{1,2}[.．](?!\d)|\d{1,2}[、)）])\s*", "", value)
    return _norm(title).rstrip("？?")


def _text(value):
    return isinstance(value, str) and value.strip() not in ("", "-", "TODO", "待填", "待核", "…", "...")


def _list(items):
    return (isinstance(items, list) and bool(items) and all(_text(s) for s in items)
            and len(set(map(_norm, items))) == len(items))


def enabled(brief, state=None):
    if "synthesis_review" in brief and brief["synthesis_review"] is not True:
        raise ValueError("synthesis_review 须为 true")
    on = brief.get("synthesis_review", False)
    if "editorial_review" in brief and (brief["editorial_review"] is not True or not on):
        raise ValueError("editorial_review 须与 synthesis_review 一起启用")
    if (state or {}).get("kickoff_editorial_review") and not brief.get("editorial_review"):
        raise ValueError("不能取消启动时登记的总编辑复核")
    if (state or {}).get("kickoff_questions") or (state or {}).get("outline_synthesis"):
        if not on:
            raise ValueError("不能取消已登记的原题复核")
    if on and (not _list(brief.get("questions")) or brief.get("semantic_review") is not True
               or brief.get("cross_source_review") is not True):
        raise ValueError("请保留语义与跨来源复核，并在启动时把原始问题逐条登记到 questions")
    if (state or {}).get("kickoff_questions", brief.get("questions")) != brief.get("questions"):
        raise ValueError("不能删改启动时的原始问题，请在其下增补研究问题")
    question_alignment.kickoff(brief, state, INTENTS)
    return on


def resolved_analysis(brief):
    """A decision inherits its original question's exclusions, even after replanning."""
    analyses = brief.get("analysis_plan", {})
    if not brief.get("synthesis_review"):
        return analyses
    if not isinstance(analyses, dict):
        raise ValueError("analysis_plan 须为对象")
    links = brief.get("question_map", {})
    resolved = deepcopy(analyses)
    for did, problem in resolved.items():
        if not isinstance(problem, dict):
            raise ValueError(f"{did} 分析计划须为对象")
        key = problem.get("original", "M1" if len(links) == 1 else None)
        if not isinstance(key, str) or key not in links:
            raise ValueError(f"{did} 请在 original 中指定原题编号")
        link = links[key]
        intent = problem.setdefault("intent", link["intent"])
        if intent not in INTENTS:
            raise ValueError(f"{did} 须说明本题要验证什么 intent")
        if link["intent"] == "evaluate":
            if intent != "evaluate" or problem.setdefault("outcome", link["outcome"]) != link["outcome"]:
                raise ValueError(f"{did} 不可降低效果评估要求或更换结果指标")
        aliases = problem.get("background_organizations", [])
        if not isinstance(aliases, list) or not all(map(_text, aliases)):
            raise ValueError(f"{did} 仅供背景的机构名须为数组")
        if link.get("background_organizations"):
            problem["background_organizations"] = list(dict.fromkeys(link["background_organizations"] + aliases))
    return resolved


def plan(brief, state=None, *, extending=False):
    """Freeze wording, not just IDs. A replan may append checks, never narrow them."""
    if not enabled(brief, state):
        return None
    labels = brief.get("p0_question_text")
    required = {f"{c}/{q}" for c, q in planned_questions(brief.get("p0_questions"))}
    if not isinstance(labels, dict) or set(labels) != required or not all(map(_text, labels.values())):
        raise ValueError("p0_question_text 请按 chNN/Q1 登记全部 P0 题目原文")
    links = brief.get("question_map")
    keys = {f"M{i}" for i in range(1, len(brief["questions"]) + 1)}
    if not isinstance(links, dict) or set(links) != keys:
        raise ValueError("question_map 须按 questions 的顺序覆盖全部原题 M1、M2 等")
    seen = set()
    for key, row in links.items():
        if (not isinstance(row, dict) or row.get("intent") not in INTENTS
                or not _list(row.get("parts")) or not set(row["parts"]) <= required
                or not _text(row.get("visual"))):
            raise ValueError(f"{key} 请指定 intent、关联 P0 的 parts 与 visual 表达计划")
        if "background_organizations" in row and not _list(row["background_organizations"]):
            raise ValueError(f"{key} background_organizations 请登记本题仅作背景的机构名")
        if row["intent"] == "evaluate" and not _text(row.get("outcome")):
            raise ValueError(f"{key} 须说明比较结果 outcome")
        seen.update(row["parts"])
    if seen != required:
        raise ValueError(f"以下 P0 未关联原题 {sorted(required-seen)}")
    resolved_analysis(brief)
    frozen = deepcopy({k: brief[k] for k in ("questions", "p0_question_text", "question_map")})
    if brief.get("editorial_review"):
        frozen["editorial_review"] = True
    if "question_understanding" in brief:
        question_alignment.outline(brief)
        frozen["question_understanding"] = deepcopy(brief["question_understanding"])
    old = (state or {}).get("outline_synthesis")
    if old and old.get("editorial_review") and not brief.get("editorial_review"):
        raise ValueError("不能取消大纲登记的总编辑复核")
    if old and extending:
        for key, value in old["p0_question_text"].items():
            if labels.get(key) != value:
                raise ValueError(f"{key} 改变了大纲中的题目")
        for key, value in old["question_map"].items():
            if (key not in links or not set(value["parts"]) <= set(links[key]["parts"])
                    or any(value.get(k) != links[key].get(k) for k in ("intent", "outcome", "background_organizations"))):
                raise ValueError(f"{key} 不能删减原题范围或改变研究目的")
        if old["questions"] != frozen["questions"]:
            raise ValueError("原题已更改")
    elif old and old != frozen:
        raise ValueError("原题与大纲不符，新增问题请使用 replan")
    return frozen


def check_wording(brief, questions):
    for key, text in brief["p0_question_text"].items():
        if key not in questions or _norm(questions[key]["question"]) != _norm(text):
            raise ValueError(f"{key} 章节问题与大纲原文不一致，请恢复原问题或另加问题")


def _document(text):
    text = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", text, count=1, flags=re.S)
    text = re.split(r"(?m)^#{1,3}\s+(?:参考文献|证据与方法附件|附录)\s*$", text, maxsplit=1)[0]
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(text)
    return text, tokens


def _visible(token):
    return "".join(c.content for c in token.children or [] if c.type == "text").strip()


def inventory(text):
    """Use the renderer's own blocks, excluding pictures, repeated SVG variants and code."""
    text, tokens = _document(text)
    charts, sections = {}, {}
    active = "摘要"
    blocks = {i: (name, title, rows) for i, _, name, title, rows in report_visuals._blocks(tokens, text)}
    for i, token in enumerate(tokens):
        if token.type == "heading_open" and token.level == 0 and token.tag == "h1":
            title = _visible(tokens[i + 1])
            chapter = re.match(r"第\s*(\d+)\s*章", title)
            if chapter:
                active = f"ch{int(chapter[1]):02d}"
                sections[active] = {"title": title, "charts": []}
        if i in blocks:
            kind, title, table = blocks[i]
            key = f"V{len(charts)+1}"
            charts[key] = {"kind": kind, "title": re.sub(r"(?:\[\d+\])+$", "", title).strip(),
                           "chapter": active}
            if kind == "决策图":
                charts[key]["steps"] = table[1:]
            if active in sections:
                sections[active]["charts"].append(key)
    return {"charts": charts, "sections": sections}


def suggestions(brief, chapters, text):
    """A missing picture is a prompt to consider one, never a per-chapter quota."""
    data = inventory(text)
    prompts = {}
    for key, row in brief.get("question_map", {}).items():
        intent = row["intent"]
        prompt, examples = INTENTS[intent]
        prompts[key] = {"question": brief["questions"][int(key[1:])-1], "probe": prompt,
                        "consider": examples, "plan": row["visual"]}
    data["questions"] = prompts
    data["condition_signals"] = condition_signals(text, data["charts"])
    for ch in chapters:
        section = data["sections"].get(ch["chapter_id"])
        if not section or section["charts"]:
            continue
        topic = " ".join(str(ch.get(k, "")) for k in ("title", "reader_question", "thesis"))
        options = [
            ("趋势图", r"趋势|演变|周期|预测|历年|增速"),
            ("时序图", r"流程|交接|阶段|路径|协同|过程"),
            ("因果图", r"机制|影响|原因|归因|驱动"),
            ("架构图", r"结构|系统|职责|组织|角色|分工|权限|负责人|协作"),
            ("决策图", r"选择|取舍|条件|门槛|判定|决策|是否"),
            ("证据矩阵", r"分歧|差异|对照|对比|分类|比较|争议|分层|划分|层级"),
        ]
        section["consider"] = [label for label, pattern in options if re.search(pattern, topic)]
    return data


def prepare(form, brief, questions, body, excluded=None):
    check_wording(brief, questions)
    charts = inventory(body)["charts"]
    form["originals"] = {}
    for key, link in brief["question_map"].items():
        ctx = {"question": brief["questions"][int(key[1:])-1], **link,
               "probe": INTENTS[link["intent"]][0],
               "statuses": {k: questions[k]["status"] for k in link["parts"]}}
        if "question_understanding" in brief:
            ctx["understanding"] = deepcopy(brief["question_understanding"][key])
            ctx["indirect_evidence"] = question_alignment.evidence_checks(
                ctx["understanding"], link, questions, (excluded or {}).get(key, {}))
        if link.get("background_organizations"):
            ctx["background_only"] = excluded[key]
        form["originals"][key] = {"context": ctx, "status": "", "answer": "", "limit": "",
                                  "assessment": "", "visuals": [], "visual_reason": ""}
        if link["intent"] == "evaluate":
            form["originals"][key]["contrast"] = ""
        if link["intent"] == "forecast":
            form["originals"][key].update(assumption="", change_if="")
    form["charts"] = charts
    signals = condition_signals(body, charts)
    form["decision_checks"] = {key: {"passage": "", "conditions": [], "assessment": "",
                                     "signals": [item for item in signals if item["chart"] == key]}
                               for key, chart in charts.items() if chart["kind"] == "决策图"}


# Editorial prompts only. A proxy measurement or a lack of data cannot be
# interpreted mechanically. Reviewers decide whether the claim is justified.
_GROUP = re.compile(
    r"(?:大型|头部|主流|核心)(?:(?!与|或|的|和|且)[\u4e00-\u9fffA-Za-z]){0,5}?"
    r"(?:平台|厂商|企业|机构|团队|医院|学校|客户|供应商|服务商)"
)
_RATING = re.compile(r"(?:信心|置信度|把握)(?:为|是|[:：]|有)?(?:较高|较低|中等|高|低)(?!于|达)")
_HYPOTHESIS = re.compile(r"(?<![A-Za-z0-9])H[1-9]\d*(?![A-Za-z0-9])")


def summary_notes(body: str) -> list[tuple[str, str]]:
    """Flag potentially unclear answers in visible summary prose, never grade them."""
    _, tokens = _document(re.split(r"(?m)^#\s+第\s*\d+\s*章", body, maxsplit=1)[0])
    questions, intro, current = [], [], None
    in_summary = False
    for i, token in enumerate(tokens):
        if token.level != 0:
            continue
        if token.type == "heading_open":
            title = _norm(_visible(tokens[i + 1]))
            if token.tag in ("h1", "h2", "h3"):
                current = None
            if title in ("综合摘要", "执行摘要", "原题全文", "研究摘要"):
                in_summary = True
            elif token.tag == "h1":
                in_summary = False
            elif token.tag == "h3" and in_summary:
                current = []
                questions.append((title, current))
        elif in_summary and token.type == "paragraph_open":
            prose = _norm(_visible(tokens[i + 1]))
            if current is not None:
                current.append(prose)
            elif not questions:
                intro.append(prose)

    notes = []
    for index, (title, paragraphs) in enumerate(questions, 1):
        answer = next((p for p in paragraphs if re.match(r"^(?:【研究判断】|判断|结论)", p)), "")
        if not answer:
            continue
        label = f"摘要第{index}题"
        messages = []
        explanation = "".join(intro + paragraphs)
        for group in dict.fromkeys(_GROUP.findall(answer)):
            if not re.search(re.escape(group) + r"(?:[（(]|[，,]?(?:如|例如|包括|指|是指|即|特指))"
                             + r"|(?:称为|归为|定义为|这类|等)" + re.escape(group), explanation):
                messages.append(f"{label}的“{group}”指谁？首次出现时给出识别条件或具体例子。")
        if _RATING.search(answer) and not re.search(r"(?:信心|置信度|把握|评级).{0,8}(?:标准|分级|分为|依据|定义为)|按.{1,12}(?:分级|评级)|(?:中等|低|高)(?:信心|置信度)(?:指|表示)", explanation):
            messages.append(f"{label}给了信心等级。请说明针对哪项判断、依据哪条分级规则，或直接写能确认和仍未知的事。")
        if (re.search(r"还是|哪(?:一)?(?:方|类|家|种|个)|谁", title)
                and re.search(r"独占|通吃|各有优势|均可受益|分层受益|都能受益", answer)
                and not re.search(r"(?:难以|无法|不能|不足以|尚难|尚不|还不|不宜)(?:直接)?(?:判断|确定|比较|区分|断定|确认|分出|知道|清楚)"
                                  r"|证据不足|更(?:有|高|低|快|多|少|优|适合|可能取得更多)", answer)):
            messages.append(f"{label}问的是相对优劣。说明按什么结果比较、哪方更有优势，或明确目前无法判断。")
        for match in _HYPOTHESIS.finditer(explanation):
            key = match.group()
            if re.search(r"(?:上半年|下半年|年|财年)$", explanation[:match.start()]):
                continue
            if not re.search(r"(?:假设|情景|解释|方案|路径)" + key + r"|"
                             + key + r"[（(:：]|[（(]" + key + r"[)）]", explanation[:match.end() + 1]):
                messages.append(f"{label}出现未解释的 {key}，请直接写出假设内容。")
                break
        notes.extend((question_key(title), msg) for msg in messages)
    return notes


def summary_signals(body: str) -> list[str]:
    return [note for _, note in summary_notes(body)]


def _passages(body, brief, *, reader_only=False):
    """Only visible prose can close a question. Do not let a chart attest to itself."""
    _, tokens = _document(body)
    sections = {k: [] for k in brief["question_map"]}
    prose, current, in_summary = [], None, True
    in_quote = 0
    chapter_start = None
    for i, t in enumerate(tokens):
        if reader_only:
            if t.type == "blockquote_open":
                in_quote += 1
            elif t.type == "blockquote_close":
                in_quote -= 1
            if in_quote:
                continue
        if t.type == "heading_open" and t.level == 0:
            title = _norm(_visible(tokens[i + 1]))
            if t.tag == "h1" and re.match(r"第\d+章", title):
                if in_summary:
                    chapter_start = len(prose)
                in_summary = False
            if in_summary and t.tag in ("h1", "h2", "h3"):
                current = None
                for index, q in enumerate(brief["questions"], 1):
                    if question_key(title) == question_key(q):
                        current = f"M{index}"
        if t.type == "paragraph_open" and not report_visuals.MARK.fullmatch(tokens[i+1].content):
            block = _visible(tokens[i+1]) if reader_only else _norm(_visible(tokens[i+1]))
            if reader_only and block.startswith(("决策问题", "待解释的问题")):
                current = None
            if block:
                prose.append(block)
                if current and in_summary:
                    sections[current].append(block)
    if len(sections) == 1 and not any(sections.values()) and in_summary is False:
        # A one-chapter short answer may omit a separate executive summary.
        if sum(t.type == "heading_open" and t.tag == "h1" and
               bool(re.match(r"第\s*\d+\s*章", _visible(tokens[i+1]))) for i, t in enumerate(tokens)) == 1:
            sections["M1"] = prose[chapter_start:] if reader_only else prose
    return sections, prose


def alignment_notes(brief, body):
    if not brief.get("question_understanding"):
        return []
    sections, _ = _passages(body, brief, reader_only=True)
    return [f"{key} {message}" for key, item in brief["question_understanding"].items()
            for message in question_alignment.prompts(question_alignment.inspect(item, sections[key]))]


def condition_signals(body, charts):
    """Flag the middle term of A、B与C when A and C appear together without B.

    A linguistic hint, never a verdict. The adjacent common phrases serve as
    anchors so an unrelated list does not become a requirement for every chart.
    """
    gates = {key: [_norm(r[0]) for r in chart["steps"]] for key, chart in charts.items() if "steps" in chart}
    if not gates:
        return []
    _, prose = _passages(body, {"questions": [], "question_map": {}})
    signals = []
    for block in sorted(set(prose)):
        for m in re.finditer(r"([\w]{2,16})、([\w]{2,16}?)(?:以及|并且|、|与|和|及)([\w]{2,16})", block):
            left, term, right = m.groups()
            for key, nodes in gates.items():
                if (not any(term in node for node in nodes)
                        and any(left[-3:] in node and right[:3] in node for node in nodes)):
                    signals.append({"chart": key, "term": term, "passage": m[0],
                                    "check": "正文并列的条件可能遗漏，请核对图中是否需要保留。"})
    return signals


def _anchor(value, paragraphs):
    return _text(value) and len(_norm(value)) >= 4 and any(_norm(value) in _norm(p) for p in paragraphs)


def validate(form, brief, questions, body, result, excluded=None):
    expected = {}
    prepare(expected, brief, questions, body, excluded)
    sections, prose = _passages(body, brief)
    rows = form.get("originals")
    if not isinstance(rows, dict) or set(rows) != set(expected["originals"]):
        raise ValueError("请逐项复核原始问题，不能用分章完成率代替")
    charts = expected["charts"]
    if form.get("charts") != charts:
        raise ValueError("图表已变化，请按交付稿重新复核")
    result["originals"] = {}
    for key, base in expected["originals"].items():
        row = rows[key]
        ctx = base["context"]
        if not isinstance(row, dict) or row.get("context") != ctx:
            raise ValueError(f"{key} 原题与拆分范围已变化")
        status = row.get("status")
        if status == "rework":
            result["errors"].append(f"{key} 原题需补研或修改摘要")
            result["follow_up"].append({"question": key, "reason": row.get("assessment")})
            continue
        if not isinstance(status, str) or status not in STATUSES or not _text(row.get("assessment")):
            raise ValueError(f"{key} 须评估原题回答程度和判断依据")
        if status == "answered" and any(s != "answered" for s in ctx["statuses"].values()):
            raise ValueError(f"{key} 仍有部分或未回答的子问题，请保留原题缺口")
        if (not all(_anchor(row.get(k), sections[key]) for k in ("answer", "limit"))
                or _norm(row["limit"]) == _norm(row["answer"])):
            raise ValueError(f"{key} 请在对应摘要原题下分别引用可见的回答和限制原句")
        if status == "answered" and ctx.get("background_only"):
            for part, indexes in ctx["background_only"].items():
                cited = [form["items"][part].get("source_index")]
                cited.extend(check.get("source_index") for check in
                             form.get("support", {}).get(part, {}).get("checks", []))
                if any(i in indexes for i in cited):
                    raise ValueError(f"{key} {part} 选择了仅供背景的材料，请核对原题的直接证据或保留缺口")
        if ctx["intent"] == "forecast" and status != "unresolved":
            if (not all(_anchor(row.get(k), sections[key]) for k in ("assumption", "change_if"))
                    or len({_norm(row[k]) for k in ("answer", "assumption", "change_if")}) != 3):
                raise ValueError(f"{key} 预测须分别引用摘要中可见的假设和改判条件")
        if status == "answered" and ctx["intent"] == "evaluate":
            excerpts = [pin["excerpt"] for part in ctx["parts"]
                        for i, pin in enumerate(questions[part]["sources"])
                        if i not in ctx.get("background_only", {}).get(part, [])]
            if (not _anchor(row.get("contrast"), list(map(_norm, excerpts)))
                    or _norm(ctx["outcome"]) not in _norm(row["answer"])):
                raise ValueError(f"{key} 效果结论须明确结果并提供可追溯的对照原文")
        visuals = row.get("visuals")
        if (not isinstance(visuals, list) or (visuals and (not _list(visuals) or not set(visuals) <= set(charts)))
                or not _text(row.get("visual_reason"))):
            raise ValueError(f"{key} 请选取已交付的分析图号，或说明不用图的理由")
        if not visuals and ctx["visual"] != "text":
            result["warnings"].append(f"{key} 图示计划改用文字或表格，请核对理由：{row['visual_reason']}")
        if "question_understanding" in brief:
            question_alignment.check_assessment(key, row, result)
        result["originals"][key] = {**row, "question": ctx["question"]}
    checks = form.get("decision_checks")
    if not isinstance(checks, dict) or set(checks) != set(expected["decision_checks"]):
        raise ValueError("每张决策图均须对照正文复核")
    for key, check in checks.items():
        signals = expected["decision_checks"][key]["signals"]
        if check.get("signals") != signals:
            raise ValueError(f"{key} 请保留决策图核对提示")
        for signal in signals:
            result["warnings"].append(f"{key} 请核对正文并列条件「{signal['term']}」是否遗漏")
        terms = check.get("conditions")
        passage = check.get("passage")
        if any(s["term"] not in str(check.get("assessment", "")) for s in signals):
            raise ValueError(f"{key} 请在 assessment 中逐项回应可能遗漏的条件")
        if not _anchor(passage, prose) or not _list(terms) or not _text(check.get("assessment")):
            raise ValueError(f"{key} 须引用图外的正文依据，列出必要条件并复核分支")
        nodes = [_norm(row[0]) for row in charts[key]["steps"]]
        for term in terms:
            if _norm(term) not in _norm(passage) or not any(_norm(term) in node for node in nodes):
                raise ValueError(f"{key} 正文与决策图没有共同覆盖条件「{term}」")
    result["visuals"] = {"count": len(charts), "decisions_checked": len(checks)}
    counts = {status: sum(r["status"] == status for r in result["originals"].values()) for status in STATUSES}
    result["original_summary"] = {"total": len(rows), **counts, "rework": len(rows) - sum(counts.values())}
