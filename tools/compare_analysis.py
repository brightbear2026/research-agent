"""Read-only comparison of a baseline and two reviews of the same archived corpus."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import sys

from jinja2 import Environment, FileSystemLoader, StrictUndefined

if __package__:
    from . import analysis_review
    from .delivery import acceptance
    from .render_html import split_frontmatter
else:
    import analysis_review
    from delivery import acceptance
    from render_html import split_frontmatter


def _read(root: Path, rel: str):
    return json.loads((root / rel).read_text(encoding="utf-8"))


def _snapshot(root: Path) -> tuple[dict, list, list]:
    chapters = _read(root, "data/chapter_meta.json")
    with (root / "data/citations.csv").open(encoding="utf-8-sig") as f:
        refs = list(csv.DictReader(f))
    md = (root / "report/research_report.md").read_text(encoding="utf-8")
    meta, _ = split_frontmatter(md)
    if not meta.get("data_cutoff_date"):
        raise ValueError("缺少资料截止日，不能进行同题对照")
    snapshot = {
        "cutoff": str(meta["data_cutoff_date"]),
        "topic": meta.get("research_topic") or meta.get("title"),
        "chapters": [{key: ch[key] for key in ("chapter_id", "sources", "data_points")} for ch in chapters],
        "citations": [(row["id"], row["url"], row["tier"]) for row in refs],
    }
    return snapshot, chapters, refs


def _usage(root: Path):
    if not (root / "data/time_breakdown.json").is_file():
        return None
    return _read(root, "data/time_breakdown.json").get("usage") or None


def _arm(root: Path, baseline: dict, decision: str) -> dict:
    status, record = acceptance(root)
    if status != "accepted":
        raise ValueError(f"{root.name} 需要当前文件的严格质检记录，状态为 {status}")
    snapshot, chapters, refs = _snapshot(root)
    if snapshot != baseline:
        raise ValueError(f"{root.name} 与原稿的题目、截止日、来源、证据或引用表不一致")
    brief = _read(root, "sources/delivery_brief.json")
    entries = analysis_review.load(root, brief, chapters, refs)
    if decision not in entries:
        raise ValueError(f"{root.name} 没有登记 {decision}")
    if _read(root, "data/claim_ledger.json").get("analysis_digest") != analysis_review.digest(entries):
        raise ValueError("分析记录与组装稿不一致")
    return {"review": entries[decision], "usage": _usage(root),
            "warnings": record["summary"]["warnings"], "file_digest": record["delivery_digest"]}


def same_rule(left: dict, right: dict) -> None:
    def rule(entry):
        decision = entry.get("cross_source", {}).get("decision") or {}
        return decision.get("rule")
    if rule(left) != rule(right):
        raise ValueError("决策门槛、方向或适用范围发生变化，请另立评测基线")


def difference(standard: dict, expanded: dict) -> dict:
    """Counts are descriptive. No semantic grade or token estimate is inferred."""
    same_rule(standard, expanded)
    if standard.get("focus") != expanded.get("focus"):
        raise ValueError("对照问题的机制或根因分析要求发生变化")
    if any(standard[k] != expanded[k] for k in ("question", "hypotheses")):
        raise ValueError("对照问题或竞争性假设发生变化")
    def questions(entry):
        return [(check["id"], check["question"]) for check in entry.get("checks", [])]

    if questions(standard) != questions(expanded):
        raise ValueError("对照的子问题发生变化")

    def identity(fact):
        return (fact["chapter"], fact["evidence"], fact["source"])

    old = {identity(f): f for f in standard["facts"]}
    new = {identity(f): f for f in expanded["facts"]}
    if not old or any(new.get(k) != v for k, v in old.items()):
        raise ValueError("扩展组必须保留原复核组的全部观察、口径和证据评价")
    added = [f for k, f in new.items() if k not in old]
    return {
        "records": [len(old), len(new)],
        "added_citations": sorted({f["citation"] for f in added}),
        "record_increase_pct": round(100 * len(added) / len(old), 2),
        "independent_groups": [standard["independent_groups"], expanded["independent_groups"]],
        "preferred": [standard["preferred"], expanded["preferred"]],
        "changed_text": [k for k in ("judgment", "comparison", "gap", "action", "change_if", "scope_limit", "checks")
                         if standard.get(k) != expanded.get(k)],
        "interpretation": "统计进入专题复核的记录增量。文本变化需人工评审，不能据此推算费用或质量增幅。",
    }


def compare(baseline: Path, standard: Path, expanded: Path, decision: str) -> dict:
    if len({p.resolve() for p in (baseline, standard, expanded)}) != 3:
        raise ValueError("三份对照稿需要独立目录")
    snapshot, chapters, refs = _snapshot(baseline)
    b = _arm(standard, snapshot, decision)
    c = _arm(expanded, snapshot, decision)
    delta = difference(b["review"], c["review"])
    original = (baseline / "report/research_report.md").read_text(encoding="utf-8")
    original_digest = analysis_review.digest({"text": original})
    original = re.split(r"(?m)^#{1,3}\s+参考文献\s*$", original, maxsplit=1)[0]
    ids = {int(s) for s in re.findall(r"\[(\d+)\]", original)}
    return {
        "corpus": {"topic": snapshot["topic"], "cutoff": snapshot["cutoff"],
                   "digest": analysis_review.digest(snapshot), "chapters": len(chapters),
                   "evidence": sum(len(ch["data_points"]) for ch in chapters), "citations": len(refs)},
        "decision": decision, "A": {"usage": _usage(baseline), "text_digest": original_digest,
                                    "already_cited": sorted({f["citation"] for f in c["review"]["facts"]} & ids)},
        "B": b, "C": c, "delta": delta,
    }


LAYERS = {"facts": "资料与口径", "comparison": "跨章归纳", "judgment": "独立判断", "action": "决策建议"}


def validate_notes(notes: dict, data: dict, original: str) -> None:
    """Editorial comments are optional, attributed and bound to the actual drafts."""
    if not isinstance(notes, dict) or not isinstance(notes.get("reviewer"), str) or not notes["reviewer"].strip():
        raise ValueError("评语须登记评审身份或角色")
    if notes.get("versions") != [analysis_review.digest({"text": original}),
                                  data["B"]["file_digest"], data["C"]["file_digest"]]:
        raise ValueError("稿件已变更，请重新评审")
    if notes.get("decision") != data["decision"]:
        raise ValueError("评语与本次问题不一致")
    excerpts = notes.get("excerpts")
    if not isinstance(excerpts, list) or not excerpts or any(
        not isinstance(x, str) or not x.strip() or x not in original for x in excerpts
    ):
        raise ValueError("A 稿摘录须在原始 Markdown 中逐字可查")
    layers = notes.get("layers")
    if not isinstance(layers, dict) or set(layers) != set(LAYERS) or any(
        not isinstance(s, str) or not s.strip() for s in layers.values()
    ):
        raise ValueError("请按四个维度分别评审")


def html(data: dict, notes: dict | None = None) -> str:
    env = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"),
                      autoescape=True, undefined=StrictUndefined)
    return env.get_template("analysis-comparison.html.j2").render(
        **data, notes=notes, layers=LAYERS, effects=analysis_review.EFFECTS,
        b=data["B"]["review"], c=data["C"]["review"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "standard", "expanded"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--decision", default="D1")
    parser.add_argument("--format", choices=["json", "html"], default="json")
    parser.add_argument("--notes", type=Path, help="经过版本与原文核对的四项评语 JSON")
    args = parser.parse_args()
    try:
        result = compare(args.baseline, args.standard, args.expanded, args.decision)
        notes = None
        if args.notes:
            original = (args.baseline / "report/research_report.md").read_text(encoding="utf-8")
            notes = json.loads(args.notes.read_text(encoding="utf-8"))
            validate_notes(notes, result, original)
            result["review_notes"] = notes
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"无法对照：{exc}", file=sys.stderr)
        return 1
    print(html(result, notes) if args.format == "html" else json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
