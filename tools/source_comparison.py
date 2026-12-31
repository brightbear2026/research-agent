"""Trace disagreements and test how much one source can change a decision.

All hypotheses, scopes and acceptance rules are author supplied. Never infer a
measurement from free prose, count votes or average disagreeing sources.
"""
from __future__ import annotations

from collections import defaultdict
import re
import unicodedata

if __package__:
    from .claim_support import quantities
    from .source_identity import independent_source_groups
else:
    from claim_support import quantities
    from source_identity import independent_source_groups


DIMENSIONS = {"indicator": "指标", "scope": "对象", "period": "时段", "basis": "统计口径"}
DIRECTIONS = {"at_least": "不低于", "at_most": "不高于"}
STATUSES = {
    "missing": "没有符合约定口径的记录，暂不能判断是否达标。",
    "split": "同口径读数分处门槛两侧，暂不能确认是否达标。",
    "single": "只有一组独立来源提供了同口径记录，不能交叉确认。",
    "reported": "部分读数来自单方自述，独立事实记录不足两组。",
    "met": "同口径记录均达到门槛。",
    "missed": "同口径记录均未达到门槛。",
}


def policy(brief):
    if "cross_source_review" not in brief:
        return False
    if brief["cross_source_review"] is not True or brief.get("semantic_review") is not True:
        raise ValueError("cross_source_review 须为 true，并保留语义复核")
    return True


def _norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _field(obj, field, context):
    text = obj.get(field) if isinstance(obj, dict) else None
    if (not isinstance(text, str) or not text.strip() or text.strip() in {"待填", "待补充", "TODO", "…", "..."}
            or re.search(r"[\r\n|<>\[\]\x60*\\]", text)):
        raise ValueError(f"{context}.{field} 需要明确的单行纯文本")
    return text.strip()


def _number(raw, context):
    matches = list(quantities(raw))
    if len(matches) != 1 or matches[0][0] != _norm(raw) or matches[0][1][1] in {"", "date", "年", "月", "日"}:
        raise ValueError(f"{context} 需要带明确单位的单个数值，例如 90% 或 15分钟")
    return matches[0][1]


def validate_rule(rule, did):
    context = f"{did}/decision_rule"
    if not isinstance(rule, dict) or set(rule) != {*DIMENSIONS, "threshold", "direction"}:
        raise ValueError(f"{context} 需要 indicator、scope、period、basis、threshold、direction")
    rule = {key: _field(rule, key, context) for key in rule}
    if rule["direction"] not in DIRECTIONS:
        raise ValueError(f"{context} direction 应为 at_least 或 at_most")
    _number(rule["threshold"], context)
    return rule


def _refs(facts, indexes):
    return "".join(f"[{c}]" for c in dict.fromkeys(facts[i]["citation"] for i in indexes))


_BOUND_PREFIX = re.compile(
    r"(?:[<>]=?|[≤≥≈~±]|至少|至多|最多|最低|最高|低于|高于|小于|大于|超过|不足|不到|"
    r"接近|将近|近|约为?|估计为?|预计为?|(?:\d|%)\s*[-–—至到]|"
    r"\b(?:at (?:least|most)|up to|over|under|above|below|nearly|roughly|around|about|"
    r"approx(?:imately|\.)?|(?:more|fewer|less|greater) than|\d+(?:\.\d+)?%?\s+to))$", re.I
)
_BOUND_SUFFIX = re.compile(
    r"(?:以上|以下|左右|上下|之间|[~–—±+-]|(?:至|到)\s*\d|(?:或更[高低多少])|"
    r"(?:(?:or (?:more|less|higher|lower)|and above)\b|to\s+\d))", re.I
)


def _point_in(text, raw, number):
    # Reject a range endpoint, estimate or bound even if its digits occur verbatim.
    raw = _norm(raw)
    text = unicodedata.normalize("NFKC", text)
    if not any(token == raw and pair == number for token, pair in quantities(text)):
        return False
    for match in re.finditer(r"(?<![\d.])" + re.escape(raw) + r"(?![\d.]\d)", text):
        before = text[:match.start()].rstrip()
        after = text[match.end():].lstrip()
        if _BOUND_PREFIX.search(before) or _BOUND_SUFFIX.match(after):
            continue
        return True
    return False


def _measurement(obs, fact, context):
    measure = obs["measure"]
    if fact.get("kind") not in ("fact", "reported"):
        raise ValueError(f"{context} 请用有原文的事实或来源自述核对门槛")
    if not isinstance(measure, dict) or set(measure) != {*DIMENSIONS, "value"}:
        raise ValueError(f"{context} measure 需要 indicator、scope、period、basis、value")
    measure = {k: _field(measure, k, context) for k in measure}
    value = measure["value"]
    number = _number(value, context)
    if "metric" in fact and (_norm(fact["metric"]) != _norm(value) or _norm(fact["basis"]) != _norm(measure["basis"])):
        raise ValueError(f"{context} 重点数字或口径与 measure 不一致")
    for text in (fact["finding"], fact["excerpt"]):
        if not _point_in(text, value, number):
            raise ValueError(f"{context} 数值须完整出现在观察和该来源摘录中，不得借用别处数字")
    return measure, number


def _threshold(rule, did, observations, facts, producers):
    threshold, unit = _number(rule["threshold"], did)
    readings, contextual = [], []
    for i, (obs, fact) in enumerate(zip(observations, facts, strict=True)):
        if "measure" not in obs:
            if i in producers:
                reason = _field(obs, "context_only", f"{did}/observations[{i}]")
                contextual.append({"index": i, "reason": reason})
            continue
        if "context_only" in obs:
            raise ValueError(f"{did} 同一条观察不能同时标注 measure 和 context_only")
        measure, (value, actual_unit) = _measurement(obs, fact, f"{did}/observations[{i}]")
        reasons = [k for k in DIMENSIONS if _norm(measure[k]) != _norm(rule[k])]
        if actual_unit != unit:
            reasons.append("unit")
        met = value >= threshold if rule["direction"] == "at_least" else value <= threshold
        readings.append({"index": i, "measure": measure, "excluded": reasons,
                         "met": None if reasons else met})
    eligible = [r for r in readings if not r["excluded"]]
    groups = {producers[r["index"]] for r in eligible}
    verified = {producers[r["index"]] for r in eligible if facts[r["index"]]["kind"] == "fact"}
    if not eligible:
        status = "missing"
    elif len({r["met"] for r in eligible}) > 1:
        status = "split"
    elif len(groups) < 2:
        status = "single"
    elif len(verified) < 2:
        status = "reported"
    else:
        status = "met" if eligible[0]["met"] else "missed"
    values = {_number(r["measure"]["value"], did)[0]: r["measure"]["value"] for r in eligible}
    distinct = len(values)
    return {"rule": rule, "readings": readings, "contextual": contextual, "status": status,
            "independent": len(groups), "values_differ": distinct > 1,
            "range": [values[min(values)], values[max(values)]] if distinct > 1 else []}


def assess(did, problem, row, facts, sources):
    """Use zero-based fact positions internally. The report shows actual source citations."""
    observed = [i for i, f in enumerate(facts) if f.get("kind") not in ("inference", "hypothesis")
                and not f.get("contextual")]
    groups = independent_source_groups([sources[i] for i in observed])
    source_ids = {id(s): g for g, group in enumerate(groups) for s in group}
    if any(id(sources[i]) not in source_ids for i in observed):
        raise ValueError(f"{did} 无法识别来源，请核对原始链接及发布机构")
    producers = {i: source_ids[id(sources[i])] for i in observed}
    members = defaultdict(list)
    for i in observed:
        members[producers[i]].append(i)
    shared = [ids for ids in members.values() if len({facts[i]["citation"] for i in ids}) > 1]
    preferred = row["preferred"]
    result = {"shared": shared}
    if "decision_rule" in problem:
        decision = _threshold(validate_rule(problem["decision_rule"], did), did, row["observations"], facts, producers)
        result["decision"] = decision
        if preferred and decision["status"] not in ("met", "missed"):
            raise ValueError(f"{did} {STATUSES[decision['status']]}请保留未决，补查同口径的独立记录")
        observed = [r["index"] for r in decision["readings"] if not r["excluded"]]
        if preferred and any(i not in observed and set(facts[i]["effects"].values()) != {"?"} for i in producers):
            raise ValueError(f"{did} 排除的读数与背景材料不能用于选定解释，请将对应 effects 标为 ?")
    elif any("measure" in obs or "context_only" in obs for obs in row["observations"]):
        raise ValueError(f"{did} 填写 measure 前请在大纲登记 decision_rule")
    tensions, pivotal = [], []
    for hid in problem["hypotheses"]:
        yes = [i for i in observed if facts[i]["effects"][hid] == "+"]
        no = [i for i in observed if facts[i]["effects"][hid] == "-"]
        if yes and no:
            tensions.append({"hypothesis": hid, "support": yes, "against": no})
        if not preferred or hid == preferred:
            continue
        distinct = [i for i in no if facts[i]["effects"][preferred] == "+"
                    and facts[i]["tier"] in ("A", "B") and facts[i]["citation_tier"] in ("A", "B")
                    and (not problem.get("focus") or
                         (facts[i]["stage"] == "process" and facts[i]["method"] in ("trace", "comparison")))]
        # Leave one producer (including its mirrors) out, not just one publication.
        if len({producers[i] for i in distinct}) == 1:
            pivotal.append({"alternative": hid, "indexes": distinct})
    result.update(tensions=tensions, pivotal=pivotal)
    if tensions and preferred and any(t["hypothesis"] == preferred for t in tensions):
        if "counterevidence" not in row:
            raise ValueError(f"{did} 有观察反对所选解释，请用 counterevidence 说明反证与判断边界，或保留未决")
        result["counterevidence"] = _field(row, "counterevidence", did)
        if result["counterevidence"] in {row[k] for k in ("comparison", "judgment", "action", "change_if")}:
            raise ValueError(f"{did} 反证处理须单独说明，不可复制已有判断")
    elif "counterevidence" in row:
        result["counterevidence"] = _field(row, "counterevidence", did)
    return result


def _decision_lines(decision, facts, shared):
    rule = decision["rule"]
    lines = [f"**决策门槛** {rule['indicator']}{DIRECTIONS[rule['direction']]} {rule['threshold']}。"
             f"{rule['period']}，{rule['scope']}。{rule['basis'].rstrip('。')}。", ""]
    if decision["readings"]:
        lines.extend(["| 数据记录 | 读数 | 与门槛对照 |", "|---|---|---|"])
    groups = {i: group[0] for group in shared for i in group}
    first_seen = {}
    for r in decision["readings"]:
        f = facts[r["index"]]
        measure = r["measure"]
        name = f["source_label"]
        if f.get("kind") == "reported":
            name += "（自述）"
        if r["excluded"]:
            reasons = ["单位不同" if k == "unit" else f"{DIMENSIONS[k]}不同（{measure[k]}）"
                       for k in r["excluded"]]
            status = "不纳入，" + "，".join(reasons)
        else:
            status = "达到" if r["met"] else "未达到"
            if r["index"] in groups:
                first = first_seen.setdefault(groups[r["index"]], f["citation"])
                if first != f["citation"]:
                    status += f"（与资料[{first}]同源）"
        lines.append(f"| {name}[{f['citation']}] | {measure['value']} | {status} |")
    if decision["readings"]:
        lines.append("")
    for item in decision["contextual"]:
        citation = facts[item["index"]]["citation"]
        lines.extend([f"**仅供背景** {item['reason']}[{citation}]", ""])
    summary = STATUSES[decision["status"]]
    if decision["status"] in ("met", "missed") and decision["values_differ"]:
        summary += "具体读数有分歧，但不改变本次门槛判断。"
    lines.extend(["**核对结果** " + summary, ""])
    if decision["range"] and decision["independent"] > 1:
        low, high = decision["range"]
        if rule["direction"] == "at_least":
            interval = f"高于 {low} 且不超过 {high}"
        else:
            interval = f"不低于 {low} 且低于 {high}"
        lines.extend([f"**敏感区间** 当门槛{interval} 时，采用哪份同口径记录会改变达标判断。", ""])
    return lines


def render(entry, *, legacy=False):
    review = entry.get("cross_source")
    if not review:
        return []
    facts, hypotheses = entry["facts"], entry["hypotheses"]
    lines = _decision_lines(review["decision"], facts, review["shared"]) if "decision" in review else []
    for ids in review["shared"]:
        lines.extend([f"**同源材料** {_refs(facts, ids)} 来自同一来源组，核对独立性时只计一次。", ""])
    pairs = set()
    for t in review["tensions"]:
        # Mirror-image alternatives often cite exactly the same evidence in reverse.
        pair = (tuple(t["support"]), tuple(t["against"]))
        if pair[::-1] in pairs:
            continue
        pairs.add(pair)
        claim = hypotheses[t["hypothesis"]]["claim"].rstrip("。")
        lines.extend([f"**证据分歧** 对于“{claim}”，支持的记录见{_refs(facts, t['support'])}，"
                      f"相反的记录见{_refs(facts, t['against'])}。", ""])
    if review.get("counterevidence"):
        lines.extend(["**如何看待反证** " + review["counterevidence"], ""])
    for p in review["pivotal"]:
        claim = hypotheses[p["alternative"]]["claim"].rstrip("。")
        refs = _refs(facts, p["indexes"])
        if legacy:  # Exact wording in previously frozen reports, for verification only.
            lines.extend([f"**关键证据** 若去掉{refs}及其同源材料，"
                          f"现有证据就不足以排除“{claim}”。", ""])
        else:
            lines.extend([f"**单一来源限制** 若去掉{refs}及其同源材料，"
                          f"其余记录中没有符合本次筛选条件、同时支持当前判断并反对“{claim}”的证据。"
                          "需核对该来源的研究对象、指标和时段能否用于这项比较。", ""])
    return lines
