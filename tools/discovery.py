"""Find decision gaps in one topic. Never search, write files or infer a fact from silence."""
from __future__ import annotations

import argparse
import csv
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import unicodedata

if __package__:
    from .source_identity import canonical_url_key
    from .research_quality import planned_questions
else:
    from source_identity import canonical_url_key
    from research_quality import planned_questions


ROUTES = {
    "direct": "找原始制度、项目负责人的说明或原始数据表",
    "indirect": "查实际案例、岗位分工或历史记录，核实能观察到的动作",
    "peer": "换一家业务场景可比的机构，核对适用条件和关键差异",
    "field": "查获准使用的内部记录或访谈，核对实际执行与例外",
}
GAP = re.compile(
    r"未(?:能|有)?(?:查到|见|披露|公开|找到|查明|查证|确认|得到证实)|不(?:予)?公开|"
    r"没有(?:任何)?(?:一?家)?(?:公开|披露|找到|查到)|尚不(?:清楚|明确)|"
    r"(?:无法|不能|难以)(?:据此)?(?:判断|确定|确认|验证|查明|区分)|"
    r"\b(?:not (?:publicly )?(?:disclosed|available|reported)|could not (?:find|verify|confirm)|unknown)\b", re.I)
EMPTY = {"", "-", "待补充", "待填", "待核", "待定", "无", "暂无", "未知", "未披露", "不详", "无数据",
         "进一步研究", "继续关注", "todo", "tbd", "n/a", "…", "..."}
LABELS = {"inference": "研究推断", "benchmark": "其他机构的做法"}
ACTIONS = {"proposal": "建议行动", "alternative": "其他选择", "verify": "如何验证", "change_if": "改判条件"}


def policy(brief, state=None):
    active = "discovery_review" in brief
    if active and (brief["discovery_review"] is not True or brief.get("semantic_review") is not True):
        raise ValueError("新课题须保留 discovery_review 和 semantic_review 为 true")
    if (state or {}).get("outline_discovery_review", active) is not active:
        raise ValueError("必答题缺口复核与大纲阶段不一致")
    return active


def _norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())


def _plain(value, key):
    if (not isinstance(value, str) or _norm(value).rstrip("。！？") in EMPTY
            or re.search(r"[\r\n|<>\[\]\x60*\\]", value)):
        raise ValueError(f"{key} 需要具体的单行纯文本")
    return value.strip()


def _routes(chapter, qid):
    queries = {name: set() for name in ROUTES}
    for row in chapter.get("search_log", []):
        if row.get("question_id") != qid or "route" not in row:
            continue
        route = row["route"]
        if not isinstance(route, str) or route not in ROUTES:
            raise ValueError("search_log.route 应为 direct、indirect、peer 或 field")
        query = row.get("query")
        if not isinstance(query, str) or _norm(query) in EMPTY:
            raise ValueError("请补充实际使用的查询")
        if row.get("outcome") not in ("new_evidence", "no_new_evidence", "blocked") or not row.get("reason"):
            raise ValueError("补查记录要保留实际结果和原因")
        queries[route].add(_norm(query))
    return {k: v for k, v in queries.items() if v}


def _capacity(model):
    if not isinstance(model, dict) or set(model) != {"target", "per_person", "available", "unit"}:
        raise ValueError("capacity 需要 target、per_person、available 和 unit")
    target, rate, staff = (model[k] for k in ("target", "per_person", "available"))
    if any(type(v) is not int for v in (target, rate, staff)) or target < 1 or rate < 1 or staff < 0:
        raise ValueError("目标和每人上限须为正整数，可投入人数须为非负整数")
    unit = _plain(model["unit"], "unit")
    needed = (target + rate - 1) // rate
    gap = max(needed - staff, 0)
    result = f"还差 {gap} 人" if gap else "按此假设人数足够"
    return (f"假设每人最多负责 {rate} {unit}，覆盖 {target} {unit}至少需要 {needed} 人。"
            f"若可投入 {staff} 人，最多能覆盖 {staff * rate} {unit}，{result}。"), gap


def _pin(row, chapter, question, citations):
    if not isinstance(row, dict) or set(row) != {"text", "evidence_id", "source_id"}:
        raise ValueError("推断和对标分别填写 text、evidence_id 和 source_id")
    eid, sid = row["evidence_id"], row["source_id"]
    points = [p for p in chapter["data_points"] if p["evidence_id"] == eid]
    sources = [s for s in chapter["sources"] if s["source_id"] == sid]
    if (eid not in question["evidence_ids"] or len(points) != 1 or len(sources) != 1
            or sid not in points[0]["source_ids"] or not any(
                loc["source_id"] == sid and all(str(loc.get(k) or "").strip()
                                                for k in ("excerpt", "locator", "access_date"))
                for loc in points[0].get("provenance", []))):
        raise ValueError("推断或对标须关联本题证据和该来源的原文位置、摘录与访问日期")
    url = canonical_url_key(sources[0]["url"])
    if not url:
        raise ValueError("请提供来源链接")
    if citations is None:  # Draft scan, before citation numbers have been assigned.
        return ""
    ids = [r["id"] for r in citations if canonical_url_key(r["url"]) == url]
    if len(ids) != 1 or not re.fullmatch(r"[1-9]\d*", str(ids[0])):
        raise ValueError("推断或对标须在本课题草稿中引用唯一对应的来源")
    return f"[{ids[0]}]"


def _response(chapter, q, routes, citations):
    plan = q.get("decision_response")
    if not isinstance(plan, dict):
        raise ValueError("缺少 decision_response，请给出现在能做的事、备选办法、验证方法与改判条件")
    if set(plan) - (set(ACTIONS) | set(LABELS) | {"capacity", "access_limit"}):
        raise ValueError("decision_response 包含未识别字段")
    # A lack of access is legitimate. Never require an invented search or an unsupported analogy.
    if "access_limit" in plan:
        _plain(plan["access_limit"], "access_limit")
    elif len(routes) < 2 or len(set().union(*routes.values())) < 2:
        raise ValueError("换一种资料补查并按 route 记录不同查询，确实受限请填写 access_limit")
    fields = {k: _plain(q.get(k), k) for k in ("gap_reason", "decision_impact")}
    answers = {k: _plain(plan.get(k), k) for k in ACTIONS}
    texts = [*fields.values(), *answers.values()]
    if q.get("answer"):
        texts.append(q["answer"])
    if "access_limit" in plan:
        texts.append(plan["access_limit"])
    lines = ["**决策问题** " + _plain(q["question"], "question"),
             "**证据缺口** " + fields["gap_reason"], "**对决定的影响** " + fields["decision_impact"]]
    for field, label in LABELS.items():
        if field in plan:
            ref = _pin(plan[field], chapter, q, citations)
            text = _plain(plan[field]["text"], field)
            texts.append(text)
            lines.append(f"**{label}** {text}{ref}")
    if len({_norm(t).rstrip("。！？.!?") for t in texts}) != len(texts):
        raise ValueError("缺口、证据、行动和验证条件必须分别说明，不能复制同一句话")
    shortage = 0
    if "capacity" in plan:
        sentence, shortage = _capacity(plan["capacity"])
        lines.append("**人数测算** " + sentence)
    lines.extend(f"**{label}** {answers[k]}" for k, label in ACTIONS.items())
    return "\n\n".join(lines), shortage


def _anomalies(chapters):
    """Flag only differing point values with all five metadata fields explicitly aligned."""
    groups = {}
    for chapter in chapters:
        for point in chapter.get("data_points", []):
            scope = tuple(point.get(k) for k in ("definition", "population_or_scope", "stat_time", "region", "unit"))
            if not all(isinstance(s, str) and _norm(s) not in EMPTY for s in scope):
                continue
            try:
                value = Decimal(str(point.get("value")))
            except InvalidOperation:
                continue
            if value.is_finite():
                group = groups.setdefault(tuple(s.strip() for s in scope), {})
                group[chapter["chapter_id"] + "/" + point["evidence_id"]] = value
    for scope, values in groups.items():
        if len(set(values.values())) > 1:
            yield {"kind": "different_values", "evidence": list(values), "scope": list(scope),
                   "values": [str(v) for v in values.values()],
                   "check": "登记范围相同但读数不同，核对指标定义、版本与分母，不能直接平均。"}


def inspect(chapters, citations=None, plan=None):
    """Return a deterministic worklist. Only unresolved P0 decisions block the new workflow."""
    result = {"signals": list(_anomalies(chapters)), "follow_up": [], "blocks": {}}
    seen = set()
    for ch in chapters:
        for q in ch.get("research_questions", []):
            if q.get("priority") != "P0":
                continue
            key = ch["chapter_id"] + "/" + q["question_id"]
            if key in seen:
                raise ValueError(f"必答题重复 {key}")
            seen.add(key)
            answer = q.get("answer") or ""
            if (re.search(r"每人|每位|人均|覆盖强度|单人|最多管|人手|人员配比|人力需求|每名", q["question"] + answer)
                    and not (isinstance(q.get("decision_response"), dict) and "capacity" in q["decision_response"])):
                result["signals"].append({"kind": "capacity_check", "question": key,
                    "check": "有人员配置问题。按同一周期核对服务对象总数、每人可承担的数量和实际可投入人数。"})
            routes = {}
            try:
                routes = _routes(ch, q["question_id"])
                if q["status"] == "answered":
                    if "decision_response" in q:
                        raise ValueError("仍含未决方案，请核实回答状态")
                    if not answer.strip():
                        raise ValueError("标为已回答但没有具体回答")
                    if GAP.search(answer):
                        disclosure = re.search(r"是否(?:已经|已|有)?(?:公开|披露)|公开了哪些|披露了哪些|"
                                               r"证据的?边界|哪些.{0,6}不可见", q["question"])
                        if not disclosure or re.search(r"谁|如何|怎样|何时|标准是什么", q["question"]):
                            raise ValueError("标为已回答，但回答仍有未确认内容。请拆分问题、补证或改为 partial / unanswered")
                    continue
                if q["status"] not in {"partial", "unanswered"}:
                    raise ValueError("请核实问题状态")
                if q["status"] == "unanswered" and answer.strip():
                    raise ValueError("未回答不能填写事实答案，请清空 answer 或改为 partial 并核实依据")
                if q["status"] == "partial" and (not answer.strip() or not q.get("evidence_ids")):
                    raise ValueError("部分回答必须列出本题已知事实和证据")
                block, shortage = _response(ch, q, routes, citations)
                result["blocks"][key] = block
                if shortage:
                    result["signals"].append({"kind": "capacity", "question": key, "shortage": shortage,
                                              "check": "按假设人数不足，核对每人投入上限、可投入人数与优先顺序。"})
            except ValueError as exc:
                missing = [v for k, v in ROUTES.items() if k not in routes]
                result["follow_up"].append({
                    "question": key, "priority": "P0", "reason": str(exc), "prompt": q["question"],
                    "search_for": q.get("gap_reason") or q["question"], "routes": missing,
                    "stop_when": "取得能直接回答问题的原文，或明确证据限制并给出可验证的两种选择。",
                })
    if plan:
        for cid, qid in sorted(planned_questions(plan)):
            key = f"{cid}/{qid}"
            if key not in seen:
                result["follow_up"].append({"question": key, "priority": "P0", "reason": "必答题被降级或遗漏",
                                            "search_for": "找回原始研究问题", "stop_when": "按大纲恢复该题并核对回答"})
    return result


def insert(text, chapter, blocks):
    for q in chapter.get("research_questions", []):
        key = chapter["chapter_id"] + "/" + q["question_id"]
        marker = f"<!-- decision:{q['question_id']} -->"
        if key in blocks:
            if text.count(marker) > 1:
                raise ValueError(f"{key} 决策说明重复")
            text = text.replace(marker, blocks[key]) if marker in text else text.rstrip() + "\n\n" + blocks[key]
    if "<!-- decision:" in text:
        raise ValueError("决策说明没有对应的必答题缺口")
    return text


def main():
    parser = argparse.ArgumentParser(description="只读扫描本课题必答题，列出需要换资料核对的问题。")
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--drafts", action="store_true", help="使用组稿前的章节记录")
    args = parser.parse_args()
    root = args.root.resolve()

    def read(path):
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise ValueError("只读取当前课题内的文件")
        return path.read_text(encoding="utf-8-sig")

    try:
        citations = None
        if args.drafts:
            chapters = [json.loads(read(p)) for p in sorted((root/"report").glob("_draft_ch*.meta.json"))]
        else:
            chapters = json.loads(read(root/"data/chapter_meta.json"))
            citations = list(csv.DictReader(read(root/"data/citations.csv").splitlines()))
        if not isinstance(chapters, list) or not chapters:
            raise ValueError("缺少章节记录")
        brief = root / "sources/delivery_brief.json"
        plan = json.loads(read(brief)).get("p0_questions") if brief.is_file() else None
        report = inspect(chapters, citations, plan)
        report["bounded"] = list(report.pop("blocks"))
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
