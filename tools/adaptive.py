"""Shared controls for new, adaptive studies. Never infer a model's capabilities from its name."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from datetime import datetime

if __package__:
    from . import analysis_review, discovery, synthesis
    from .research_quality import planned_questions
else:
    import analysis_review
    import discovery
    import synthesis
    from research_quality import planned_questions


def policy(brief, state=None):
    mode = brief.get("research_policy", "classic")
    if mode not in ("adaptive", "classic"):
        raise ValueError("research_policy 仅支持 adaptive 或 classic")
    if (state or {}).get("outline_research_policy", mode) != mode:
        raise ValueError("不能在大纲确认后改变研究策略")
    if mode == "adaptive":
        if (not discovery.policy(brief, state) or brief.get("cross_source_review") is not True
                or brief.get("evidence_policy") != "per_claim"
                or brief.get("review_policy") not in ("standard", "always")):
            raise ValueError("自主研究需保留逐条、语义、跨来源与缺口复核")
        planned_questions(brief.get("p0_questions"))
        if not isinstance(brief.get("challenges", []), list):
            raise ValueError("challenges 应为待核判断数组")
    return mode


def local(root: Path, name):
    path = root / name
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"只能读取本课题文件：{path.name}")
    return path


def state_at(root):
    path = local(root, ".research-workflow.json")
    state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(state, dict):
        raise ValueError("工作流状态须为对象")
    return state


def revision_digest(state):
    history = state.get("research_revisions")
    return analysis_review.digest(history) if history else None


def draft_digest(root):
    """Bind the actual research inputs to assembly, independently of chapter status."""
    report = root / "report"
    paths = sorted(report.glob("_draft_ch*.md"))
    if not paths:
        raise ValueError("缺少研究草稿")
    paths += [p.with_suffix(".meta.json") for p in paths]
    if (report / "_synthesis.md").exists():
        paths.append(report / "_synthesis.md")
    result = {}
    for path in paths:
        result[path.name] = hashlib.sha256(local(root, path.relative_to(root)).read_bytes()).hexdigest()
    return analysis_review.digest(result)


def binding(root, brief, chapters, state=None):
    if state is None:
        state = state_at(root)
    if synthesis.plan(brief, state):
        questions = {f"{ch['chapter_id']}/{q['question_id']}": q for ch in chapters
                     for q in ch.get("research_questions", []) if q.get("priority") == "P0"}
        synthesis.check_wording(brief, questions)
    if policy(brief, state) == "classic":
        return None
    progress = state.get("chapter_progress", {})
    if state.get("outline_research_policy") and not progress:
        raise ValueError("请先登记研究章节")
    if progress and (set(progress) != {c["chapter_id"] for c in chapters}
                     or any(item["status"] != "completed" for item in progress.values())):
        raise ValueError("草稿与登记的已完成章节不符，请先完成受影响的研究")
    if state.get("outline_p0_questions", brief["p0_questions"]) != brief["p0_questions"]:
        raise ValueError("必答题有变化，请通过 replan 登记")
    return {"revision": revision_digest(state), "drafts": draft_digest(root),
            "brief": analysis_review.digest(brief)}


def replan(state, brief, chapters, reason, change, now, max_attempts):
    """Reopen only affected chapters. Preserve earlier commitments and cumulative limits."""
    if (state.get("workflow_status") != "running" or state.get("mode") == "plan"
            or state["phase"] not in ("research", "assemble", "deliver")
            or state.get("outline_research_policy") != "adaptive" or policy(brief, state) != "adaptive"):
        raise ValueError("只能调整已确认大纲且尚未交付的自主研究")
    if not chapters or len(set(chapters)) != len(chapters) or any(
            cid not in state["chapter_progress"] for cid in chapters):
        raise ValueError("请指定受影响的章节，每章只登记一次")
    if not reason.strip() or not change.strip() or reason.strip() == change.strip():
        raise ValueError("请分别说明触发证据与调整内容")
    old = state["outline_p0_questions"]
    new = brief["p0_questions"]
    before, after = planned_questions(old), planned_questions(new)
    if not before <= after or any(cid not in chapters for cid, _ in after - before):
        raise ValueError("保留原必答题，新增必答题须指向本次重开的章节")
    old_plan = state.get("outline_analysis_plan", {})
    plan = brief.get("analysis_plan", {})
    frozen = synthesis.plan(brief, state, extending=True)
    if plan != {}:
        analysis_review.validate_plan(synthesis.resolved_analysis(brief))
    for did, problem in old_plan.items():
        updated = plan.get(did, {})
        if any(problem.get(k) != updated.get(k) for k in ("question", "decision_rule", "focus", "intent", "outcome", "background_organizations", "original")):
            raise ValueError(f"{did} 不可改写决策问题、门槛或分析口径，请另立课题")
        for field in ("subquestions", "hypotheses"):
            if any(updated.get(field, {}).get(k) != v for k, v in problem.get(field, {}).items()):
                raise ValueError(f"{did} 须保留原解释和子问题的验证记录，可追加新解释")
    result = deepcopy(state)
    if frozen:
        result["outline_synthesis"] = frozen
    progress = result["chapter_progress"]
    for cid in chapters:
        row = progress[cid]
        if max_attempts and max(row["attempts"], row.get("revisions", 0)) >= max_attempts:
            raise ValueError(f"{cid} 已达到补研上限，保留资料缺口")
        row.update(status="pending", revisions=row.get("revisions", 0) + 1, updated_at=now)
        row.pop("completed_at", None)
    result.setdefault("research_revisions", []).append({
        "at": now, "from": state["phase"], "reason": reason, "change": change, "chapters": chapters,
        "previous_plan": deepcopy(old_plan), "previous_questions": deepcopy(old),
    })
    if state.get("phase_started_at"):
        elapsed = (datetime.fromisoformat(now) - datetime.fromisoformat(state["phase_started_at"])).total_seconds()
        durations = result.setdefault("telemetry", {}).setdefault("phase_durations", {})
        durations[state["phase"]] = round(durations.get(state["phase"], 0) + max(0, elapsed), 1)
    result.update(phase="research", phase_status="in_progress", phase_started_at=now,
                  outline_analysis_plan=deepcopy(plan), outline_p0_questions=deepcopy(new), updated_at=now, completeness_debt=None)
    result["completed_phases"] = [p for p in result["completed_phases"] if p not in ("research", "assemble", "deliver")]
    result.pop("delivery_digest", None)
    result.pop("delivery_status", None)
    return result
