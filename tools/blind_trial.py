"""Offline three-way review. The native arm never has to adopt the research workflow."""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import secrets

ARMS = ("A", "B", "C")
CRITERIA = {"discovery": "发现关键问题", "evidence": "取得关键证据", "mechanism": "解释原因",
            "challenge": "挑战前提", "action": "支持决策", "clarity": "清晰易读"}
COUNTERS = ("tokens", "seconds", "tool_calls")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def read(root, rel):
    path = root / rel
    if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("仅接受本轮目录内的普通文件")
    return path.read_text(encoding="utf-8-sig").strip()


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


def text(s):
    return isinstance(s, str) and bool(s.strip())


def controls(root):
    question = read(root, "question.md")
    if not question:
        raise ValueError("请提供题目和指定材料")
    protocol = json.loads(read(root, "protocol.json"))
    if not all(text(protocol.get(k)) for k in ("model", "tools", "cutoff", "rule", "design")):
        raise ValueError("需要模型版本、工具、截止日、决策标准与试验类型")
    if protocol["model"] == "替换为实测模型版本":
        raise ValueError("请先填写实测模型版本")
    date.fromisoformat(protocol["cutoff"])
    if protocol["design"] not in ("fixed", "open", "prompt"):
        raise ValueError("design 仅支持 fixed、open 或 prompt")
    limits = protocol["limits"]
    if set(limits) != set(COUNTERS) or any(type(n) is not int or n < 0 for n in limits.values()):
        raise ValueError("请统一登记 token、秒和工具调用上限")
    if not limits["tokens"] or not limits["seconds"]:
        raise ValueError("时间和 token 上限须大于零")
    return question, protocol, digest([question, protocol])


def snapshot(root):
    question, protocol, binding = controls(root)
    limits = protocol["limits"]
    runs = {}
    for arm in ARMS:
        run = json.loads(read(root, f"{arm}/run.json"))
        if run.get("controls") != binding or run.get("model") != protocol["model"]:
            raise ValueError(f"{arm} 的题目、模型或实验设置不一致")
        if run.get("status") == "failed":
            if not text(run.get("reason")):
                raise ValueError("失败须记录原因")
            runs[arm] = {"run": run, "eligible": False}
            continue
        if run.get("status") != "completed":
            raise ValueError(f"{arm} 尚未完成")
        report = read(root, f"{arm}/report.md")
        if not report:
            raise ValueError("空稿不能评审")
        for k in COUNTERS:
            if run.get(k) is not None and (type(run[k]) is not int or run[k] < 0):
                raise ValueError(f"实耗 {k} 无效")
        runs[arm] = {"run": run, "report": report,
                     "eligible": all(run.get(k) is not None and run[k] <= limits[k] for k in COUNTERS)}
    return {"question": question, "protocol": protocol, "runs": runs}


def prepare(root, out):
    data = snapshot(root)
    arms = list(ARMS)
    secrets.SystemRandom().shuffle(arms)
    order = dict(zip(("甲", "乙", "丙"), arms))
    key = {"order": order, "snapshot": digest(data)}
    blind = {"id": digest(key), "question": data["question"], "criteria": CRITERIA, "reports": {}}
    form = {"id": digest(key), "reviewer": "", "items": {}}
    for label, arm in order.items():
        if "report" not in data["runs"][arm]:
            continue
        blind["reports"][label] = data["runs"][arm]["report"]
        form["items"][label] = {"critical_error": None, "reason": "",
                                "grades": {k: {"grade": "", "excerpt": "", "reason": ""} for k in CRITERIA}}
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("请使用空目录，以免覆盖旧评审")
    save(out / "blind-key.json", key)
    save(out / "blind-reader.json", blind)
    save(out / "blind-review.json", form)
    return key, blind, form


def assess(root, out):
    data = snapshot(root)
    key = json.loads(read(out, "blind-key.json"))
    form = json.loads(read(out, "blind-review.json"))
    reader = json.loads(read(out, "blind-reader.json"))
    if (key.get("snapshot") != digest(data) or reader.get("id") != digest(key)
            or form.get("id") != digest(key) or set(key["order"]) != {"甲", "乙", "丙"}
            or sorted(key["order"].values()) != list(ARMS)):
        raise ValueError("输入或盲评编号有变化，请重新评审")
    reports = {label: data["runs"][arm]["report"] for label, arm in key["order"].items()
               if "report" in data["runs"][arm]}
    if (reader["reports"] != reports or reader["question"] != data["question"] or reader["criteria"] != CRITERIA
            or set(form["items"]) != set(reports) or not text(form.get("reviewer"))):
        raise ValueError("盲评稿、评审人或评审项不完整")
    results = {}
    for label, arm in key["order"].items():
        run = data["runs"][arm]
        results[arm] = {"run": run["run"], "within_budget": run["eligible"]}
        if label not in reports:
            continue
        item = form["items"][label]
        if (type(item.get("critical_error")) is not bool or not text(item.get("reason"))
                or set(item["grades"]) != set(CRITERIA)):
            raise ValueError("须单列重大事实错误并完成六项评阅")
        for row in item["grades"].values():
            if row["grade"] not in ("met", "partial", "missing") or not text(row["reason"]):
                raise ValueError("逐项填写等级与理由")
            excerpt = row.get("excerpt", "")
            if (excerpt or row["grade"] != "missing") and (not text(excerpt) or excerpt not in reports[label]):
                raise ValueError("摘录必须来自被评阅的稿件")
        results[arm]["review"] = item
    return {"design": data["protocol"]["design"], "reviewer": form["reviewer"], "results": results,
            "comparable": all(r["within_budget"] and not r["review"]["critical_error"] for r in results.values()),
            "note": "实耗缺失、超额、失败或重大错误均不作三方排名。单轮与提示词试验不能证明完整流程的效果。"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("controls", "prepare", "assess"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "controls":
            print(controls(args.root)[2])
        elif not args.out:
            parser.error("请指定 --out")
        elif args.command == "prepare":
            prepare(args.root, args.out)
        else:
            print(json.dumps(assess(args.root, args.out), ensure_ascii=False, indent=2))
    except (OSError, TypeError, KeyError, AttributeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
