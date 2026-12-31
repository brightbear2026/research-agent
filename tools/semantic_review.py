"""Compare claims to their own cited passages. Signals are review prompts, not entailment scores."""
from __future__ import annotations

import re
import unicodedata

if __package__:
    from . import claim_support, meaning
else:
    import claim_support
    import meaning


# Only direct conflicts require replacing evidence or narrowing the statement.
CONFLICTS = {
    "aggregation": "总量与单位平均值口径不同，请分别核实两期的总量、分母及样本范围",
    "metric": "工时与人数口径不同，请核对分时负荷、排班和服务水平记录",
    "financial_metric": "收入与利润口径不同，请核对同一报表项目及成本",
    "direction": "增减方向不一致，请核对基期、比较期和增减方向",
    "polarity": "肯定和否定相反，请核对原文的条件和否定词",
}
PROMPTS = {
    "entity": "陈述与摘录的机构名称不同，请核实全称、简称及母子公司归属",
    "absence": "摘录未提及不等于原文未披露，请核对资料范围与附表",
    "exclusion": "核对试验或调查明确排除了哪些对象，以及样本选择依据",
    "method": "核对原文是否指定了数据来源及回放、验证方法",
    "population": "核对调查对象、适用范围和分母，区分样本与总体",
    "causality": "核对因果依据和对照条件，排除共同变化及其他解释",
}
HOURS = re.compile(meaning.HOURS.pattern + r"|总耗时|work(?:ing)? hours|labor hours|staff hours|person[- ]hours", re.I)
STAFF = re.compile(meaning.STAFF.pattern + r"|人手|人员数量|人员规模|员工数|人员编制|人数|减员|裁员|缩编|减人|人力配置|"
                   r"(?:人员|员工).{0,6}(?:减少|下降|精简|削减)|(?:精简|减少|削减|裁减|增派).{0,12}"
                   r"(?:人员|员工)|headcount|staffing|employees", re.I)
REVENUE = re.compile(r"营业收入|销售收入|营收|销售额|revenue", re.I)
PROFIT = re.compile(r"利润|毛利|net income|profit", re.I)
UP = re.compile("|".join(meaning.UP) + r"|增幅|上调|\b(?:rose|grew|increased?|up|growth)\b", re.I)
DOWN = re.compile("|".join(meaning.DOWN) + r"|缩短|降幅|下调|\b(?:fell|declined?|decreased?|reduced?|down)\b", re.I)
LIMIT = re.compile(r"无法(?:据此|证明|确认|推出|判断)|不(?:代表|等于|意味着|足以|建议|能|应|宜)|暂不|"
                   r"尚无证据|缺乏证据|无从判断|未必|是否|有待验证|no evidence|cannot infer", re.I)
CHANGE = re.compile(r"减员|裁员|裁减|精简|削减|缩编|减人|增派|增员|减至|降至|增至")
REQUEST = re.compile(r"^(?:请|先|建议|需要|应当|还需)*(?:核实|核查|调查|统计|试验|验证|评估|补齐|补采|补查|收集|测量|记录)")
NEGATIVE = re.compile(r"并未|并不|没有|尚未|不曾|未曾|不会|未|不")
ABSENCE = re.compile(r"(?:未|没有|无)(?:明确|提供|单独|公开)?(?:披露|给出|报告|公布|说明|提供|列出|提及|记录)")
EXCLUSION = re.compile(r"(?:未|没有|不)(?:包含|涵盖|测试|纳入|包括|涉及|覆盖|评估|考察)|排除在外")
OWN = re.compile(r"自有|自己的|自身的|本组织|内部的|本企业|本单位|本公司的|your own|in.house|proprietary", re.I)
HISTORY = re.compile(r"历史|过往|既往|historical|past records", re.I)
REPLAY = re.compile(r"回放|重放|回测|replay|backtest", re.I)
ALL = re.compile(r"所有|全部|全国|一律|普遍适用|\ball\b|\bevery\b|nationwide", re.I)
SAMPLE = re.compile(r"仅统计|只统计|已部署的?|已上线的?|限于|仅限|单一场景|试点范围|仅在|"
                    r"\bonly\b|\bdeployed\b|single scenario|pilot only", re.I)
CAUSE = re.compile(r"导致|引发|(?:根本)?原因是|是.{1,12}的原因|根因是|归因于|造成了|使得|caused by|resulted in", re.I)
CLAUSES = re.compile(r"[。！？；;，\n]|,(?!\d{3}(?:\D|$))|\.(?=\s|$)")


# Compare total vs. per-unit only within the same family of explicit measures.
def _aggregation_patterns(cn, en):
    total = re.compile(rf"(?:总|合计)(?:{cn})|(?:{cn})(?:总额|合计|总量)|\btotal (?:{en})\b", re.I)
    average = re.compile(rf"(?:平均|人均|户均|单笔|单件|每(?:位|名|个)?客户|每人|每笔|每单)(?:的)?(?:{cn})"
                         rf"|\b(?:average (?:{en})|(?:{en}) per (?:customer|user|person|order|unit))\b", re.I)
    return total, average


AGGREGATIONS = (
    _aggregation_patterns("收入|营业收入|营收|销售额", "revenue|sales|income"),
    _aggregation_patterns("费用|成本|支出", "costs?|expenses?|spending"),
    _aggregation_patterns("工时|人时|处理时间", "(?:work |staff )?hours|processing time"),
)
# Named subjects at the start of a clause only. Two different names may be aliases.
SUBJECT = re.compile(r"^(?:据|根据|由)?(?P<name>[\u4e00-\u9fffA-Za-z0-9]{1,20}?(?:公司|集团|银行)"
                     r"|[A-Za-z][A-Za-z0-9&.-]*(?: [A-Za-z][A-Za-z0-9&.-]*){0,3}? (?:Inc|Corp|Ltd|LLC)\.?)", re.I)


def _subjects(text):
    names = set()
    for part in CLAUSES.split(text):
        match = SUBJECT.match(part.strip())
        if match and not match["name"].startswith(("该", "本", "某", "这家", "一家", "上述", "其他")):
            names.add(match["name"].casefold().rstrip("."))
    return names


def _opposite(left, right, a, b):
    def side(text):
        return int(bool(a.search(text))) - int(bool(b.search(text)))
    return side(left) * side(right) == -1


def _passage(excerpt, figure):
    """Nearby context matters when a passage contains multiple measures."""
    if figure:
        value = next(claim_support.quantities(figure))[1]
        parts = [part for part in CLAUSES.split(excerpt)
                 if any(v == value for _, v in claim_support.quantities(part))]
        if parts:
            return " ".join(parts)
    return excerpt


def _predicates(text):
    # Compare negation only when the subject, predicate and object all match.
    text = re.sub(r"\s+", "", text).strip("。.")
    for pattern in (meaning.PREDICATE, meaning.DIRECTION):
        for m in pattern.finditer(text):
            key = (text[:m.start()], m[2], text[m.end():])
            yield key, m[1] not in (None, "已", "已经")


def signals(clause, excerpt, figure=None):
    """Identify a small set of observable differences. Lack of a signal proves nothing."""
    clause = unicodedata.normalize("NFKC", clause)
    if LIMIT.search(clause) or REQUEST.search(clause):
        return []
    source = _passage(excerpt, figure)
    codes = []
    if figure:
        if any(_opposite(clause, source, total, average) for total, average in AGGREGATIONS):
            codes.append("aggregation")
        claim_names, source_names = _subjects(clause), _subjects(source)
        if claim_names and source_names and claim_names.isdisjoint(source_names):
            codes.append("entity")
    asserts_change = figure or CHANGE.search(clause) or UP.search(clause) or DOWN.search(clause)
    if asserts_change and _opposite(clause, source, HOURS, STAFF):
        codes.append("metric")
    if asserts_change and _opposite(clause, source, REVENUE, PROFIT):
        codes.append("financial_metric")
    if figure and not NEGATIVE.search(clause + source) and _opposite(clause, source, UP, DOWN):
        codes.append("direction")
    original = dict(_predicates(source))
    if any(key in original and original[key] != negated for key, negated in _predicates(clause)):
        codes.append("polarity")
    if ABSENCE.search(clause) and not (ABSENCE.search(source) or re.search(
            r"(?:not|never) (?:disclosed|reported|provided|specified)", source, re.I)):
        codes.append("absence")
    if EXCLUSION.search(clause) and not (EXCLUSION.search(source) or re.search(
            r"excluded|not (?:included|tested|evaluated)|did not (?:include|test)", source, re.I)):
        codes.append("exclusion")
    if REPLAY.search(clause) and any(pattern.search(clause) and not pattern.search(source)
                                     for pattern in (OWN, HISTORY, REPLAY)):
        codes.append("method")
    if (ALL.search(clause) and not ALL.search(source)) or (SAMPLE.search(clause) and not SAMPLE.search(source)):
        codes.append("population")
    if CAUSE.search(clause) and (not CAUSE.search(source) or LIMIT.search(source)):
        codes.append("causality")
    return codes


def decisions(entries):
    result = {}
    for did, entry in entries.items():
        ctx = {"judgment": entry["judgment"], "action": entry["action"],
               "observations": [f"{did}/{i}" for i, fact in enumerate(entry["facts"], 1)
                                if fact.get("kind") not in ("hypothesis", "inference")
                                and not fact.get("contextual")]}
        if "boundary" in entry:
            ctx.update(boundary=entry["boundary"], intent=entry["intent"])
        if "cross_source" in entry:
            review = entry["cross_source"]
            needed = set()
            for t in review["tensions"]:
                needed.update(t["support"] + t["against"])
            for dependency in review["pivotal"]:
                needed.update(dependency["indexes"])
            if "decision" in review:
                eligible = [r["index"] for r in review["decision"]["readings"] if not r["excluded"]]
                needed.update(eligible)
                usable = [f"{did}/{i+1}" for i in eligible]
                ctx["excluded_from_decision"] = [key for key in ctx["observations"] if key not in usable]
                ctx["observations"] = usable
            ctx.update(cross_source=review, must_review=[f"{did}/{i+1}" for i in sorted(needed)])
        result[did] = ctx
    return result


def _alerts(key, clause, excerpt, figure=None, source_index=None):
    for code in signals(clause, excerpt, figure):
        yield {"key": key, "clause": clause, "source_index": source_index, "code": code,
               "level": "conflict" if code in CONFLICTS else "check",
               "reason": CONFLICTS.get(code) or PROMPTS[code]}


def _decision_alerts(did, context, records, basis):
    evidence = "。".join(records[key]["text"] for key in basis)
    for field in ("judgment", "action"):
        for clause in CLAUSES.split(context[field]):
            if clause.strip():
                values = [raw for raw, (_, unit) in claim_support.quantities(clause) if unit != "date"]
                # Do not guess which predicate belongs to which value in a compound clause.
                yield from _alerts(f"{did}/{field}", clause.strip(), evidence, values[0] if len(values) == 1 else None)


def scan(records, contexts):
    alerts = []
    for key, ctx in records.items():
        for pos, unit in enumerate(ctx["units"], 1):
            for index, pin in enumerate(ctx["sources"]):
                if unit.get("matches") and index not in unit["matches"]:
                    continue
                alerts.extend(_alerts(f"{key}#{pos}", unit["clause"], pin["excerpt"],
                                      unit.get("figure"), index))
    for did, context in contexts.items():
        alerts.extend(_decision_alerts(did, context, records, context["observations"]))
    return alerts


def prepare(form, records, contexts):
    form["semantic_flags"] = scan(records, contexts)
    form["decisions"] = {key: {"context": ctx, "basis": [], "reason": "", "limit": "", "verdict": ""}
                         for key, ctx in contexts.items()}
    for alert in form["semantic_flags"]:
        if alert["source_index"] is not None and alert["level"] == "check":
            key, number = alert["key"].rsplit("#", 1)
            form["support"][key]["checks"][int(number) - 1]["qualification"] = {"quote": "", "explanation": ""}


def _follow_up(result, key, clause, reason):
    result["follow_up"].append({"question": key, "reason": reason, "search_for": f"核实「{clause}」所需的原始记录",
                                "stop_when": "获得同口径证据，或收窄判断并披露仍未验证的条件"})
    result["errors"].append(f"{key} {reason}：{clause}")


def _qualified(note, excerpt, has_text):
    if not isinstance(note, dict) or not all(has_text(note.get(k)) for k in ("quote", "explanation")):
        return False
    quote = note["quote"].strip()
    # Require an intact phrase from this passage, not a stray digit or a shared keyword.
    return (quote in excerpt and quote != note["explanation"].strip()
            and any(part.strip() in quote for part in CLAUSES.split(excerpt) if re.search(r"[^\W\d_]", part)))


def validate(form, records, contexts, bindings, result, has_text):
    """Recompute checks on the chosen sources, never trust saved candidate warnings."""
    errors = result["errors"]
    selected = result["semantic_flags"] = []
    for ref, unit, check, excerpt in bindings:
        index = check["source_index"]
        clause = unit["clause"]
        flags = list(_alerts(ref, clause, excerpt, unit.get("figure"), index))
        operation = check.get("calculation", {}).get("operation")
        if (operation in ("increase", "decrease") and _opposite(clause, operation, UP, DOWN)
                and not any(f["code"] == "direction" for f in flags)):
            flags.append({"key": ref, "clause": clause, "source_index": index, "code": "direction",
                          "level": "conflict", "reason": CONFLICTS["direction"]})
        if not flags:
            continue
        selected.extend(flags)
        conflicts = [f["reason"] for f in flags if f["level"] == "conflict"]
        if conflicts:
            _follow_up(result, ref, clause, "、".join(conflicts))
        elif check["basis"] != "original" or not _qualified(check.get("qualification"), excerpt, has_text):
            _follow_up(result, ref, clause, "、".join(f["reason"] for f in flags) +
                       "。需在 qualification 中摘引所选原句并解释适用边界")

    rows = form.get("decisions")
    if not isinstance(rows, dict) or set(rows) != set(contexts):
        errors.append("decisions 须逐一复核综合判断和行动建议")
        return
    for did, ctx in contexts.items():
        row = rows[did]
        if not isinstance(row, dict) or row.get("context") != ctx:
            errors.append(f"{did} 判断、行动或可引用的观察已改变")
            continue
        if row.get("verdict") == "needs_research":
            _follow_up(result, did, ctx["action"], row["reason"] if has_text(row.get("reason")) else "待核对判断依据")
            continue
        basis = row.get("basis")
        if (not isinstance(basis, list) or any(k not in ctx["observations"] for k in basis)
                or len(set(basis)) != len(basis) or (not basis and ctx["observations"])):
            errors.append(f"{did} basis 须指向本题中实际使用的观察记录")
            continue
        missing = set(ctx.get("must_review", ())) - set(basis)
        if missing:
            errors.append(f"{did} 请在 basis 核对分歧、关键证据及门槛读数，尚缺 " + "、".join(sorted(missing)))
        if (row.get("verdict") != "bounded" or not all(has_text(row.get(k)) for k in ("reason", "limit"))
                or row["reason"].strip() == row["limit"].strip()):
            errors.append(f"{did} 请分别说明推理依据和不能据此作出的判断")
        if "boundary" in ctx and row.get("limit") != ctx["boundary"]:
            _follow_up(result, did, ctx["judgment"], "复核意见尚未落实到摘要")
        for flag in _decision_alerts(did, ctx, records, basis):
            selected.append(flag)
            if flag["level"] == "conflict":
                _follow_up(result, flag["key"], flag["clause"], flag["reason"])
            else:
                result["warnings"].append(f"{flag['key']} {flag['reason']}，请对照已登记的推理边界")
