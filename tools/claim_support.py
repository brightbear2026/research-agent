"""Locate the passages behind each figure and clause. Never infer truth from a match."""
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
import re
import unicodedata

# Match complete quantities. In particular, 18.4%, 118.4% and 18.4 points differ.
_NUMBER = re.compile(
    r"(?<![a-zA-Z0-9_.])(?:"
    r"(?P<year>(?:19|20)\d{2})\s*(?:[-/](?P<iso_month>\d{1,2})[-/](?P<iso_day>\d{1,2})"
    r"|年(?:\s*(?P<month>\d{1,2})\s*月(?:\s*(?P<day>\d{1,2})\s*[日号])?)?|(?=全年))"
    r"|(?:(?P<sign>[+−-])\s*)?(?P<currency>\$\s*)?"
    r"(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    r"(?:\s*(?P<scale>billion\b|million\b|thousand\b|万亿|亿|万|千))?"
    r"(?:\s*(?P<unit>percentage points?\b|percent\b|%|个百分点|美元|人民币|元|倍|USD\b|人时|小时|分钟|秒|年|月|日))?)",
    re.I,
)
_SCALES = {"万亿": 12, "billion": 9, "亿": 8, "million": 6, "万": 4, "thousand": 3, "千": 3}
_UNITS = {"percent": "%", "美元": "usd", "人民币": "元",
          "percentage point": "个百分点", "percentage points": "个百分点"}
_SPLIT = re.compile(r"[。！？；;\n]|(?<!\d)[，,]|[，,](?!\d{3}(?:\D|$))|\.(?=\s|$)")


def quantities(text):
    for m in _NUMBER.finditer(unicodedata.normalize("NFKC", text)):
        if m["year"]:
            date = tuple(int(m[k]) for k in ("year", "month", "day", "iso_month", "iso_day") if m[k])
            yield m[0].strip(), (date, "date")
            continue
        scale = _SCALES.get((m["scale"] or "").lower(), 0)
        sign = "-" if m["sign"] in ("-", "−") else ""
        # Decimal from a string avoids rounding or converting via float.
        number = Decimal(sign + m["number"].replace(",", "") + "e" + str(scale))
        unit = "usd" if m["currency"] else (m["unit"] or "").lower()
        yield m[0].strip(), (number, _UNITS.get(unit, unit))


def _quantity(text):
    if not isinstance(text, str):
        return None
    text = unicodedata.normalize("NFKC", text.strip())
    if not _NUMBER.fullmatch(text):
        return None
    return next(quantities(text))[1]


def _calculated(unit, calc, source):
    """Check an exact percentage derived from two original values. Never evaluate input code."""
    if not isinstance(calc, dict) or source is None:
        return False
    target = _quantity(unit.get("figure"))
    start, end = _quantity(calc.get("base")), _quantity(calc.get("value"))
    if not target or target[1] != "%" or not start or not end or start[1] != end[1]:
        return False
    if start[1] in {"date", "%", "个百分点"} or start[0] <= 0 or end[0] < 0:
        return False
    values = {value for _, value in quantities(source["excerpt"])}
    if start not in values or end not in values:
        return False
    ratio = Fraction(end[0]) / Fraction(start[0])
    if calc.get("operation") == "share" and ratio > 1:
        return False
    expected = {"decrease": 1 - ratio, "increase": ratio - 1, "share": ratio}.get(calc.get("operation"))
    return expected is not None and expected >= 0 and expected * 100 == target[0]


def _context(text, kind, sources):
    indexed = [{value for _, value in quantities(pin["excerpt"])} for pin in sources]
    units = []
    for part in _SPLIT.split(text):
        clause = part.strip()
        if not clause:
            continue
        figures = list(quantities(clause))
        if not figures:
            units.append({"clause": clause})
        for display, value in figures:
            units.append({"clause": clause, "figure": display,
                          "category": "date" if value[1] == "date" else "number",
                          "matches": [i for i, values in enumerate(indexed) if value in values]})
    return {"text": text, "kind": kind, "sources": sources, "units": units}


def contexts(questions, entries, chapters):
    """Keep bindings local to the question or the exact chapter/evidence/source triple."""
    result = {}
    for key, question in questions.items():
        if question["status"] != "unanswered":
            result[key] = _context(question.get("answer") or "", question["status"], question["sources"])
        for name, kind in (("inference", "inference"), ("benchmark", "reported")):
            row = question.get("decision_response", {}).get(name)
            if row is not None:
                pins = [s for s in question["sources"] if s["evidence_id"] == row["evidence_id"]
                        and s["source_id"] == row["source_id"]]
                result[f"{key}/{name}"] = _context(row["text"], kind, pins)
    points = {(ch["chapter_id"], p["evidence_id"]): p for ch in chapters for p in ch["data_points"]}
    for did, entry in entries.items():
        for i, fact in enumerate(entry["facts"], 1):
            pins = []
            point = points[fact["chapter"], fact["evidence"]]
            for loc in point.get("provenance", []):
                if (loc.get("source_id") == fact["source"] and
                        all(isinstance(loc.get(k), str) and loc[k].strip()
                            for k in ("locator", "excerpt", "access_date"))):
                    pins.append({"evidence_id": fact["evidence"], "source_id": fact["source"],
                                 "url": fact["url"], "citation": fact["citation"],
                                 "locator": loc["locator"], "excerpt": loc["excerpt"],
                                 "access_date": loc["access_date"]})
            result[f"{did}/{i}"] = _context(fact["finding"], fact.get("kind", "legacy"), pins)
    return result


def template(records):
    return {key: {"context": ctx, "checks": [
        {"source_index": None, "basis": "", "scope": "", "reason": "", "verdict": ""}
        for _ in ctx["units"]]} for key, ctx in records.items()}


def validate(records, supplied, result, has_text):
    """Return valid bindings so an unrelated incomplete row cannot hide another issue."""
    bindings = []
    errors = result["errors"]
    result["claims"] = sum(len(ctx["units"]) for ctx in records.values())
    if not isinstance(supplied, dict) or set(supplied) != set(records):
        errors.append("support 须覆盖所有已作答的 P0 问题与分析观察")
        return bindings
    for key, ctx in records.items():
        row = supplied[key]
        if not isinstance(row, dict) or row.get("context") != ctx:
            errors.append(f"{key} 分项复核的原句、数字或证据已改变")
            continue
        checks = row.get("checks")
        if not ctx["units"] or not isinstance(checks, list) or len(checks) != len(ctx["units"]):
            errors.append(f"{key} 需逐项复核有效原句")
            continue
        for pos, (unit, check) in enumerate(zip(ctx["units"], checks), 1):
            ref = f"{key}#{pos}"
            previous = len(errors)
            if not isinstance(check, dict):
                errors.append(f"{ref} 缺少复核记录")
                continue
            index = check.get("source_index")
            source = ctx["sources"][index] if type(index) is int and 0 <= index < len(ctx["sources"]) else None
            derived = "calculation" in check
            reason = None
            if not ctx["sources"]:
                reason = "缺少有原句和定位的已引用来源"
            elif derived and (check.get("basis") != "original" or not _calculated(unit, check["calculation"], source)):
                reason = "无法根据同一原文中的基数和比较值复算百分比"
            elif not derived and "matches" in unit and not unit["matches"]:
                label = "日期" if unit["category"] == "date" else "数字"
                reason = f"摘录未覆盖{label} {unit['figure']}"
            elif check.get("verdict") == "needs_research":
                reason = check.get("reason") if has_text(check.get("reason")) else "待补查原文"
            if reason:
                target = f"核对「{unit['clause']}」的主体、时间、单位与分母"
                result["follow_up"].append({"question": ref, "reason": reason, "search_for": target,
                    "stop_when": "取得同口径原句及位置，或缩小结论并明确披露缺口"})
                errors.append(f"{ref} {reason}，{target}")
                continue
            if source is None:
                errors.append(f"{ref} 请选择对应的 source_index")
            elif not derived and "matches" in unit and index not in unit["matches"]:
                errors.append(f"{ref} 所选摘录没有 {unit['figure']}，请逐项绑定")
            if not all(has_text(check.get(k)) for k in ("scope", "reason")):
                errors.append(f"{ref} 须说明统计口径或适用条件及核对依据")
            expected = {"inference": "inferred", "hypothesis": "untested",
                        "reported": "attributed", "partial": "limited"}.get(ctx["kind"], "supported")
            if check.get("verdict") != expected:
                errors.append(f"{ref} 请核实该项是否符合 {expected}，有疑问填 needs_research")
            if check.get("basis") != "original":
                if expected == "limited" and check.get("basis") == "excerpt":
                    result["warnings"].append(f"{ref} 仅核对摘录，保留局限")
                else:
                    errors.append(f"{ref} 须核对所选原文，摘录命中不能代替复核")
            if len(errors) == previous:
                bindings.append((ref, unit, check, source["excerpt"]))
    return bindings
