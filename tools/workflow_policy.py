#!/usr/bin/env python3
"""统一研究模式与六阶段状态机。Claude、ChatGPT Work 和 CLI 共用。"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

if __package__:
    from . import adaptive, discovery, independent_review, source_comparison, synthesis, terminology
    from .analysis_review import validate_plan
    from .delivery import acceptance
    from .research_quality import planned_questions
else:
    import adaptive
    import discovery
    import independent_review
    import source_comparison
    import synthesis
    import terminology
    from analysis_review import validate_plan
    from delivery import acceptance
    from research_quality import planned_questions


STATE_REL = ".research-workflow.json"
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "workflow_modes.yaml"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_config(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.get("version") != 1:
        raise ValueError("workflow 配置版本无效")
    phases = config.get("phases")
    modes = config.get("modes")
    if not isinstance(phases, list) or len(phases) != 6 or len(set(phases)) != 6:
        raise ValueError("workflow 必须定义六个不重复阶段")
    if not isinstance(modes, dict) or set(modes) != {"regular", "plan", "execution"}:
        raise ValueError("workflow 必须定义 regular/plan/execution 三种模式")
    for name, policy in modes.items():
        if policy.get("stop_after") not in phases:
            raise ValueError(f"{name}.stop_after 不在阶段列表")
        unknown = set(policy.get("confirmation_after", [])) - set(phases)
        if unknown:
            raise ValueError(f"{name}.confirmation_after 含未知阶段：{sorted(unknown)}")
    return config


def initial_state(mode: str, config: dict[str, Any]) -> dict[str, Any]:
    if mode not in config["modes"]:
        raise ValueError(f"未知模式：{mode}")
    return {
        "state_version": 1,
        "mode": mode,
        "phase": config["phases"][0],
        "phase_status": "in_progress",
        "workflow_status": "running",
        "confirmation_count": 0,
        "completed_phases": [],
        "completeness_debt": None,
        "source_failures": {},
        "external_failures": [],
        "research_gaps": [],
        "chapter_progress": {},
        "phase_started_at": now_iso(),
        "telemetry": {"phase_durations": {}},
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }


def register_chapters(state: dict[str, Any], chapter_ids: list[str]) -> dict[str, Any]:
    """登记阶段四章节；幂等保留已完成状态，供中断后恢复。"""
    invalid = [item for item in chapter_ids if not re.fullmatch(r"ch\d{2}", item)]
    if invalid:
        raise ValueError(f"章节 ID 必须匹配 chNN：{invalid}")
    if len(set(chapter_ids)) != len(chapter_ids):
        raise ValueError("章节 ID 不得重复")
    updated = json.loads(json.dumps(state, ensure_ascii=False))
    progress = updated.setdefault("chapter_progress", {})
    for index, chapter_id in enumerate(chapter_ids):
        current = progress.setdefault(chapter_id, {})
        current.setdefault("status", "pending")
        current.setdefault("attempts", 0)
        current["order"] = index
        current.setdefault("updated_at", now_iso())
    updated["updated_at"] = now_iso()
    return updated


def update_chapter_status(
    state: dict[str, Any],
    chapter_id: str,
    status: str,
    *,
    max_attempts: int | None = None,
) -> dict[str, Any]:
    if status not in {"pending", "in_progress", "completed", "failed"}:
        raise ValueError(f"无效章节状态：{status}")
    progress = state.get("chapter_progress", {})
    if chapter_id not in progress:
        raise ValueError(f"章节尚未登记：{chapter_id}")
    updated = json.loads(json.dumps(state, ensure_ascii=False))
    item = updated["chapter_progress"][chapter_id]
    if item.get("status") == "completed" and status != "completed":
        raise ValueError(f"已完成章节不能回退：{chapter_id}")
    if status == "in_progress" and item.get("status") != "in_progress":
        # 熔断：章节重派次数达上限则拒绝，防止卡死章节无限重派（35 轮式空转）。
        if max_attempts is not None and int(item.get("attempts", 0)) >= max_attempts:
            raise ValueError(
                f"章节 {chapter_id} 的重派次数已达上限 {max_attempts}，不再重派；"
                "请升级检索策略、放宽研究维度，或转资料缺口（record-failure）后继续"
            )
        item["attempts"] = int(item.get("attempts", 0)) + 1
        # 遥测：首次进入 in_progress 记起点；重派不重置（墙钟口径，含等待时间）
        item.setdefault("started_at", now_iso())
    if status == "in_progress":
        item.setdefault("started_at", now_iso())
    if status == "completed":
        item["completed_at"] = now_iso()
    item["status"] = status
    item["updated_at"] = now_iso()
    updated["updated_at"] = now_iso()
    return updated


def next_incomplete_chapter(state: dict[str, Any]) -> str | None:
    progress = state.get("chapter_progress", {})
    candidates = [
        (int(item.get("order", 0)), chapter_id)
        for chapter_id, item in progress.items()
        if item.get("status") != "completed"
    ]
    return min(candidates)[1] if candidates else None


def advance_state(
    state: dict[str, Any],
    config: dict[str, Any],
    *,
    confirmed: bool = False,
    root: Path | None = None,
) -> tuple[dict[str, Any], str]:
    """完成当前阶段并推进；需要确认时未确认则不改变状态。"""
    if state.get("workflow_status") != "running":
        return state, f"workflow_already_{state.get('workflow_status')}"
    mode = state["mode"]
    phase = state["phase"]
    policy = config["modes"][mode]
    if phase == "research":
        progress = state.get("chapter_progress", {})
        if not progress:
            return state, "chapters_not_registered"
        if next_incomplete_chapter(state) is not None:
            return state, "chapters_incomplete"
    needs_confirmation = phase in policy.get("confirmation_after", [])
    if needs_confirmation and not confirmed:
        return state, "needs_confirmation"

    updated = json.loads(json.dumps(state, ensure_ascii=False))
    if phase == "kickoff" and root is not None:
        path = adaptive.local(root, "sources/delivery_brief.json")
        if path.is_file():
            brief = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(brief, dict):
                raise ValueError("交付约定须为对象")
            if synthesis.enabled(brief):
                updated["kickoff_questions"] = brief["questions"]
                if "question_understanding" in brief:
                    updated["kickoff_understanding"] = brief["question_understanding"]
                if brief.get("editorial_review"):
                    updated["kickoff_editorial_review"] = True
    if phase == "outline" and root is not None:
        brief_path = root / "sources/delivery_brief.json"
        if brief_path.is_file():
            brief = json.loads(brief_path.read_text(encoding="utf-8"))
            if not isinstance(brief, dict):
                raise ValueError("交付约定须为对象")
            frozen = synthesis.plan(brief, state)
            if frozen:
                updated["outline_synthesis"] = frozen
            updated["outline_research_policy"] = adaptive.policy(brief)
            if "review_policy" in brief:
                updated["outline_review_policy"] = independent_review.policy(brief)
            if "evidence_policy" in brief:
                updated["outline_evidence_policy"] = independent_review.evidence_policy(brief)
            if "semantic_review" in brief:
                updated["outline_semantic_review"] = independent_review.semantic_policy(brief)
            if "discovery_review" in brief:
                updated["outline_discovery_review"] = discovery.policy(brief)
            if "cross_source_review" in brief:
                updated["outline_cross_source_review"] = source_comparison.policy(brief)
            if "analysis_plan" in brief:
                if brief["analysis_plan"] != {}:
                    validate_plan(synthesis.resolved_analysis(brief))
                updated["outline_analysis_plan"] = brief["analysis_plan"]
            if "p0_questions" in brief:
                planned_questions(brief["p0_questions"])
                updated["outline_p0_questions"] = brief["p0_questions"]
        elif state.get("kickoff_questions"):
            raise ValueError("缺少已登记原题的 delivery_brief.json")
        term_check = terminology.check(root, [])
        for warning in term_check.warnings:
            print(f"术语待核：{warning}", file=sys.stderr)
        if term_check.errors:
            raise ValueError("分章前请核对术语表：" + "；".join(term_check.errors))
    if mode != "plan" and phase == policy["stop_after"]:
        if root is None:
            return state, "qc_required"
        action, receipt = acceptance(root)
        if action != "accepted":
            return state, action
        if state.get("outline_p0_questions"):
            brief = json.loads((root / "sources/delivery_brief.json").read_text(encoding="utf-8"))
            if not planned_questions(state["outline_p0_questions"]) <= planned_questions(brief.get("p0_questions")):
                return state, "qc_failed"
        updated["delivery_digest"] = receipt["delivery_digest"]
        updated["delivery_status"] = action
        updated["completeness_debt"] = _debt_summary(receipt, root / "data/qc_debt.json")
    # Archive browsing is a separate, explicit operation. Drop old v3.0 pointers on resume.
    updated.pop("memory", None)
    if needs_confirmation:
        updated["confirmation_count"] += 1
    if phase not in updated["completed_phases"]:
        updated["completed_phases"].append(phase)
    # 遥测：记录完成阶段的墙钟耗时（含确认等待）；旧状态缺起点时跳过
    started = updated.get("phase_started_at")
    if started:
        try:
            duration = (datetime.now(timezone.utc) - datetime.fromisoformat(started)).total_seconds()
            durations = updated.setdefault("telemetry", {}).setdefault("phase_durations", {})
            durations[phase] = round(durations.get(phase, 0) + duration, 1)
        except ValueError:
            pass
    updated["phase_status"] = "completed"
    updated["updated_at"] = now_iso()
    if phase == policy["stop_after"]:
        updated["workflow_status"] = "planned" if mode == "plan" else "completed"
        return updated, "stop"
    phases = config["phases"]
    index = phases.index(phase)
    if index + 1 >= len(phases):
        updated["workflow_status"] = "completed"
        return updated, "stop"
    updated["phase"] = phases[index + 1]
    updated["phase_status"] = "in_progress"
    updated["phase_started_at"] = now_iso()
    return updated, "advanced"


def can_retry_source(state: dict[str, Any], config: dict[str, Any], source: str) -> bool:
    budgets = config["budgets"]
    per_source = int(budgets["per_source_retries"])
    total = int(budgets["total_external_failures"])
    return (
        int(state.get("source_failures", {}).get(source, 0)) < per_source
        and len(state.get("external_failures", [])) < total
    )


def record_external_failure(
    state: dict[str, Any],
    config: dict[str, Any],
    source: str,
    reason: str,
    alternative_url: str = "",
) -> tuple[dict[str, Any], str]:
    updated = json.loads(json.dumps(state, ensure_ascii=False))
    counts = updated.setdefault("source_failures", {})
    counts[source] = int(counts.get(source, 0)) + 1
    event = {
        "source": source,
        "reason": reason,
        "alternative_url": alternative_url,
        "phase": updated.get("phase"),
        "at": now_iso(),
    }
    updated.setdefault("external_failures", []).append(event)
    updated["updated_at"] = now_iso()
    if can_retry_source(updated, config, source):
        return updated, "retry_allowed"
    gap = dict(event)
    gap["disposition"] = "retry_budget_exhausted"
    updated.setdefault("research_gaps", []).append(gap)
    return updated, "record_gap_and_continue"


def state_path(root: Path) -> Path:
    return root.resolve() / STATE_REL


def _debt_summary(data: dict, path: Path) -> dict:
    summary = data.get("summary") or {}
    return {
        "warnings": int(summary.get("warnings", 0)),
        "errors": int(summary.get("errors", 0)),
        "by_category": summary.get("by_category") or {},
        "core_passed": bool(data.get("core_passed")),
        "source": str(path),
        "at": now_iso(),
    }


def record_usage(state: dict, phase: str, kind: str, *, tokens: int | None = None,
                 tool_calls: int | None = None, new_evidence: int | None = None) -> dict:
    """Host-reported cumulative counters, separately for initial and follow-up work."""
    if phase not in load_config()["phases"] or kind not in ("initial", "followup"):
        raise ValueError("无效的研究阶段或用量分类")
    supplied = {"tokens": tokens, "tool_calls": tool_calls, "new_evidence": new_evidence}
    if all(value is None for value in supplied.values()):
        raise ValueError("至少提供一项累计用量")
    updated = json.loads(json.dumps(state, ensure_ascii=False))
    usage = updated.setdefault("telemetry", {}).setdefault("usage", {})
    counters = usage.setdefault(phase, {}).setdefault(kind, dict.fromkeys(supplied))
    for key, value in supplied.items():
        if value is not None:
            if type(value) is not int or value < 0:
                raise ValueError(f"{key} 必须为非负整数")
            counters[key] = value
    updated["updated_at"] = now_iso()
    return updated


def write_time_breakdown(root: Path, state: dict[str, Any]) -> None:
    """把阶段/章节耗时写为 data/time_breakdown.json（advisory 遥测，best-effort）。

    墙钟口径（含确认等待与中断挂起），供长任务的时长分布分析；写失败不影响状态机。
    """
    try:
        durations = (state.get("telemetry", {}) or {}).get("phase_durations", {}) or {}
        phases = [{"phase": name, "seconds": seconds} for name, seconds in durations.items()]
        chapters = []
        for chapter_id, item in (state.get("chapter_progress", {}) or {}).items():
            if not isinstance(item, dict):
                continue
            started = item.get("started_at")
            if not started:
                continue
            end = item.get("completed_at") or now_iso()
            try:
                seconds = (datetime.fromisoformat(end) - datetime.fromisoformat(started)).total_seconds()
            except ValueError:
                continue
            chapters.append({
                "chapter_id": chapter_id,
                "status": item.get("status"),
                "attempts": item.get("attempts", 0),
                "seconds": round(seconds, 1),
                "completed": bool(item.get("completed_at")),
            })
        manifest = {
            "generated_at": now_iso(),
            "mode": state.get("mode"),
            "workflow_status": state.get("workflow_status"),
            "phases": phases,
            "usage": (state.get("telemetry") or {}).get("usage", {}),
            "chapters": chapters,
            "note": "墙钟时长含确认等待与中断挂起；仅作遥测，不构成质量评价",
        }
        out = root / "data" / "time_breakdown.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def load_state(root: Path) -> dict[str, Any]:
    state = json.loads(state_path(root).read_text(encoding="utf-8"))
    if state.get("workflow_status") == "completed":
        if not state.get("delivery_digest"):
            state["delivery_status"] = "legacy_unverified"
            return state
        action, record = acceptance(root)
        if action == "accepted" and record["delivery_digest"] != state["delivery_digest"]:
            action = "qc_stale"
        state["delivery_status"] = action
        if action != "accepted":
            state.update(workflow_status="running", phase="deliver", phase_status="in_progress",
                         phase_started_at=now_iso(), completeness_debt=None)
            state["completed_phases"] = [p for p in state["completed_phases"] if p != "deliver"]
            state.pop("delivery_digest", None)
    return state


def save_state(root: Path, state: dict[str, Any]) -> None:
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = state_path(root)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        temp_name = handle.name
    os.replace(temp_name, destination)


def _print_state(state: dict[str, Any], action: str = "") -> None:
    progress = state.get("chapter_progress", {})
    chapter_counts: dict[str, int] = {}
    for item in progress.values():
        status = str(item.get("status", "pending"))
        chapter_counts[status] = chapter_counts.get(status, 0) + 1
    payload = {
        "action": action,
        "mode": state.get("mode"),
        "phase": state.get("phase"),
        "phase_status": state.get("phase_status"),
        "workflow_status": state.get("workflow_status"),
        "confirmation_count": state.get("confirmation_count"),
        "completed_phases": state.get("completed_phases"),
        "research_gap_count": len(state.get("research_gaps", [])),
        "chapter_counts": chapter_counts,
        "next_incomplete_chapter": next_incomplete_chapter(state),
        "research_revisions": len(state.get("research_revisions", [])),
        "completeness_debt": state.get("completeness_debt"),
        "delivery_status": state.get("delivery_status"),
        "usage": (state.get("telemetry") or {}).get("usage", {}),
    }
    if "next_probe" in state:
        payload["next_probe"] = state["next_probe"]
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description="统一研究模式状态机")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--root", required=True)
    init.add_argument("--mode", choices=("regular", "plan", "execution"), required=True)
    init.add_argument("--force", action="store_true")
    advance = sub.add_parser("advance")
    advance.add_argument("--root", required=True)
    advance.add_argument("--confirmed", action="store_true")
    status = sub.add_parser("status")
    status.add_argument("--root", required=True)
    failure = sub.add_parser("record-failure")
    failure.add_argument("--root", required=True)
    failure.add_argument("--source", required=True)
    failure.add_argument("--reason", required=True)
    failure.add_argument("--alternative-url", default="")
    revision = sub.add_parser("replan", help="保留必答题与证据标准，重开受新发现影响的章节")
    revision.add_argument("--root", required=True)
    revision.add_argument("--chapter", action="append", required=True)
    revision.add_argument("--reason", required=True)
    revision.add_argument("--change", required=True)
    register = sub.add_parser("register-chapters")
    register.add_argument("--root", required=True)
    register.add_argument("--chapter", action="append", required=True)
    chapter = sub.add_parser("chapter")
    chapter.add_argument("--root", required=True)
    chapter.add_argument("--chapter", required=True)
    chapter.add_argument("--status", choices=("pending", "in_progress", "completed", "failed"), required=True)
    next_chapter = sub.add_parser("next-chapter")
    next_chapter.add_argument("--root", required=True)
    usage = sub.add_parser("record-usage")
    usage.add_argument("--root", required=True)
    usage.add_argument("--phase", required=True)
    usage.add_argument("--kind", choices=("initial", "followup"), required=True)
    usage.add_argument("--tokens", type=int)
    usage.add_argument("--tool-calls", type=int)
    usage.add_argument("--new-evidence", type=int)
    record_debt = sub.add_parser("record-debt")
    record_debt.add_argument("--root", required=True)
    record_debt.add_argument(
        "--from", dest="from_path", default=None,
        help="qc_debt.json 路径；默认 <root>/data/qc_debt.json",
    )
    args = parser.parse_args()
    try:
        config = load_config(Path(args.config).resolve())
        root = Path(args.root).resolve()
        if args.command == "init":
            path = state_path(root)
            if path.exists() and not args.force:
                print(f"✗ 状态文件已存在：{path}", file=sys.stderr)
                return 2
            state = initial_state(args.mode, config)
            save_state(root, state)
            write_time_breakdown(root, state)
            _print_state(state, "initialized")
            return 0
        state = load_state(root)
        if args.command == "status":
            if state.get("outline_research_policy") == "adaptive" and state.get("workflow_status") == "running":
                budget = adaptive.local(root, "sources/budget.json")
                if budget.is_file():
                    if __package__:
                        from .inquiry import allocate
                    else:
                        from inquiry import allocate
                    state["next_probe"] = allocate(json.loads(budget.read_text(encoding="utf-8")))
            _print_state(state, "status")
            return 0
        if args.command == "next-chapter":
            _print_state(state, "next_chapter")
            return 0
        if args.command == "replan":
            ids = list(state.get("chapter_progress", {}))
            if len(set(args.chapter)) != len(args.chapter):
                raise ValueError("不能重复指定章节")
            marked = register_chapters(state, ids + [cid for cid in args.chapter if cid not in ids])
            brief = json.loads(adaptive.local(root, "sources/delivery_brief.json").read_text(encoding="utf-8"))
            updated = adaptive.replan(marked, brief, args.chapter, args.reason, args.change,
                                      now_iso(), config["budgets"]["max_chapter_attempts"])
            action = "research_reopened"
        elif args.command == "register-chapters":
            updated = register_chapters(state, args.chapter)
            action = "chapters_registered"
        elif args.command == "chapter":
            if args.status == "completed":
                drafts = list((root / "report").glob(f"_draft_{args.chapter}_*.md"))
                if not any(draft.with_suffix(".meta.json").exists() for draft in drafts):
                    raise ValueError(
                        f"章节 {args.chapter} 缺少配对的 .md 与 .meta.json，不能标记 completed"
                    )
            max_attempts = int(config.get("budgets", {}).get("max_chapter_attempts", 0)) or None
            updated = update_chapter_status(
                state, args.chapter, args.status, max_attempts=max_attempts
            )
            action = f"chapter_{args.status}"
        elif args.command == "advance":
            updated, action = advance_state(state, config, confirmed=args.confirmed, root=root)
        elif args.command == "record-usage":
            updated = record_usage(state, args.phase, args.kind, tokens=args.tokens,
                                   tool_calls=args.tool_calls, new_evidence=args.new_evidence)
            action = "usage_recorded"
        elif args.command == "record-debt":
            from_path = (
                Path(args.from_path).resolve() if args.from_path
                else root / "data" / "qc_debt.json"
            )
            data = json.loads(from_path.read_text(encoding="utf-8"))
            updated = json.loads(json.dumps(state, ensure_ascii=False))
            updated["completeness_debt"] = _debt_summary(data, from_path)
            updated["updated_at"] = now_iso()
            action = "debt_recorded"
        else:
            updated, action = record_external_failure(
                state, config, args.source, args.reason, args.alternative_url
            )
        if updated is not state:
            save_state(root, updated)
            write_time_breakdown(root, updated)
        _print_state(updated, action)
        if action == "needs_confirmation":
            return 3
        if action in {"chapters_not_registered", "chapters_incomplete"}:
            return 4
        if action in {"qc_required", "qc_failed", "qc_stale"}:
            return 5
        return 0
    except (OSError, json.JSONDecodeError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"✗ workflow 状态处理失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
