"""Read-only study of decisions, rival hypotheses and affordable next checks."""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal, InvalidOperation
import io
import json
from pathlib import Path
import re

from markdown_it import MarkdownIt

if __package__:
    from . import adaptive, analysis_review, discovery, synthesis
    from .source_identity import background_sources, canonical_url_key
else:
    import adaptive
    import analysis_review
    import discovery
    import synthesis
    from source_identity import background_sources, canonical_url_key


# Prompts for the researcher, not verdicts. Apply only to visible prose.
TESTS = {
    "stability": (r"(?:(?:改判信号|调整依据|淘汰标准).{0,28}(?:没有(?:任何)?[^，。；]{0,10}(?:变化|进出|调整)|不变|未变|零变动)"
                  r"|(?:没有(?:任何)?[^，。；]{0,10}(?:变化|进出|调整)|不变|未变|零变动).{0,14}(?:说明|可见|意味着|证明|表明))",
                  "如果对象一直符合标准，也会看到相同结果吗？比较临界对象与落选对象，检查被否决的例外。"),
    "missing": (r"(?:未披露|未公开|未见|没(?:有)?找到).{0,12}(?:可见|表明|说明|证明|因此).{0,8}(?:没有|不存在|从未|未建立)",
                "资料不可见和制度不存在能否区分？找可观察的执行记录。"),
    "selection": (r"(?:高于|低于|差距|增长|下降|上升).{0,22}(?:证明|说明|因此|归因于).{0,16}(?:带来|有效|导致|改善|提升|增加|降低)",
                  "先有差异才得到投入，还是投入造成差异？若不采取行动，同类对象的趋势如何？"),
    "average": (r"(?:均值|人均|平均).{0,25}(?:最多|上限|必然|一定|足以|可(?:以)?保证|能承诺|可承诺)",
                "平均工作量能代表上限吗？需要分布、空闲时间和高峰负荷。"),
    "authority": (r"(?:参加|参与|复核|主持|列席).{0,24}(?:说明|所以|证明|因此|可见).{0,14}(?:审批|决定|拍板|决策权)",
                 "参与和最终决定权如何区分？找授权记录和一次被否决的申请。"),
    "causal": (r"(?:上线|调整|改革|实施|改造|引入|推出|启用)后.{0,25}(?:所以|表明|说明|证明|可见|可归因)",
               "还有哪些同期变化？找未实施的对照对象和机制发生的记录。"),
}
PROMPTS = {
    "selection": (r"名单|筛选|入选|分层|重点客户|试点组|对照组|入围|获批",
                  "什么因素同时影响入选和结果？若对调临界对象，额外投入还值得吗？"),
    "incentive": (r"指标|考核|配额|奖励|处罚|达标率|淘汰率|强制",
                  "如果只优化这项指标，能否让数字变好却让实际结果变差？查对应的代价。"),
    # Look for scarcity or allocation. A protected resource, a library resource
    # or the verb in “编制报告” alone says nothing about competing uses.
    "resource": (r"工时|名额|排班|人手|人员配备|可用时间|(?:人员|岗位|事业|行政)编制"
                 r"|(?:资源|编制)(?:如何|怎么|是否|应当|需要|的)?(?:配置|分配|调配|投入|短缺|不足|有限|受限|紧张|稀缺|上限|约束)"
                 r"|(?:分配|调配|争夺|挤占|稀缺|有限|紧缺|投入|增减|压缩)(?:的|更多|现有|有限的)?(?:资源|编制)",
                 "在现有约束下，增加这一项投入会挤占哪些其他用途？比较各方案的收益和代价。"),
    "mechanism": (r"导致|有效性|因果|根因|成效|归因|增长",
                  "有没有一种相反的原因也能解释结果？哪条过程记录能区分两种原因？"),
}
DIMENSIONS = ("tokens", "tool_calls", "seconds")


def sentences(markdown):
    body = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", markdown, count=1, flags=re.S)
    body = re.split(r"(?m)^#{1,3}\s+参考文献\s*$", body, maxsplit=1)[0]
    body = re.sub(r"\[\[SRC\|[^\n]+?\]\]", "", body)
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(body)
    for i, token in enumerate(tokens):
        if token.type != "inline" or tokens[i - 1].type == "heading_open":
            continue
        text = "".join(t.content for t in token.children if t.type == "text")
        for part in re.split(r"(?<=[。！？!?])|\n", text):
            if part.strip():
                yield part.strip()


def challenges(markdown, nominated=()):
    """The researcher can flag a passage even when no heuristic recognises it."""
    rows = {}
    visible = list(sentences(markdown))
    for passage in visible:
        for kind, (pattern, check) in TESTS.items():
            match = re.search(pattern, passage)
            if match and not re.search(r"不能|无法|并不|不足以|未必", match[0]):
                key = analysis_review.digest([kind, passage])[:16]
                rows[key] = {"kind": kind, "passage": passage, "check": check}
    for item in nominated:
        quote = discovery._plain(item.get("passage"), "passage")
        check = discovery._plain(item.get("check"), "check")
        if not any(quote in p for p in visible):
            raise ValueError("主动指定的待核判断不在可见正文中")
        rows[analysis_review.digest([quote, check])[:16]] = {"kind": "custom", "passage": quote, "check": check}
    return rows


def prepare_review(form, rows):
    form["challenges"] = {key: {"context": row, "alternative": "", "test": "", "if_true": "",
                                "if_false": "", "verdict": "", "basis": ""} for key, row in rows.items()}


def validate_review(form, rows, body, result):
    filled = form.get("challenges", {})
    if not isinstance(filled, dict) or set(filled) != set(rows):
        raise ValueError("待质疑的判断与原稿不一致，请重新复核")
    visible = list(sentences(body))
    for key, context in rows.items():
        row = filled[key]
        if row.get("context") != context:
            raise ValueError("不能改写质疑对象或核查问题")
        if row.get("verdict") == "rework":
            result["follow_up"].append({"question": key, "reason": context["passage"],
                                        "search_for": row.get("test"), "stop_when": row.get("if_false")})
            result["errors"].append(f"{key} 待补研或修正判断")
            continue
        values = [discovery._plain(row.get(k), k) for k in ("alternative", "test", "if_true", "if_false", "basis")]
        if len(set(map(discovery._norm, values))) < len(values) or row.get("verdict") not in ("bounded", "supported"):
            raise ValueError(f"{key} 请逐项说明竞争解释、区分证据、相反结果下的行动和复核结论")
        if len(discovery._norm(values[-1])) < 4:
            raise ValueError(f"{key} 依据摘录过短，无法定位")
        if values[-1] in context["passage"] or not any(values[-1] in p for p in visible):
            raise ValueError(f"{key} 需引用另一句可见正文中的依据或限制，不能用原判断自证")
    result["challenges"] = len(rows)


def repeated_evidence(chapters):
    """Show where a single underlying document carries judgments in several chapters."""
    origins = {}
    for chapter in chapters:
        cid = chapter["chapter_id"]
        sources = {s["source_id"]: s for s in chapter.get("sources", [])}
        points = {p["evidence_id"]: p for p in chapter.get("data_points", [])}
        for claim in chapter.get("claims", []):
            if claim.get("priority") != "P0":
                continue
            for eid in claim.get("supporting_evidence_ids", []):
                for sid in points.get(eid, {}).get("source_ids", []):
                    source = sources.get(sid, {})
                    origin = canonical_url_key(source.get("origin_url") or source.get("url") or "")
                    if origin:
                        row = origins.setdefault(origin, {})
                        row.setdefault(cid, set()).add(claim["claim_id"] + "/" + eid)
    for origin, by_chapter in origins.items():
        if len(by_chapter) > 1:
            yield {"origin": origin, "links": {cid: sorted(ids) for cid, ids in by_chapter.items()},
                   "probe": "这些判断共用原始材料。暂时移除这份材料，哪些建议仍有独立支撑？"}


def opportunities(chapters):
    for chapter in chapters:
        for q in chapter.get("research_questions", []):
            if q.get("priority") != "P0":
                continue
            key = chapter["chapter_id"] + "/" + q["question_id"]
            for kind, (pattern, prompt) in PROMPTS.items():
                if any(re.search(pattern, part) for part in (q["question"], q.get("answer") or "")):
                    yield {"question": key, "kind": kind, "probe": prompt}


def allocate(agenda):
    """Choose the next probe, then re-evaluate after its outcome. Never spend or call a model."""
    limits = agenda.get("limits")
    if not isinstance(limits, dict) or not limits or set(limits) - set(DIMENSIONS):
        raise ValueError("limits 请登记本轮适用的 tokens、tool_calls 或 seconds 上限")
    def counts(obj, unknown=False):
        if not isinstance(obj, dict) or set(obj) != set(limits):
            raise ValueError("预算、已用、预留和每项估算的计量维度须一致")
        if any((type(n) is not int or n < 0) and not (unknown and n is None) for n in obj.values()):
            raise ValueError("预算和用量须为非负整数，未知实耗填 null")
        return obj
    counts(limits)
    used, reserve = counts(agenda.get("used"), True), counts(agenda.get("reserve"))
    remaining = {k: None if used[k] is None else max(0, n - used[k] - reserve[k]) for k, n in limits.items()}
    ready, held, seen = [], [], set()
    for candidate in agenda["probes"]:
        key = discovery._plain(candidate.get("id"), "id")
        if key in seen:
            raise ValueError(f"重复补研任务 {key}")
        seen.add(key)
        cost = counts(candidate.get("cost"))
        if not any(cost.values()):
            raise ValueError("估计成本不能全部为零")
        impact = candidate.get("impact")
        if impact not in ("decision", "confidence", "context"):
            raise ValueError("补研影响应为 decision、confidence 或 context")
        stagnant = candidate.get("stagnant", 0)
        if type(stagnant) is not int or stagnant < 0:
            raise ValueError("连续无进展次数须为非负整数")
        for k in ("seek", "change_if", "stop_when"):
            discovery._plain(candidate.get(k), k)
        if stagnant >= 3:
            reason = "连续三轮无实质进展，保留缺口或更换证据路径"
        elif None in remaining.values():
            reason = "实耗未知，先核对剩余额度"
        elif any(n > remaining[k] for k, n in cost.items()):
            reason = "会占用复核和交付预留或超出预算"
        else:
            share = max(n / remaining[k] for k, n in cost.items() if n)
            ready.append((("decision", "confidence", "context").index(impact), share, key, candidate))
            continue
        held.append({"id": key, "reason": reason})
    ranked = [item[-1] for item in sorted(ready)]
    return {"remaining": remaining, "next": ranked[0] if ranked else None,
            "alternatives": [p["id"] for p in ranked[1:]], "held": held}


def sensitivity(values):
    """Conditional difference between a treated gap and plausible prior gaps, in the same unit."""
    def number(raw):
        if isinstance(raw, bool) or not isinstance(raw, (str, int)):
            raise ValueError("请使用十进制字符串或整数")
        try:
            value = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError("数值无效") from exc
        if not value.is_finite() or not -10 <= value.as_tuple().exponent <= 12 or value.copy_abs() > 10**12:
            raise ValueError("数值超出范围")
        return value
    for k in ("unit", "scope", "basis"):
        discovery._plain(values.get(k), k)
    gap = number(values["observed"]) - number(values["comparison"])
    assumptions = values["prior_gaps"]
    if not isinstance(assumptions, list) or not assumptions:
        raise ValueError("需要列出至少一种原有差距假设")
    rows = []
    for raw in assumptions:
        adjusted = gap - number(raw)
        rows.append({"assumption": str(raw), "residual": str(adjusted),
                     "direction": "正" if adjusted > 0 else "负" if adjusted < 0 else "零"})
    return {"unit": values["unit"], "scope": values["scope"], "basis": values["basis"],
            "observed_gap": str(gap), "break_even_prior_gap": str(gap), "scenarios": rows,
            "limit": "原有差距是假设。扣除后仍可能有共同趋势不成立、选择偏差或其他同期影响，不能据此归因。"}


def removal_test(brief, rows, chapters, refs, names):
    """Read-only sensitivity check, including old studies with no registered roles."""
    blocked = background_sources(names, chapters, refs)
    keys = {(ch["chapter_id"], s["source_id"]) for ch in chapters for s in ch["sources"] if id(s) in blocked}
    output = {}
    for did, problem in synthesis.resolved_analysis(brief).items():
        def review(row):
            return analysis_review.evaluate({did: problem}, {did: row}, chapters, refs,
                require_kind=brief.get("evidence_policy") == "per_claim",
                cross_source=brief.get("cross_source_review") is True)[did]
        row = rows[did]
        entry = review(row)
        kept = [obs for obs in row["observations"] if (obs["chapter"], obs["source"]) not in keys]
        removed = sorted({f["citation"] for f in entry["facts"] if (f["chapter"], f["source"]) in keys})
        result = {"removed": removed, "preferred": entry["preferred"], "status": "unchanged"}
        if removed and entry["preferred"]:
            try:
                review({k: v for k, v in row.items() if k != "matrix"} | {"observations": kept})
            except ValueError as error:
                result.update(status="recheck", reason=str(error))
        elif not entry["preferred"]:
            result["status"] = "unresolved"
        output[did] = result
    return output


def inspect(root: Path, drafts=False, background=()):
    def read(name):
        return adaptive.local(root, name).read_text(encoding="utf-8-sig")
    def optional(name):
        if adaptive.local(root, name).is_file():
            return json.loads(read(name))
    if drafts:
        files = sorted((root / "report").glob("_draft_ch*.meta.json"))
        chapters = [json.loads(read(p.relative_to(root))) for p in files]
        text = "\n\n".join(read(p.relative_to(root)) for p in sorted((root / "report").glob("_draft_ch*.md")))
        refs = None
    else:
        chapters = json.loads(read("data/chapter_meta.json"))
        text = read("report/research_report.md")
        refs = list(csv.DictReader(io.StringIO(read("data/citations.csv"))))
    if not chapters:
        raise ValueError("缺少研究记录")
    brief = optional("sources/delivery_brief.json") or {}
    plan = brief.get("p0_questions")
    if drafts and plan:
        # Don't report a dropped question for a chapter that is still being written.
        written = {ch["chapter_id"] for ch in chapters}
        plan = {k: v for k, v in plan.items() if k in written}
    report = discovery.inspect(chapters, refs, plan)
    report["bounded"] = list(report.pop("blocks"))
    grouped = {}
    for entry in opportunities(chapters):
        group = grouped.setdefault(entry["kind"], {"probe":entry["probe"], "questions":[]})
        group["questions"].append(entry["question"])
    report["opportunities"] = grouped
    report["shared_sources"] = list(repeated_evidence(chapters))
    report["visual_review"] = synthesis.suggestions(brief, chapters, text)
    if background:
        if drafts or not all(name.strip() for name in background):
            raise ValueError("移除测试需要已组装的报告和明确的机构名称")
        report["without_background"] = removal_test(
            brief, optional(analysis_review.REVIEW_PATH) or {}, chapters, refs, background)
    report["challenges"] = challenges(text, () if drafts else brief.get("challenges", []))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--drafts", action="store_true")
    parser.add_argument("--background", action="append", default=[], help="只读移除指定机构及同源材料，可重复")
    parser.add_argument("--budget", action="store_true")
    parser.add_argument("--scenarios", action="store_true")
    args = parser.parse_args()
    try:
        root = args.root.resolve()
        if args.background and (args.budget or args.scenarios):
            parser.error("--background 需单独运行")
        result = {} if args.budget or args.scenarios else inspect(root, args.drafts, args.background)
        for name, enabled, function in (("budget", args.budget, allocate), ("scenarios", args.scenarios, sensitivity)):
            if enabled:
                path = adaptive.local(root, f"sources/{name}.json")
                result[name] = function(json.loads(path.read_text(encoding="utf-8")))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, AttributeError, TypeError, KeyError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
