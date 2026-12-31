"""Compare competing explanations against traceable observations before editing.

The author supplies explanations and assessments. This module checks their
structure, source linkage and visibility. It never ranks hypotheses by votes.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from markdown_it import MarkdownIt

if __package__:
    from . import source_comparison, synthesis
    from .source_identity import background_sources, canonical_url_key, independent_source_groups
else:
    import source_comparison
    import synthesis
    from source_identity import background_sources, canonical_url_key, independent_source_groups

KINDS = {"fact": "【事实】", "reported": "【来源自述】", "inference": "【研究判断】", "hypothesis": "【待验证】"}
REVIEW_PATH = "data/analysis_review.json"
MARKER = re.compile(r"(?m)^[ \t]*<!--\s*analysis:(D[1-9]\d*)\s*-->[ \t]*$")
EFFECTS = {"+": "支持", "-": "不符", "?": "无法区分"}


def _plain(obj: dict, field: str, context: str) -> str:
    value = obj.get(field) if isinstance(obj, dict) else None
    if (not isinstance(value, str) or not value.strip()
            or re.search(r"[\r\n|<>\[\]\x60]", value) or value.strip() in {"待填", "待补充", "TODO", "…", "..."}):
        raise ValueError(f"{context}.{field} 需要单行纯文本，请勿手填引用或标记")
    return value.strip()


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


STAGES = {"trigger": "起始条件", "process": "过程", "outcome": "结果"}
METHODS = {"trace": "过程记录", "comparison": "对照观察", "sequence": "时间顺序", "statement": "来源自述"}


def validate_plan(plan: dict) -> None:
    if not isinstance(plan, dict) or not plan:
        raise ValueError("请在 analysis_plan 中登记至少一个需要比较不同解释的问题")
    for did, problem in plan.items():
        if not re.fullmatch(r"D[1-9]\d*", did):
            raise ValueError(f"无效的分析问题 ID {did}")
        _plain(problem, "question", did)
        if "intent" in problem:
            if problem["intent"] not in synthesis.INTENTS:
                raise ValueError(f"{did} 未知的研究目的 intent")
            if problem["intent"] == "evaluate":
                _plain(problem, "outcome", did)
            if problem["intent"] == "explain" and not problem.get("focus"):
                raise ValueError(f"{did} 解释机制或根因时须登记 focus 和过程证据")
            aliases = problem.get("background_organizations", [])
            if not isinstance(aliases, list) or any(not isinstance(a, str) or not a.strip() for a in aliases):
                raise ValueError(f"{did} background_organizations 须列出仅供背景参考的机构名称")
        elif "background_organizations" in problem or "outcome" in problem:
            raise ValueError(f"{did} 请先登记 intent")
        if "decision_rule" in problem:
            source_comparison.validate_rule(problem["decision_rule"], did)
        if "focus" in problem and problem["focus"] not in ("mechanism", "root_cause"):
            raise ValueError(f"{did} focus 应为 mechanism 或 root_cause")
        if "subquestions" in problem:
            parts = problem["subquestions"]
            if not isinstance(parts, dict) or len(parts) < 2:
                raise ValueError(f"{did} 需拆成至少两个可分别验证的子问题")
            seen = {_norm(problem["question"]).rstrip("。！？.!?")}
            for key in parts:
                if not re.fullmatch(r"Q[1-9]\d*", key):
                    raise ValueError(f"{did} 无效的子问题 ID {key}")
                name = _norm(_plain(parts, key, did)).rstrip("。！？.!?")
                if not name or name in seen:
                    raise ValueError(f"{did}/{key} 子问题重复或为空")
                seen.add(name)
        options = problem.get("hypotheses")
        if not isinstance(options, dict) or len(options) < 2:
            raise ValueError(f"{did} 需要至少两种竞争性解释")
        distinct = {"claim": set(), "prediction": set()}
        for hid, hypothesis in options.items():
            if not re.fullmatch(r"H[1-9]\d*", hid):
                raise ValueError(f"{did} 无效的假设 ID {hid}")
            for field, seen in distinct.items():
                value = _norm(_plain(hypothesis, field, f"{did}/{hid}")).rstrip("。！？.!?")
                if not value or value in seen:
                    raise ValueError(f"{did}/{hid} 的 {field} 与其他假设重复或为空")
                seen.add(value)


def _unique(items: list, key: str, target: str, context: str) -> dict:
    if not isinstance(items, list):
        raise ValueError(f"{context} 的 {key} 所在集合必须为数组")
    matches = [row for row in items if isinstance(row, dict) and row.get(key) == target]
    if len(matches) != 1:
        raise ValueError(f"{context} 需要唯一的 {key}={target}")
    return matches[0]


def _resolve(row: dict, context: str, chapters: list, refs: dict) -> tuple[dict, dict]:
    cid, eid, sid = (_plain(row, field, context) for field in ("chapter", "evidence", "source"))
    chapter = _unique(chapters, "chapter_id", cid, context)
    point = _unique(chapter.get("data_points") or [], "evidence_id", eid, context)
    source = _unique(chapter.get("sources") or [], "source_id", sid, context)
    if not isinstance(point.get("source_ids"), list) or sid not in point["source_ids"]:
        raise ValueError(f"{context} {cid}/{eid} 没有关联 {sid}")
    provenance = point.get("provenance")
    locations = [p for p in (provenance if isinstance(provenance, list) else []) if isinstance(p, dict)
                 and p.get("source_id") == sid and str(p.get("locator") or "").strip()
                 and str(p.get("excerpt") or "").strip()]
    if not locations:
        raise ValueError(f"{context} {cid}/{eid}/{sid} 缺少该来源的原文位置或摘录")
    url = str(source.get("url") or "")
    matches = refs.get(canonical_url_key(url), [])
    if not url.startswith(("http://", "https://")) or len(matches) != 1:
        raise ValueError(f"{context} {cid}/{sid} 无法定位唯一的章节引用")
    citation, citation_tier = matches[0]
    return {
        "chapter": cid, "evidence": eid, "source": sid,
        "finding": _plain(row, "finding", context), "effects": row.get("effects"),
        "citation": citation, "url": url, "locator": locations[0]["locator"],
        "excerpt": locations[0]["excerpt"], "citation_tier": citation_tier,
        "tier": source.get("tier"), "limitations": point.get("limitations", []),
    }, source


def _checks(did: str, problem: dict, row: dict, facts: list, multiple: bool) -> list:
    """Bind each proposed explanation and its rival to located observations."""
    questions = problem["subquestions"]
    checks = row.get("checks")
    if not isinstance(checks, dict) or set(checks) != set(questions):
        raise ValueError(f"{did} 逐项核验必须覆盖大纲中的全部子问题")
    used, results = set(), []
    for qid, question in questions.items():
        context = f"{did}/{qid}"
        check = checks[qid]
        fields = {k: _plain(check, k, context) for k in ("mechanism", "alternative", "test")}
        if len({_norm(v).rstrip("。！？.!?") for v in fields.values()}) != 3:
            raise ValueError(f"{context} 可能机制、替代解释与验证方法不得重复")
        linked = [fact for fact in facts if qid in fact["addresses"] and _observed(fact)]
        if not linked:
            if row["preferred"] is not None:
                raise ValueError(f"{context} 缺少观察，整体判断须保留未决")
            fields["gap"] = _plain(check, "gap", context)
        used.update(f["chapter"] for f in linked)
        results.append({"id": qid, "question": question, **fields})
    if multiple and facts and len(used) < 2 and not row.get("scope_limit"):
        raise ValueError(f"{did} 只有一章的观察，须注明 scope_limit 并保留未决")
    return results


def _explanation(did: str, problem: dict, row: dict, facts: list[dict]) -> dict:
    """A chronology or a vendor statement alone cannot establish what happened in between."""
    mode = problem.get("focus")
    if not mode:
        if "verification" in row or any("stage" in f or "method" in f for f in row["observations"]):
            raise ValueError(f"{did} 请先在大纲中明确分析机制或根因")
        return {}
    verification = _plain(row, "verification", did)
    other_fields = ("judgment", "action", "comparison", "change_if")
    if row["preferred"] is None:
        other_fields += ("gap",)
    if _norm(verification) in {_norm(row[k]) for k in other_fields}:
        raise ValueError(f"{did} 验证方法须写出具体要核对的记录或对照条件")
    preferred = row["preferred"]
    remaining = set(problem["hypotheses"]) - {preferred}
    recorded = set()
    for obs, fact in zip(row["observations"], facts, strict=True):
        stage, method = _plain(obs, "stage", did), _plain(obs, "method", did)
        if stage not in STAGES or method not in METHODS:
            raise ValueError(f"{did} 请核实观察所属环节和取证方式")
        fact.update(stage=stage, method=method)
        if not _observed(fact):
            continue
        if fact.get("kind") == "reported" and method != "statement":
            raise ValueError(f"{did} 来源自述须使用 statement")
        if fact.get("kind") == "fact" and method == "statement":
            raise ValueError(f"{did} 单方自述不能标记为事实")
        recorded.add(stage)
        if (preferred and stage == "process" and method in ("trace", "comparison")
                and fact["tier"] in ("A", "B") and fact["citation_tier"] in ("A", "B")
                and fact["effects"][preferred] == "+"):
            remaining.difference_update(k for k, v in fact["effects"].items() if v == "-")
    if preferred and (set(STAGES) != recorded or remaining):
        raise ValueError(f"{did} 须有起始条件、过程和结果，并用可区分解释的 A/B 级过程记录或对照观察支持判断。证据不足时保留未决")
    if not preferred and re.search(
        r"(?:^|[。！？，；：])(?:已(?:经)?(?:证实|确认|查明))?(?:其|主要|该事件的)?"
        r"(?:根因|根本原因|唯一原因)(?:是|为|在于)(?!否)", _norm(row["judgment"])
    ):
        raise ValueError(f"{did} 证据未决，不可断言已查明根因")
    return {"focus": mode, "verification": verification}


def _observed(fact):
    return (not fact.get("contextual") and fact.get("kind") not in ("inference", "hypothesis")
            and fact.get("role", "direct") in ("direct", "comparison"))


ROLES = {"direct": "", "comparison": "对照观察", "background": "背景材料",
         "proxy": "间接指标", "analogy": "类比材料"}


def _finding(fact):
    label = ROLES.get(fact.get("role"), "")
    return (f"【{label}】" if label else "") + KINDS.get(fact.get("kind"), "") + fact["finding"]


def _scope(problem, obs, fact, context, blocked):
    if "intent" not in problem:
        if "role" in obs:
            raise ValueError(f"{context} 请先登记 intent")
        return
    role = _plain(obs, "role", context)
    if role not in ROLES:
        raise ValueError(f"{context} 未知的证据用途 role")
    fact["role"] = role
    if blocked and role != "background":
        raise ValueError(f"{context} 该机构及同源材料只能作背景，请使用 background")
    decisive = set(fact["effects"].values()) != {"?"}
    if not _observed(fact):
        if decisive or "measure" in obs:
            raise ValueError(f"{context} 背景、间接指标、类比与推测不能参与裁决，effects 请填 ?")
        return
    if role == "comparison":
        contrast = _plain(obs, "contrast", context)
        if len(_norm(contrast)) < 4 or _norm(contrast) not in _norm(fact["excerpt"]):
            raise ValueError(f"{context} contrast 须摘自同一来源的对照原文")
        fact["contrast"] = contrast
    if problem["intent"] == "evaluate" and (decisive or "measure" in obs):
        if (role != "comparison" or fact.get("kind") != "fact"
                or _norm(problem["outcome"]) not in _norm(fact["finding"])):
            raise ValueError(f"{context} 效果判断须有登记结果的实际对照，单方自述或做法描述不足")


def _eligible(problem, fact):
    if not _observed(fact):
        return False
    return problem.get("intent") != "evaluate" or (
        fact["role"] == "comparison" and fact.get("kind") == "fact"
        and _norm(problem["outcome"]) in _norm(fact["finding"]))


def evaluate(plan: dict, results: dict, chapters: list, citations: list, *, require_kind=False, cross_source=False) -> dict:
    """Validate an author's comparison. Only a located source can distinguish hypotheses."""
    validate_plan(plan)
    if not isinstance(results, dict) or set(results) != set(plan):
        raise ValueError("分析记录的问题 ID 必须与 analysis_plan 一一对应")
    refs = {}
    for r in citations:
        url = canonical_url_key(str(r.get("url") or ""))
        if url and re.fullmatch(r"[1-9]\d*", str(r.get("id"))):
            refs.setdefault(url, []).append((int(r["id"]), r.get("tier")))
    entries = {}
    for did, problem in plan.items():
        options = problem["hypotheses"]
        blocked = background_sources(problem.get("background_organizations", []), chapters, citations)
        row = results[did]
        fields = {k: _plain(row, k, did) for k in ("comparison", "judgment", "action", "change_if")}
        if len({_norm(v) for v in fields.values()}) != len(fields):
            raise ValueError(f"{did} 口径、判断、行动和改判条件不得互相复制")
        if "intent" in problem:
            boundary = _plain(row, "boundary", did)
            if _norm(boundary) in {_norm(v) for v in fields.values()}:
                raise ValueError(f"{did} 请单独说明判断不能覆盖的范围")
            fields.update(intent=problem["intent"], boundary=boundary)
        preferred = row.get("preferred")
        if "preferred" not in row or (preferred is not None and
                                      (not isinstance(preferred, str) or preferred not in options)):
            raise ValueError(f"{did} preferred 应为已登记的假设 ID，证据不足填 null")
        if preferred is None:
            fields["gap"] = _plain(row, "gap", did)
        observations = row.get("observations")
        if not isinstance(observations, list):
            raise ValueError(f"{did} observations 应为数组")
        parts = problem.get("subquestions")
        if not parts and "checks" in row:
            raise ValueError(f"{did} 须先在大纲中登记子问题")
        sources, facts, distinguishing = [], [], []
        review_sources = []
        compare = cross_source or "decision_rule" in problem
        if not compare and ("counterevidence" in row or any(isinstance(o, dict) and ("measure" in o or "context_only" in o) for o in observations)):
            raise ValueError(f"{did} 请在大纲阶段登记跨来源复核或决策门槛")
        seen = set()
        unresolved = set(options) - {preferred}
        for i, obs in enumerate(observations):
            context = f"{did}/observations[{i}]"
            fact, source = _resolve(obs, context, chapters, refs)
            if compare:
                review_sources.append(source)
                if "measure" in obs:
                    label = source.get("organization") or source.get("title") or f"来源 {fact['citation']}"
                    fact["source_label"] = _plain({"name": label}, "name", context)
            if parts:
                addresses = obs.get("addresses")
                if (not isinstance(addresses, list) or not addresses
                        or any(not isinstance(q, str) or q not in parts for q in addresses)
                        or len(set(addresses)) != len(addresses)):
                    raise ValueError(f"{context} addresses 须列出此观察涉及的已登记子问题，不得重复")
                fact["addresses"] = addresses
                if "metric" in obs:
                    metric = _plain(obs, "metric", context)
                    occurrence = r"(?<![\d.,])" + re.escape(metric) + r"(?![\d%％]|[.,]\d)"
                    if not re.search(occurrence, fact["finding"]) or not re.search(r"\d", metric):
                        raise ValueError(f"{context} 重点数字须原样取自观察原句")
                    fact.update(metric=metric, basis=_plain(obs, "basis", context))
                elif "basis" in obs:
                    raise ValueError(f"{context} basis 需要对应的 metric")
            elif "addresses" in obs or "metric" in obs or "basis" in obs:
                raise ValueError(f"{context} 须先在大纲中登记子问题")
            identity = (fact["chapter"], fact["evidence"], fact["source"])
            if identity in seen:
                raise ValueError(f"{context} 重复使用同一证据与来源")
            seen.add(identity)
            effects = fact["effects"]
            if (not isinstance(effects, dict) or set(effects) != set(options)
                    or any(v not in ("+", "-", "?") for v in effects.values())):
                raise ValueError(f"{context} 须对每个假设分别标注 +、- 或 ?")
            if require_kind or compare or "kind" in obs:
                kind = _plain(obs, "kind", context)
                if kind not in KINDS or any(tag in fact["finding"] for tag in KINDS.values()):
                    raise ValueError(f"{context} 请用 kind 选择 fact、reported、inference、hypothesis，不要手填标签")
                fact["kind"] = kind
                if not _observed(fact) and set(effects.values()) != {"?"}:
                    raise ValueError(f"{context} 判断或待验证假设不能充当支持或反驳的证据")
            _scope(problem, obs, fact, context, id(source) in blocked)
            if not _eligible(problem, fact) and "intent" in problem:
                fact["contextual"] = True
            if "+" in effects.values() and "-" in effects.values():
                distinguishing.append(fact["citation"])
                if (preferred and effects[preferred] == "+" and fact["tier"] in ("A", "B")
                        and fact["citation_tier"] in ("A", "B")):
                    unresolved.difference_update(k for k, v in effects.items() if v == "-")
            facts.append(fact)
            if _eligible(problem, fact):
                sources.append(source)
        fields.update(_explanation(did, problem, row, facts))
        groups = len(independent_source_groups(sources))
        if parts:
            fields["checks"] = _checks(did, problem, row, facts, len(chapters) > 1)
            if "scope_limit" in row:
                fields["scope_limit"] = _plain(row, "scope_limit", did)
        if compare:
            fields["cross_source"] = source_comparison.assess(did, problem, row, facts, review_sources)
        if preferred:
            eligible = [f for f in facts if _eligible(problem, f)]
            if "decision_rule" in problem:
                readings = fields["cross_source"]["decision"]["readings"]
                eligible = [facts[r["index"]] for r in readings if not r["excluded"]]
            if len(chapters) > 1 and len({f["chapter"] for f in eligible}) < 2:
                raise ValueError(f"{did} 跨章判断只使用了一章的材料")
            if groups < 2:
                raise ValueError(f"{did} 合并转载与同源材料后不足两个独立来源，请保留未决")
            if unresolved:
                raise ValueError(f"{did} 缺少能区分 {preferred} 和 {sorted(unresolved)} 的 A/B 级证据，请保留未决")
        if "matrix" in row:
            matrix = row["matrix"]
            labels = matrix.get("rows") if isinstance(matrix, dict) else None
            columns = matrix.get("columns") if isinstance(matrix, dict) else None
            if (not isinstance(labels, list) or len(labels) != len(facts)
                    or not isinstance(columns, dict) or set(columns) != set(options)):
                raise ValueError(f"{did} 证据矩阵须逐条对应观察与假设")
            title = _plain(matrix, "title", did)
            heads = [_plain(columns, key, did) for key in options]
            names = [_plain({"label": v}, "label", did) for v in labels]
            fields["matrix"] = {"title": title, "columns": heads, "rows": names}
        entries[did] = {
            "question": problem["question"], "hypotheses": options, "preferred": preferred,
            "facts": facts, "independent_groups": groups, "distinguishing": sorted(set(distinguishing)),
            **fields, "review_status": "human_review_pending",
        }
    return entries


def _render_checks(entry: dict) -> str:
    lines = [f"**决策问题** {entry['question']}", "", f"**研究判断** {entry['judgment']}", ""]
    lines.extend(source_comparison.render(entry))
    metrics = [f for f in entry["facts"] if "metric" in f]
    if metrics:
        lines.extend(["| 观察值 | 统计口径 | 证据与限制 |", "|---|---|---|"])
        for f in metrics:
            lines.append(f"| {f['metric']} | {f['basis']} | {_finding(f)}[{f['citation']}] |")
        lines.append("")
    lines.extend([f"**综合分析** {entry['comparison']}", ""])
    if entry.get("scope_limit"):
        lines.extend([f"**资料范围** {entry['scope_limit']}", ""])
    if entry["preferred"] is None:
        lines.extend([f"**尚未证实** {entry['gap']}", ""])
    lines.extend([f"**建议行动** {entry['action']}", "", f"**改判条件** {entry['change_if']}", "",
                  "| 可能的解释 | 可以观察到的结果 |", "|---|---|"])
    for option in entry["hypotheses"].values():
        lines.append(f"| {option['claim']} | {option['prediction']} |")
    return _subquestions(lines, entry)


def _subquestions(lines: list[str], entry: dict) -> str:
    for number, check in enumerate(entry.get("checks", []), 1):
        linked = [f for f in entry["facts"] if check["id"] in f["addresses"]]
        refs = "".join(f"[{n}]" for n in dict.fromkeys(f["citation"] for f in linked))
        lines.extend(["", f"**{number:02d}　{check['question']}**{refs}", ""])
        for f in linked:
            if "focus" not in entry and "metric" not in f and f["addresses"][0] == check["id"]:
                lines.extend([f"{_finding(f)}[{f['citation']}]", ""])
        if "gap" in check:
            lines.extend([f"**证据缺口** {check['gap']}", ""])
        lines.extend([f"**可能机制** {check['mechanism']}", "",
                      f"**另一种解释** {check['alternative']}", "", f"**如何验证** {check['test']}"])
    return "\n".join(lines)


def _render_explanation(entry: dict) -> str:
    kind = "根因分析" if entry["focus"] == "root_cause" else "运行机制"
    choice = entry["preferred"]
    label = "当前判断" if choice else "尚未定论"
    lines = [f"**{kind}** {entry['question']}", "", f"**{label}** {entry['judgment']}", ""]
    lines.extend(source_comparison.render(entry))
    for stage, title in STAGES.items():
        facts = [f for f in entry["facts"] if f["stage"] == stage]
        if not facts:
            lines.extend([f"缺少{title}证据。", ""])
        for f in facts:
            method = METHODS[f["method"]]
            if "basis" in f:
                method += "，" + f["basis"]
            lines.extend([f"**{title}** {_finding(f)}[{f['citation']}]（{method}）", ""])
    lines.extend([entry["comparison"], ""])
    if entry.get("scope_limit"):
        lines.extend([f"**资料范围** {entry['scope_limit']}", ""])
    if not choice:
        lines.extend([f"**证据缺口** {entry['gap']}", ""])
    for n, (hid, hypothesis) in enumerate(entry["hypotheses"].items(), 1):
        label = ("倾向的解释" if hid == choice else "其他解释") if choice else f"待检验的解释 {n}"
        lines.extend([f"**{label}** {hypothesis['claim']} {hypothesis['prediction']}", ""])
    lines.extend([f"**如何验证** {entry['verification']}", "", f"**建议行动** {entry['action']}", "",
                  f"**改判条件** {entry['change_if']}"])
    return _subquestions(lines, entry)


def render(entry: dict) -> str:
    text = _render(entry)
    if "boundary" in entry:
        before, separator, after = text.partition(" " + entry["judgment"] + "\n")
        if not separator:
            raise ValueError("未能定位判断原句")
        text = before + separator + "\n**判断边界** " + entry["boundary"] + "\n" + after
    if "matrix" in entry:
        matrix = entry["matrix"]
        refs = "".join(f"[{n}]" for n in dict.fromkeys(f["citation"] for f in entry["facts"]))
        lines = [f"**证据矩阵** {matrix['title']}{refs}", "",
                 "|观察依据|" + "|".join(matrix["columns"]) + "|",
                 "|" + "---|" * (1 + len(matrix["columns"]))]
        for label, fact in zip(matrix["rows"], entry["facts"], strict=True):
            values = [EFFECTS[fact["effects"][hid]] for hid in entry["hypotheses"]]
            lines.append("|" + "|".join([label, *values]) + "|")
        text += "\n\n" + "\n".join(lines)
    return text


def _render(entry: dict) -> str:
    """Write a compact reader-facing passage with the chapter citation numbers."""
    if "focus" in entry:
        return _render_explanation(entry)
    if "checks" in entry:
        return _render_checks(entry)
    heading = "**研究判断** " if any("kind" in f for f in entry["facts"]) else ""
    lines = [f"**{entry['question']}**", "", heading + entry["judgment"], ""]
    if "cross_source" in entry:
        lines = [f"**决策问题** {entry['question']}", "", f"**研究判断** {entry['judgment']}", ""]
        lines.extend(source_comparison.render(entry))
        lines.extend([f"**建议行动** {entry['action']}", "", f"**改判条件** {entry['change_if']}", ""])
    lines.extend(["| 可能的解释 | 可以观察到的结果 |", "|---|---|"])
    for option in entry["hypotheses"].values():
        lines.append(f"| {option['claim']} | {option['prediction']} |")
    lines.append("")
    if entry["facts"]:
        for fact in entry["facts"]:
            lines.extend([f"{_finding(fact)}[{fact['citation']}]", ""])
    lines.extend([entry["comparison"], ""])
    if entry["preferred"] is None:
        lines.extend([entry["gap"], ""])
    if "cross_source" not in entry:
        lines.extend([entry["action"], "", entry["change_if"]])
    return "\n".join(lines)


def insert(text: str, entries: dict, *, reader_first: bool = False) -> str:
    if Counter(MARKER.findall(text)) != Counter(entries.keys()):
        raise ValueError("每个登记问题须在综合摘要中独占一行放置一次 <!-- analysis:D1 -->")
    if reader_first and entries:
        # Keep all answers together. Move the complete evidence blocks as a group,
        # preserving their order, citations and exact text for verify_visible().
        first = MARKER.search(text)
        if first and re.search(r"(?m)^###[ \t]+", text[first.end():]):
            blocks = "\n\n".join(render(entries[key]) for key in MARKER.findall(text))
            answers = MARKER.sub("", text).rstrip()
            return f"{answers}\n\n## 判断依据与不同解释\n\n{blocks}"
    return MARKER.sub(lambda m: render(entries[m[1]]), text)


def _paragraphs(body: str) -> set[str]:
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(body)
    blocks = set()
    for i, token in enumerate(tokens):
        if token.type != "inline" or tokens[i - 1].type == "heading_open":
            continue
        text = "".join(c.content for c in (token.children or []) if c.type == "text")
        if text:
            blocks.add(_norm(text))
    return blocks


def verify_visible(entries: dict, body: str) -> list[str]:
    """Require visible passages, with each observation attached to its own citation."""
    if not entries:
        return []
    actual = _paragraphs(body)
    errors = []
    for did, entry in entries.items():
        passage = render(entry).strip()
        if passage not in body and entry.get("cross_source", {}).get("pivotal"):
            # Accept only the exact prior generated passage, never a changed citation.
            old = passage.replace("\n".join(source_comparison.render(entry)).rstrip(),
                                  "\n".join(source_comparison.render(entry, legacy=True)).rstrip(), 1)
            if old in body:
                passage = old
        if ("checks" in entry or "focus" in entry or "cross_source" in entry) and passage not in body:
            errors.append(f"{did} 子问题、证据与验证方法的排列或绑定已改变")
        for expected in sorted(_paragraphs(passage)):
            if expected not in actual:
                errors.append(f"{did} 综合摘要原句改变或引用错位：{expected[:95]}")
    return errors


def load(root: Path, brief: dict, chapters: list, citations: list,
         *, outline: dict | None = None) -> dict:
    path = root / REVIEW_PATH
    plan = brief.get("analysis_plan")
    cross = source_comparison.policy(brief)
    if (root / ".research-workflow.json").is_file():
        state = json.loads((root / ".research-workflow.json").read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("工作流状态须为对象")
        if state.get("outline_cross_source_review", cross) is not cross:
            raise ValueError("跨来源复核要求与大纲阶段不一致")
        if outline is None:
            outline = state.get("outline_analysis_plan")
    if outline is not None and outline != plan:
        raise ValueError("竞争性假设与大纲阶段登记不一致")
    if ("analysis_plan" not in brief or plan == {}) and not path.exists():
        return {}  # Descriptive research and v2.4 archives without an analysis plan.
    plan = synthesis.resolved_analysis(brief)
    validate_plan(plan)
    if not path.is_file():
        raise ValueError(f"缺少 {REVIEW_PATH}，请按已登记问题综合证据")
    return evaluate(plan, json.loads(path.read_text(encoding="utf-8")), chapters, citations,
                    require_kind=brief.get("evidence_policy") == "per_claim", cross_source=cross)


def digest(entries: dict) -> str:
    encoded = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()
