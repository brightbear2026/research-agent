#!/usr/bin/env python3
"""Compare two accepted reports on a common evidence set without feeding results into research."""
from __future__ import annotations

import argparse
import csv
from datetime import date
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined

if __package__:
    from . import compare_analysis as compare
    from .analysis_review import digest
    from .research_index import web_url
    from .source_identity import canonical_url_key
    from .workflow_policy import load_config
else:
    import compare_analysis as compare
    from analysis_review import digest
    from research_index import web_url
    from source_identity import canonical_url_key
    from workflow_policy import load_config

SIDES = ("left", "right")
RUBRIC = {
    "synthesis": "能否用不同章节的材料解释数据口径和适用范围",
    "alternative": "是否提出能解释同一结果的另一种原因，并说明如何排查",
    "revision": "有哪些可观察的变化会改变建议",
}
RESULTS = {"supported": "相符", "contradicted": "冲突", "unclear": "依据不足", "unchecked": "未核对"}
GRADES = {"met": "满足", "partial": "部分满足", "missing": "未体现", "pending": "待评审"}
COUNTERS = ("tokens", "tool_calls", "new_evidence")
SCOPE_FIELDS = {"population": "适用对象", "metric": "指标及分母", "period": "统计时期", "version": "适用版本"}
DATES = {"within": "截至报告日有版本日期", "later": "仅见截止日之后的版本",
         "unknown": "版本日期未确认", "unchecked": "未核对原文"}


def day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def rate(numerator, denominator):
    return {"n": numerator, "total": denominator,
            "percent": round(100 * numerator / denominator, 1) if denominator else None}


def evidence_metrics(chapters, citations, cutoff):
    """Count all points and all claims. Missing links stay in the denominator."""
    valid_urls = {canonical_url_key(web_url(c.get("url"))) for c in citations} - {""}
    points = located = claims = opposed = late = undated = 0
    end = day(cutoff)
    if not end:
        raise ValueError("截止日期无效")
    for chapter in chapters:
        sources = {s["source_id"]: s for s in chapter["sources"]}
        valid_ids = set()
        for point in chapter["data_points"]:
            points += 1
            source_ids = set(point.get("source_ids") or [])
            pinned = set()
            for loc in point.get("provenance") or []:
                sid = loc.get("source_id")
                if sid not in source_ids or sid not in sources:
                    continue
                src = sources[sid]
                url = canonical_url_key(web_url(src.get("url")))
                access = day(loc.get("access_date"))
                published = day(src.get("publish_date"))
                if (url in valid_urls and access and access <= end and
                        (not published or published <= access) and
                        str(loc.get("locator") or "").strip() and str(loc.get("excerpt") or "").strip()):
                    pinned.add(sid)
            dates = [day(sources.get(sid, {}).get("publish_date")) for sid in source_ids]
            late += int(any(d and d > end for d in dates))
            undated += int(not dates or None in dates)
            if source_ids and source_ids == pinned:
                located += 1
                valid_ids.add(point["evidence_id"])
        for claim in chapter.get("claims", []):
            claims += 1
            positive = set(claim.get("supporting_evidence_ids") or [])
            negative = set(claim.get("opposing_evidence_ids") or [])
            opposed += int(bool((negative - positive) & valid_ids))
    return {"traceable": rate(located, points), "counter": rate(opposed, claims),
            "future": late, "unknown_date": undated}


def efficiency(usage, budget):
    """Only complete, host-reported counters qualify. A missing cell is not a zero."""
    if budget is not None and (not isinstance(budget, dict) or
                               any(type(budget.get(k)) is not int or budget[k] <= 0
                                   for k in ("tokens", "tool_calls"))):
        raise ValueError("benchmark_budget 需要正整数 tokens 和 tool_calls")
    result = {"budget": budget, "totals": None, "per_10k": None, "within_budget": None}
    if not usage:
        return result
    phases = load_config()["phases"]
    if not isinstance(usage, dict) or set(usage) != set(phases):
        return result
    total = dict.fromkeys(COUNTERS, 0)
    for phase in phases:
        group = usage[phase]
        if not isinstance(group, dict) or set(group) != {"initial", "followup"}:
            return result
        for counters in group.values():
            if not isinstance(counters, dict):
                return result
            for key in COUNTERS:
                value = counters.get(key)
                if type(value) is not int or value < 0:
                    return result
                total[key] += value
    result["totals"] = total
    if total["tokens"]:
        result["per_10k"] = round(10000 * total["new_evidence"] / total["tokens"], 2)
    if budget:
        result["within_budget"] = all(total[k] <= budget[k] for k in ("tokens", "tool_calls"))
    return result


def prepare(left: Path, right: Path, decision: str):
    if left.resolve() == right.resolve():
        raise ValueError("对照稿必须位于两个不同的目录")
    corpus, _, _ = compare._snapshot(left)
    if not str(corpus.get("topic") or "").strip():
        raise ValueError("缺少研究题目")
    sides = {}
    scopes = {}
    for name, root in zip(SIDES, (left, right)):
        arm = compare._arm(root, corpus, decision)
        brief = compare._read(root, "sources/delivery_brief.json")
        if "benchmark_scope" in brief:
            scope = brief["benchmark_scope"]
            if (not isinstance(scope, dict) or set(scope) != set(SCOPE_FIELDS)
                    or not all(filled(v) for v in scope.values())):
                raise ValueError("benchmark_scope 需要完整的适用对象、指标及分母、统计时期和适用版本")
            scopes[name] = {k: v.strip() for k, v in scope.items()}
        chapters = compare._read(root, "data/chapter_meta.json")
        with (root / "data/citations.csv").open(encoding="utf-8-sig", newline="") as handle:
            refs = list(csv.DictReader(handle))
        sides[name] = {
            "report": arm["file_digest"], "analysis": arm["review"],
            "structure": evidence_metrics(chapters, refs, corpus["cutoff"]),
            "efficiency": efficiency(arm["usage"], brief.get("benchmark_budget")),
            "usage_digest": digest({"usage": arm["usage"]}),
        }
    compare.same_rule(sides["left"]["analysis"], sides["right"]["analysis"])
    for field in ("question", "hypotheses", "focus"):
        if sides["left"]["analysis"].get(field) != sides["right"]["analysis"].get(field):
            raise ValueError("问题或竞争性解释已变化。请另立评测任务，不能按同题计算增量。")
    # A different set of subquestions changes what the reviewer is being asked to judge.
    questions = [[(q["id"], q["question"]) for q in side["analysis"].get("checks", [])]
                 for side in sides.values()]
    if questions[0] != questions[1]:
        raise ValueError("两稿的子问题不同，请另立评测基线")
    if scopes.get("left") != scopes.get("right"):
        raise ValueError("两稿研究口径不同或仅一稿登记口径，请另立评测基线")
    costs = [s["efficiency"] for s in sides.values()]
    return {
        "version": "3.1", "decision": decision, "topic": corpus["topic"], "cutoff": corpus["cutoff"],
        "corpus": digest(corpus), "sides": sides,
        # Preserve the bound review forms of reports from before scope registration.
        **({"scope": scopes["left"]} if scopes else {}),
        "budget_comparable": bool(costs[0]["budget"] == costs[1]["budget"] and
                                  all(c["within_budget"] and c["per_10k"] is not None for c in costs)),
    }


def fact_id(fact):
    return digest({k: fact[k] for k in ("chapter", "evidence", "source", "finding")})


def review_form(data):
    return {
        "benchmark": digest(data), "reviewer": "",
        "sides": {key: {
            "facts": {fact_id(f): {"finding": f["finding"], "basis": "none", "result": "unchecked",
                                   "checked_on": "", "version_on": "", "verified_url": "", "reason": ""}
                      for f in side["analysis"]["facts"]},
            "rubric": {k: {"grade": "pending", "excerpt": "", "reason": ""} for k in RUBRIC},
        } for key, side in data["sides"].items()},
    }


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def edition_key(url):
    """Allow locale variants of the cited document without changing resource identifiers."""
    parsed = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "hl"]
    return canonical_url_key(parsed._replace(query=urlencode(query)).geturl())


def source_version(fact, item, cutoff):
    if item["basis"] != "original":
        if item.get("version_on") or item.get("verified_url"):
            raise ValueError("只有原文核验可以登记来源版本")
        return "unchecked", ""
    checked = day(item.get("checked_on"))
    cited = web_url(fact["url"])
    url = web_url(item.get("verified_url") or cited)
    if not checked or not cited or not url or edition_key(url) != edition_key(cited):
        raise ValueError("请登记原文核验日期并使用同一文献的网址")
    value = item.get("version_on", "")
    if value == "":
        return "unknown", url
    published = day(value)
    if not published or published > checked:
        raise ValueError("来源版本日期必须有效且不能晚于核验日")
    return ("within" if published <= day(cutoff) else "later"), url


def assess(data, review=None):
    """A factual accuracy estimate requires an explicit review against the original source."""
    form = review_form(data)
    if review is not None:
        if (not isinstance(review, dict) or review.get("benchmark") != form["benchmark"]
                or not filled(review.get("reviewer")) or set(review.get("sides", {})) != set(SIDES)):
            raise ValueError("评审身份缺失或评审表与当前稿件、题目、语料或用量不匹配")
        form = review
    evaluated = {}
    for name, side in data["sides"].items():
        analysis = side["analysis"]
        notes = form["sides"][name]
        facts = analysis["facts"]
        if (set(notes["facts"]) != {fact_id(f) for f in facts} or set(notes["rubric"]) != set(RUBRIC)):
            raise ValueError("评审项目与实际稿件不一致")
        correct = checked = matched = archived = dated = dated_matches = 0
        rows = []
        for fact in facts:
            item = notes["facts"][fact_id(fact)]
            basis, result = item["basis"], item["result"]
            if (item["finding"] != fact["finding"] or result not in RESULTS or
                    basis not in ("none", "archive", "original") or
                    (result == "unchecked") != (basis == "none")):
                raise ValueError("事实、核对依据或判定无效")
            if basis != "none" and not filled(item.get("reason")):
                raise ValueError("须填写核对理由")
            status, verified_url = source_version(fact, item, data["cutoff"])
            if basis == "original":
                resolved = result in ("supported", "contradicted")
                checked += int(resolved)
                correct += int(result == "supported")
                dated += int(status == "within" and resolved)
                dated_matches += int(status == "within" and result == "supported")
            elif basis == "archive":
                archived += 1
                matched += int(result == "supported")
            rows.append({"id": fact["evidence"], "chapter": fact["chapter"], "source": fact["source"],
                         "url": web_url(fact["url"]), "locator": fact["locator"], "excerpt": fact["excerpt"],
                         "finding": fact["finding"], "basis": basis, "result": result,
                         "version_on": item.get("version_on", ""), "date_status": status,
                         "verified_url": verified_url,
                         "checked_on": item.get("checked_on", ""), "reason": item.get("reason", "")})
        passages = [analysis.get(k, "") for k in ("comparison", "judgment", "gap", "action", "change_if")]
        for rub in notes["rubric"].values():
            grade = rub["grade"]
            if grade not in GRADES or (grade != "pending" and not filled(rub.get("reason"))):
                raise ValueError("判断力评审需要有效等级和理由")
            if grade in ("met", "partial") and (not filled(rub.get("excerpt")) or
                                                not any(rub["excerpt"] in p for p in passages)):
                raise ValueError("评审摘录必须能逐字定位到当前稿件")
        evaluated[name] = {
            "accuracy": rate(correct, checked), "audit_coverage": rate(checked, len(facts)),
            "dated_coverage": rate(dated, len(facts)), "dated_agreement": rate(dated_matches, dated),
            "archive_support": rate(matched, archived), "facts": rows, "rubric": notes["rubric"],
        }
    unique = {(canonical_url_key(f["url"]), " ".join(f["finding"].split()))
              for side in evaluated.values() for f in side["facts"]}
    return {**data, "reviewer": form["reviewer"], "evaluation": evaluated, "distinct_observations": len(unique)}


def html(data):
    env = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"),
                      autoescape=True, undefined=StrictUndefined)
    return env.get_template("research-benchmark.html.j2").render(
        **data, rubric=RUBRIC, grades=GRADES, results=RESULTS, dates=DATES, scope_fields=SCOPE_FIELDS)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--left", type=Path, required=True)
    ap.add_argument("--right", type=Path, required=True)
    ap.add_argument("--decision", required=True)
    ap.add_argument("--review", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="新建或空的评测目录")
    args = ap.parse_args()
    try:
        out = args.out.resolve()
        if (any(out.is_relative_to(p.resolve()) for p in (args.left, args.right))
                or (out.exists() and any(out.iterdir()))):
            raise ValueError("请给出独立的空目录，保留原报告及既有评审")
        data = prepare(args.left, args.right, args.decision)
        review = json.loads(args.review.read_text(encoding="utf-8")) if args.review else None
        report = assess(data, review)
        files = {"research-benchmark.html": html(report),
                 "research-benchmark.json": json.dumps(report, ensure_ascii=False, indent=2)}
        if not args.review:
            files["benchmark-review-template.json"] = json.dumps(review_form(data), ensure_ascii=False, indent=2)
        out.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            with (out / name).open("x", encoding="utf-8") as f:
                f.write(content)
        print(out / "research-benchmark.html")
    except (ValueError, OSError, KeyError, TypeError, csv.Error) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
