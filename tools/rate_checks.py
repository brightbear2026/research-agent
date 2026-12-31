"""Recompute rates from counts after deciding what constitutes one observation."""
from __future__ import annotations

import argparse
import csv
from fractions import Fraction
import json
from pathlib import Path
import re


def _counts(row, fields):
    if not isinstance(row, dict) or set(row) != set(fields):
        raise ValueError(f"计数必须包含 {', '.join(fields)}")
    values = [row[k] for k in fields]
    if any(type(v) is not int or v < 0 for v in values):
        raise ValueError("计数只能是非负整数")
    return values


def _groups(rows):
    if not isinstance(rows, dict) or len(rows) < 2:
        raise ValueError("需要至少两个独立分组")
    groups = {}
    for name, pair in rows.items():
        if not name.strip() or name.strip() != name:
            raise ValueError("请核对分组名称与空格")
        yes, total = _counts(pair, ("yes", "total"))
        if not total or yes > total:
            raise ValueError(f"{name} 分母为零或分子超过分母")
        groups[name] = (yes, total)
    return groups


def _mix(row):
    before, after = _groups(row.get("before")), _groups(row.get("after"))
    if before.keys() != after.keys():
        raise ValueError("前后分组必须相同，不能静默丢弃缺失组")
    def overall(groups):
        return Fraction(sum(y for y, n in groups.values()), sum(n for y, n in groups.values()))
    old, new = overall(before), overall(after)
    denominator = sum(n for y, n in before.values())
    adjusted = sum(before[g][1] * Fraction(*after[g]) for g in before) / denominator
    metrics = {"before": old, "after": new, "adjusted": adjusted}
    warnings = []
    if (new - old) * (adjusted - old) < 0:
        warnings.append("固定基期分组占比后，变化方向与总体相反。请核实样本构成和观察期。")
    return metrics, warnings


def _bounds(row):
    yes, no, unknown = _counts(row.get("counts"), ("yes", "no", "unknown"))
    total = yes + no + unknown
    if not total:
        raise ValueError("样本总数为零")
    metrics = {"low": Fraction(yes, total), "high": Fraction(yes + unknown, total)}
    if yes + no:
        metrics["known"] = Fraction(yes, yes + no)
    return metrics, ["存在未查清记录，不能按全部未发生处理。"] if unknown else []


def _unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"重复字段或分组 {k}")
        obj[k] = v
    return obj


def compute(row, source_ids):
    if not isinstance(row, dict) or not isinstance(row.get("metric"), str) or not row["metric"].strip():
        raise ValueError("请填写指标和计数单位 metric")
    name = row["metric"]
    ids = row.get("sources")
    if not isinstance(ids, list) or not ids or any(not isinstance(v, str) or not v.strip() or
                                                 v not in source_ids for v in ids):
        raise ValueError(f"{name} 的来源未登记，请核对 citations.csv 编号")
    common = {"kind", "metric", "sources", "expected"}
    if row.get("kind") == "mix" and row.keys() <= common | {"before", "after"}:
        values, notes = _mix(row)
    elif row.get("kind") == "bounds" and row.keys() <= common | {"counts"}:
        values, notes = _bounds(row)
    else:
        raise ValueError(f"{name} 类型或字段有误，只支持 mix 和 bounds")
    expected = row.get("expected", {})
    if not isinstance(expected, dict) or not expected.keys() <= values.keys():
        raise ValueError(f"{name} 复核字段不匹配")
    if not expected:
        notes.append("仅完成试算，未登记需核对的百分数。请对照正文填写 expected。")
    for k, label in expected.items():
        if not isinstance(label, str) or not re.fullmatch(r"(?:0|[1-9]\d{0,2})(?:\.\d{1,6})?%", label):
            raise ValueError(f"{name} {k} 需填写百分数，如 67.5%")
        # Compare at the writer's displayed precision, rounding halves up.
        factor = 10 ** len(label[:-1].partition(".")[2])
        actual = (values[k] * 100 * factor + Fraction(1, 2)) // 1
        if Fraction(label[:-1]) * factor != actual:
            raise ValueError(f"{name} {k} 登记为 {label}，按计数复算为 {float(values[k]*100):.8g}%")
    return {"metric": name, "sources": ids, "rates": {k: f"{float(100*v):.8g}%" for k, v in values.items()},
            "checked": list(expected), "notes": notes}


def review(root: Path, source_ids: set[str]):
    path = root / "data/rate_checks.json"
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("比例复算输入须为课题内的普通文件")
    if not path.exists():
        return []
    if not path.is_file():
        raise ValueError("比例复算输入须为普通文件")
    rows = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(rows, list) or not rows:
        raise ValueError("比例复算输入应为非空数组")
    return [compute(row, source_ids) for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    root = parser.parse_args().root
    try:
        with (root / "data/citations.csv").open(encoding="utf-8-sig", newline="") as f:
            sources = {r.get("id") for r in csv.DictReader(f)}
        result = review(root, sources)
        if not result:
            raise ValueError("没有找到 data/rate_checks.json")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(1, f"比例复算失败。{exc}\n")


if __name__ == "__main__":
    main()
