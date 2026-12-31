---
name: deep-research
description: "Use when user requests systematic deep research on a topic. Six-phase pipeline (kickoff → survey → outline → chapter research → assembly and editing → delivery) producing Markdown+HTML dual-format reports with evidence matrices. Enforces no-fabrication red lines, source tiering, claim-ledger audits, workflow modes, and real screenshots. Hermes entry point for research-agent."
version: 4.2.0
author: Hermes Agent (ported from brightbear2026/research-agent)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [research, deep-research, report, evidence, multi-agent]
    related_skills: []
---

# Research Agent for Hermes

> **Platform note**: This `SKILL.md` is a Hermes-platform port of the research-agent project.
> Claude Code uses `.claude/commands/deep-research.md`. Codex uses `.codex/skills/deep-research-work/SKILL.md` or `.agents/skills/deep-research/SKILL.md`.
> This file adapts the workflow for Hermes-specific tooling (`delegate_task`, `hermes chat -t file`, `clarify`).
> For shared workflow rules, follow `CLAUDE.md`, `.claude/commands/deep-research.md` and `references/report_delivery.md`. See [release notes](CHANGELOG.md) for changes in 4.2.0.

Six-phase deep research pipeline that produces Markdown + HTML dual-format reports with evidence matrices, claim-ledger audits, and workflow state machine. Choose methods per question. The bundled source rubric defaults to technology and industry. Enforces strict no-fabrication red lines, source tiering (A/B/C/D), cross-verification, claim-ledger drift detection, and real Playwright screenshots.

研究质量协议：分章前读取 `references/research_quality.md`，将研究卡问题、实际检索结果及原文位置写入章节元数据。最终 QC 自动生成 `data/quality_scorecard.json`；按核心缺口补研并遵守既有预算，不把记录覆盖率当成事实正确率。

## Research lead

Read `references/adaptive.md` and `references/synthesis.md` at kickoff. Preserve `questions` before advancing, bind the exact priority questions in `p0_question_text` and `question_map` at outline time, and review `originals` and `decision_checks` for every new report, including quick studies. Prioritize questions that could change the decision. Reopen affected chapters via `tools/workflow_policy.py replan` on new evidence. For adaptive studies run `tools/inquiry.py --root projects/<slug> --drafts` before synthesis. Check rival explanations, assumptions, cross-chapter source reuse and remaining resources. Resolve `challenges` in the review before delivery. Preserve the original decision and evidentiary requirements.

## When to Use

- User requests systematic, broad, deep, verifiable research on a topic
- User wants a structured report (not a quick answer)
- Research requires source citation, evidence matrices, cross-verification

Don't use for: quick factual lookups, single-question answers, or research that doesn't need formal citation.

## Prerequisites

This skill's tools require `uv`. Before first use, verify:

```bash
cd <skill_dir> && uv sync --locked && uv run python tools/check_env.py --offline
```

For web screenshots, custom HTML-to-PNG exports or interactive browser tests, also run `uv run playwright install chromium` and verify browser startup.
```bash
cd <skill_dir> && uv run python tools/check_env.py
```

## Red Lines (absolute — read `CLAUDE.md` for the canonical, complete rules)

1. **NO FABRICATION**: papers, authors, quotes, data, URLs, screenshots, dates — never invent. If unconfirmable, write「暂未找到可靠公开来源」.
2. **Source tiering**: A (primary) / B (authoritative) / C (media) / D (low). Key conclusions need ≥2 independent sources, not relying solely on C/D.
3. **Facts vs Opinions**: use inline tags 【事实】【观点·姓名·机构·YYYY-MM-DD】【机构观点·机构·日期】【争议】【研究判断】【推测】.
4. **Real screenshots only**: Playwright captures via `tools/screenshot.py`. Failed captures get placeholder + index. No AI-generated/fabricated images.
5. **Tool-level isolation for editor**: report-editor runs in a file-only Hermes process (`-t file`) — physically incapable of web access.
6. **Claim-ledger drift detection**: editor cannot introduce new numbers/dates/entities/certainty-upgrades beyond the assembled report. QC `--claim-ledger` blocks violations.

## What's New in v2.2 (vs v2.1)

1. **Paper existence verification** (`tools/paper_enrich.py`): verifies `data/paper_list.csv` entries against Crossref/arXiv (optional Semantic Scholar), backfills canonical metadata, and distinguishes `not_found` (fabrication suspect OR unindexed Chinese paper/whitepaper — human review) from `network_error` (no suspicion). Results feed `qc.py` as advisory-only debt, never blocking.
2. **Typed search tasks** (explore/refute/pin): Phase 3 compiles per-chapter search task lists into `sources/stage3_search_tasks.yaml`; chapters register them in `.meta.json.search_tasks` with status backfill. Open refute tasks surface as scorecard findings — counter-searching becomes a tracked ledger, not good will.
3. **P0 claim priority** (optional): claims/chapter conclusions may declare `priority: P0`, committing to A/B-tier source backing; `qc.py` enforces it like the existing weak-tier rule. No hard citation quota — coverage is a process metric.
4. **Phase/chapter time telemetry**: `workflow_policy.py` records wall-clock durations to `data/time_breakdown.json` (includes confirmation waits; advisory only).
5. **Model tiering guidance**: Phase 2 survey subagents may use lighter models when the host supports per-subagent model selection; Phase 4 chapter research keeps the primary model.

## What's New in v2.1 (vs v2.0)

1. **Enhanced QC quality gates**: fact citation locality check (each 【事实】 must have same-paragraph [n] citation), banned phrase detection, ASCII box-drawing detection, English quote length limits, source independence verification via `source_identity.py`.
2. **Source identity module** (`tools/source_identity.py`): URL canonicalization (strips tracking params, normalizes www/DOI/arXiv versions) and source independence grouping (by org/domain, not just URL).
3. **Chapter progress tracking** (`workflow_policy.py register-chapters`): register chapters in Phase 4, track per-chapter status (pending/in_progress/completed/failed), resume from next incomplete chapter after interruption.
4. **Minimum body character thresholds**: 快速≥4000, 标准≥10000, 深度≥18000 non-whitespace characters (historical v2.1 behavior; superseded in v2.3).
5. **Scaffold path safety**: projects must be inside `projects/` directory, prevents path traversal.
6. **check_env.py**: verifies Python version, Playwright package, and Chromium binary consistency, then runs a minimal delivery (scaffold, HTML, real PNG export, chart) so an environment that cannot deliver fails here instead of mid-project (`--skip-smoke` to skip).
7. **Evidence independence**: chapter conclusions need ≥2 independent sources (by organization/domain), not just ≥2 source_ids that may be from the same org.
8. **Report depth parameter fixed**: merge.py now correctly propagates the depth parameter from the user-specified value.

## Workflow Modes (mode parameter)

| Mode | Param | In-flow confirmations | Execution scope | Use case |
|------|-------|----------------------|-----------------|----------|
| Regular | mode=regular | 3: kickoff, survey, outline | Complete all 6 phases | Want to calibrate scope, coverage, outline step by step |
| Plan | mode=plan | 1: after outline | Stops after outline, no report | Only need research plan, question tree, source strategy |
| Execution | mode=execution | 0 | Runs all 6 phases continuously | Goals and scope clear, minimize flow waits |

## Pipeline Overview

| Phase | Name | Checkpoint (mode-dependent) |
|-------|------|-----------------------------|
| 0 | Parse & init | No |
| 1 | Research kickoff | Yes (regular only) |
| 2 | Broad survey | Yes (regular) |
| 3 | Argument map & outline | Yes (regular/plan) |
| 4 | Chapter deep research | No |
| 5 | Deterministic assembly + editing | No |
| 6 | Delivery (screenshots, HTML, QC) | No |

## Phase 0: Parse & Initialize

1. Define the current decision, audience, scope, data cutoff and falsification criteria independently. Do not consult sibling projects, private watch lists or old kickoff briefs for new research.
2. Parse `depth` (default: 标准/standard) and `mode` (default: regular) from user args.
3. Project dir = `projects/<topic-slug>` (kebab-case). One slug per topic, never reuse.
4. Scaffold: `cd <skill_dir> && uv run python tools/scaffold.py projects/<slug>`
5. Initialize workflow state machine: `uv run python tools/workflow_policy.py init --root projects/<slug> --mode <mode>`
6. Check whether this harness exposes the `diagram-design` skill. If available, write the selected/saved profile to `projects/<slug>/.diagram-design` (otherwise `profile: default`). If unavailable, record a Mermaid fallback and continue without a new checkpoint.
   Use `references/optional_skills.md` to select capabilities only when relevant. No additional skill is required. Only use trusted, explicitly supplied script directories. Check a sample with `tools/skill_support.py` before relying on local add-ons. Preserve the built-in path on failure.
7. Create todo list with phases 1-6, mark phase 1 in_progress.

## Phase 1: Research Kickoff

Apply the “阶段一的需求澄清” section of `CLAUDE.md` before expanding the topic into research questions. Use the selected mode's interview policy. Put the resulting brief at the top of the kickoff record.

For new studies, fill `question_understanding` in `sources/delivery_brief.json` alongside the verbatim questions. Follow `references/synthesis.md`. State your interpretation, the reader’s purpose, the main intent, ambiguous terms, essential phrases and one nearby question that would miss the point. Identify any assumed scope or horizon to the reader. Run `uv run python tools/independent_review.py --root projects/<slug> --understanding` before research and at outline review. Reuse the existing confirmation schedule.

Write output to `sources/stage1_kickoff.md`:
1. Topic definition & boundaries.
2. **Concept decomposition & disambiguation (critical, cannot skip)**.
3. **Glossary**. Follow `references/terminology.md` and fill the six-column table in `data/glossary.md` before chapter research. Preserve `glossary_required` in the delivery brief. Prefer terms familiar to the intended readers. Retain widely used English when clearer, including lowercase token for model usage and pricing. Explain terms briefly when needed. Keep authentication terms distinct. Use a separate row for each sense. Every researcher reads the project glossary and proposes additions to the lead writer. Keep quotes, code and product names intact.

   For relevant topics, use `uv run python tools/terminology.py --root projects/<slug> --suggest 安全运营` before delegating. Select matching domains from `references/terminology.md`. Confirm each sense against the source and current usage. Use `--personal` only at the user's request. Treat style hints as editorial advice, preserving uncertainty, product names and quotations.
4. Develop research questions that can change the decision. Select the method and chapter count accordingly.
5. Chinese+English keyword matrix.
6. Search strategy, expected source types, research risks.

→ Call `uv run python tools/workflow_policy.py advance --root projects/<slug>`. If returns `needs_confirmation` (exit 3), use `clarify` tool. After user confirms, `advance --confirmed`.

## Phase 2: Broad Survey

Collect current sources and record an initial judgment and contrary evidence. Ignore legacy `sources/prior_research.md`. Only for an explicit continuation or archive request, follow `references/research_memory.md` within the requested scope. Recheck dates, product versions, population and measurement definitions. A changed question requires a new baseline. See `references/benchmark.md` for post-delivery comparisons.

Read the Phase 2 source dimensions from the canonical `.claude/commands/deep-research.md` before running the survey, then write the resulting lists to `sources/stage2_survey.md`. Do not maintain a separate fixed dimension list here; this keeps Hermes aligned when the canonical workflow adds source types such as broker/investment-bank research.

→ Call `advance`. Confirm if `needs_confirmation`.

## Phase 3: Argument Map & Formal Outline

1. Produce `sources/stage3_argument_map.yaml`.
2. Produce `sources/stage3_outline.md` (three-level outline). For decisions with plausible alternative explanations, register `analysis_plan` before leaving this phase. Follow `references/analysis_review.md` to describe the observations that would distinguish them. For complex causal decisions, register `subquestions` and map each one to the chapters that can test it.

   When a decision hinges on how or why something happened, register `focus` as `mechanism` or `root_cause` under the relevant decision. Assign stages to chapters. Record each observation's `stage` and `method`, and a separate `verification` plan per decision. Follow `references/analysis_review.md`. Leave the decision unresolved if there is only chronology or testimony. Verify the underlying records and rival explanations before drawing conclusions.
3. Map each must-answer question from the kickoff brief to its chapter. Before advancing, set `p0_questions` in `sources/delivery_brief.json` to a mapping such as `{"ch01":["Q1"]}`. Follow `references/research_quality.md` for chapter P0 answers, evidence gaps and role notes. Carry its acceptance criteria into the research card. In plan mode, resolve outstanding choices at outline confirmation and apply corrections before stopping. Each chapter lists: reader question, one-line conclusion, role, dependencies, delivery format, evidence needed.
4. Compile typed search tasks per chapter into `sources/stage3_search_tasks.yaml`: `explore` (chapter exploration) / `refute` (counter-evidence & limitations) / `pin` (must-cite primary source — trace back to the original paper introducing the method/dataset/metric, not secondhand retellings). Each task carries `task_id / focus / expected evidence`; Phase 4 registers them into chapter `search_tasks`.
5. Read `references/report_visuals.md` and `references/local_tools.md`. Use `tools/read_source.py` to locate passages in saved sources and verify the original context. When several views describe the same relations, the lead can maintain `data/visual_model.json` inside the study and assign cited view IDs. For editable figures, run `tools/export_diagrams.py` against the finished report. Plan a visual for each material comparison, change, flow or decision where evidence permits. Put the cited figure caption and source table together in the chapter draft. Preserve both in editing. Use a single overview in the synthesis if it clarifies the decision. Never force unlike metrics onto one scale. Native figures require no image files or manifest entries.
   Check `pdf_coverage` for potentially missed pages even when excerpts match. When comparable counts exist, compute a fixed-mix rate or bounds for missing outcomes using `data/rate_checks.json` and `tools/rate_checks.py` after citation numbering. Register the displayed values and check the source counts. Do not infer counts from rounded percentages.
   For delivery chains, control versus execution, ordered messages, or causal claims use the native relationship tables in that guide. Keep shared nodes consistent across diagrams. Mark observational associations and hypotheses explicitly.
   Plan Diagram Design only when a relationship, architecture, flow, timeline, quadrant, or competitive landscape is materially clearer than prose/table. Usually cap at two per chapter and record `fig_id`, visual type, size, detail, profile, source IDs, and supported claim IDs.

→ Call `advance`. If returns `stop` (plan mode), stop here.

Keep `cross_source_review` enabled for new projects. Look for evidence against each explanation. Where a numerical standard exists, register `decision_rule` now, following `references/source_comparison.md`. In Phase 5, attach `measure` or `context_only` to each factual observation for that rule. Leave split or unconfirmed results unresolved. Explain contrary evidence in `counterevidence` if selecting a contested explanation.

## Phase 4: Chapter Deep Research (delegate researcher subagents)

1. Register chapters: `uv run python tools/workflow_policy.py register-chapters --root projects/<slug> --chapter ch01 --chapter ch02 ...`
2. For each chapter, write a research card (based on `templates/research_card.md`) and dispatch it with the Phase 3 typed search tasks (explore/refute/pin) for the researcher to register in `.meta.json.search_tasks`.
   Reserve all screenshot and generated-diagram `fig_id` values globally before parallel dispatch.
3. **Dispatch researcher subagent via `delegate_task`**. Load the canonical `.claude/agents/researcher.md` as context; `references/researcher_brief.md` is only a pointer and must not be used as the prompt by itself.
4. Before dispatch: `workflow_policy.py chapter --root projects/<slug> --chapter <chNN> --status in_progress`
5. After completion: `workflow_policy.py chapter --root projects/<slug> --chapter <chNN> --status completed`
6. If interrupted: `workflow_policy.py next-chapter --root projects/<slug>` resumes from first incomplete chapter.
7. Independent chapters can run in parallel (`delegate_task(tasks=[...])`).
8. Each researcher outputs `report/_draft_<chNN>_<slug>.md` + `.meta.json` (schema v2).

**IMPORTANT — subagent timeout mitigation**: `delegate_task` has a ~600s timeout. For web-heavy research, split large chapters or have the orchestrator write chapters directly when sufficient Phase 2 data exists. Monitor batch completion and re-dispatch or self-complete timed-out chapters.

→ Call `advance`.

## Phase 5: Deterministic Assembly + Editor

Keep `editorial_review` enabled for new projects. After merging and again after editing, run `uv run python tools/independent_review.py --root projects/<slug> --editorial`. Check each reader question in isolation. In the existing review form identify the visible reasoning and, when requested, implications alongside the answer and limits. Explain an unchanged passage or a retained flagged expression. Follow `references/independent_review.md`. No rewrite quota applies.

Keep `discovery_review` enabled for new projects. Before assembly run `uv run python tools/discovery.py --root <project> --drafts`. Read `references/discovery.md`. Follow up on P0 gaps even if a separate list ranked them lower. Check conflicting figures and staffing assumptions. Change source type and log the actual search route. If access is limited, state the constraint. Use `decision_response` to compare actions and specify what would change the choice. Keep inferences, peer practice, and hypothetical estimates separate from verified facts.

Read `references/report_delivery.md` and complete the cross-chapter synthesis before freezing claims. For registered analysis questions, prepare `data/analysis_review.json` and insert the corresponding marker on its own line in the synthesis. Retain unresolved alternatives when evidence cannot distinguish them. For registered subquestions, bind observations through `addresses` and record the mechanism, alternative and test in `checks`. Lead with the primary decision and retain its evidence boundaries. Keep the entire generated analysis in order.

Run `uv run python tools/terminology.py --root projects/<slug> --drafts` and resolve conflicts before merging. Review translated roles, metrics, captions, tables and diagram text in context. Preserve distinct senses and record terminology choices in the project glossary. Strict QC checks the final report again.

### Step 1: Merge (generates claim ledger)
```bash
cd <skill_dir> && uv run python tools/merge.py projects/<slug> --require-meta --require-synthesis --depth <depth> --title "报告标题"
```
This deduplicates source tags, assigns global `[n]` citations, generates `data/citations.csv`, `data/chapter_meta.json`, `data/claim_ledger.json`, and `report/_assembled_report.md`.

### Step 2: Aggregate metadata (schema v2)
```bash
cd <skill_dir> && uv run python tools/aggregate_meta.py --root projects/<slug> --dry-run  # validate first
cd <skill_dir> && uv run python tools/aggregate_meta.py --root projects/<slug> --force    # then aggregate
cd <skill_dir> && uv run python tools/diagram_assets.py projects/<slug>/data/diagram_manifest.csv --root projects/<slug> --validate-only
```

### Step 3: Editor (TOOL-LEVEL ISOLATED — critical red line)

If the host exposes a trusted Chinese style guide such as `no-ai-style-writing`, pass relevant prose guidance only at this stage. Keep the editor file-only. The coordinator may run the optional advisory check in `references/optional_skills.md` after editing. Preserve source wording, terminology, numbers, limits and attribution.

```bash
hermes chat -q "<contents of .claude/agents/report-editor.md plus the project path>" -t file --yolo
```

`references/report_editor_brief.md` is only a pointer. Passing its six-line contents as the editor prompt is not sufficient.

Preserve `review_policy`, `evidence_policy` and `semantic_review`. Check `semantic_flags` against the selected source passages and document the basis and limits of each recommendation in `decisions`. Set `kind` on each observation. Complete `support` for individual figures and clauses in standard and deep projects and in quick projects with an analysis plan. After editing, follow `references/independent_review.md`. Run `uv run python tools/independent_review.py --root projects/<slug> --prepare`, review each priority answer against its sources and run again without `--prepare`. Follow up disputed findings before strict QC. Disclose self-review in the delivery note.

### Step 4: Post-edit QC (with claim-ledger audit)
```bash
cd <skill_dir> && uv run python tools/qc.py --root projects/<slug> \
  --report projects/<slug>/report/research_report.md \
  --citation-baseline projects/<slug>/report/_assembled_report.md \
  --claim-ledger projects/<slug>/data/claim_ledger.json \
  --skip-links --depth <depth>
```

→ Call `advance`.

## Phase 6: Delivery

1. **Screenshots** (with deadline control):
   ```bash
   cd <skill_dir> && uv run python tools/screenshot.py projects/<slug>/data/screenshot_manifest.csv --root projects/<slug> --deadline-seconds 600
   ```
2. **Diagram Design assets**: `uv run python tools/diagram_assets.py projects/<slug>/data/diagram_manifest.csv --root projects/<slug>`. These are explanatory assets compiled from verified public sources, never original evidence screenshots. An empty manifest is a safe no-op.
3. **Render HTML**: `uv run python tools/render_html.py projects/<slug>/report/research_report.md --root projects/<slug>`
4. **Evidence matrix**: `uv run python tools/evidence.py --root projects/<slug>`
5. **Paper verification** (advisory): `uv run python tools/paper_enrich.py --root projects/<slug> [--mail-to you@example.com]` verifies `data/paper_list.csv` existence via Crossref/arXiv (optional S2 with `S2_API_KEY`). `not_found` is a suspect flag, not proof of fabrication — unindexed Chinese papers/whitepapers land there; human review closes the debt.
6. **Final QC** (must pass with `--strict`):
   ```bash
   cd <skill_dir> && uv run python tools/qc.py --root projects/<slug> \
     --citation-baseline projects/<slug>/report/_assembled_report.md \
     --claim-ledger projects/<slug>/data/claim_ledger.json \
     --depth <depth> --strict
   ```

   For portable HTML, follow `references/report_delivery.md` after strict QC. Use `uv run python tools/export_report.py projects/<slug> deliverables/<slug>/report.html` to embed local images in a separate copy.

7. **Record advisory QC debt**: `uv run python tools/workflow_policy.py record-debt --root projects/<slug>`.
8. Write `projects/<slug>/README.md`, including the core QC result and advisory debt summary.
9. Run `advance` and verify `workflow_status=completed` before delivery. Exit code 5 requires resolving missing, failed or stale strict QC. See `references/report_delivery.md`. Copy verified outputs to the delivery folder.
10. Report to user: paths to MD + HTML + evidence matrix + screenshots/generated diagrams + QC results.

→ Report any outstanding advisory items and disclosed gaps.

## Delivery Path

Reports are delivered as a standalone folder. By default, deliver to the user's preferred documents directory (or as specified by the user); otherwise use the project directory:

```
<delivery-dir>/<报告名>/
├── <报告名>.html          (portable copy from export_report.py)
├── <报告名>.md            (Markdown source)
├── README.md             (overview & chapter index)
├── glossary.md           (terminology)
├── citations.csv         (numbered citations)
├── chapter_meta.json     (structured metadata)
├── claim_ledger.json     (claim drift audit baseline)
├── images/               (screenshots and figures, if any)
├── diagrams/             (auditable Diagram Design HTML sources, if any)
└── evidence/
    ├── summary.md
    ├── evidence_matrix.csv
    ├── controversy_matrix.csv
    └── research_gaps.md
```

## Inline Tags (Markdown and HTML shared)

- `【事实】` objective fact (needs source)
- `【观点·姓名·机构·YYYY-MM-DD】` person's opinion
- `【机构观点·机构·日期】` institutional position
- `【争议】` disagreement exists
- `【研究判断】` evidence-based comprehensive judgment
- `【推测】` hypothesis without sufficient evidence

## Source Tag Format (used in drafts, resolved by merge.py)

```
[[SRC|<type>|<author/org>|<title>|<publication/site>|<publish-date>|<url>|<access-date>|<tier A/B/C/D>]]
```

## Depth Settings

- **快速(quick)**: 3-5 chapters, ≥1 A/B source for key conclusions, screenshots as needed.
- **标准(standard)**: 5-8 chapters, ≥2 independent sources with A/B tier, capture the excerpt when the reader needs to inspect the original.
- **深度(deep)**: 6-10 chapters, standard + multi-round counter-verification per chapter + archived originals where useful.

Depth-based length is advisory. Explicit character bounds are checked against the delivery brief.

## Always Follow

- Never fabricate; if unconfirmable write「暂未找到可靠公开来源」.
- Every important fact has a source, every data point has a methodology note, every person's opinion has a primary source.
- Actively search for counter-arguments.
- Screenshots, links, citation closure, claim-ledger all verified by `qc.py` all-green.
- All "currently/as of/latest" must have explicit dates.
- No evidence-free platitudes. Banned phrases: 众所周知/毫无疑问/必将/彻底改变/颠覆一切/市场前景无限/具有重大意义.
- For relationships beyond the native layouts, prefer Diagram Design for useful structured explanatory visuals when its skill is available; otherwise use Mermaid. Never use ASCII box-drawing.
- Images inline at supporting arguments, not in appendix.

## Common Pitfalls

1. **Skipping concept disambiguation** — multi-concept topics need each concept defined independently + relationship analysis.

2. **Editor with web access** — the report-editor MUST run with `-t file` toolset.

3. **Concentrating screenshots at chapter end** — show essential excerpts near the claim. Link archived originals using report-relative paths, e.g. `[查看完整截图](../images/FIG-005.png)`.

4. **Using ASCII box diagrams** — use Diagram Design when available and worthwhile, otherwise Mermaid.

5. **Reusing old project dirs** — each topic gets its own slug directory.

6. **Treating prior conclusions as verified facts**. Reopen original material and record current evidence for each claim.

7. **Researcher subagent meta.json format mismatch** — `aggregate_meta.py` expects schema v2 objects. If aggregate fails, run `tools/migrate_chapter_meta.py`.

8. **Researcher subagent timeout** — split large chapters or self-complete when Phase 2 data is sufficient.

9. **Chromium startup** — run `uv run python tools/check_env.py` before browser-dependent steps. Install missing builds with `uv run playwright install chromium`. For permission failures, see the [troubleshooting guide](docs/guide.md#安装与排障).

10. **Workflow state machine** — always call `workflow_policy.py advance` after each phase. Use `register-chapters` in Phase 4. Exit code 3 = needs_confirmation; return `stop` = must halt.

11. **Claim-ledger drift** — after editing, QC `--claim-ledger` blocks delivery if editor introduced new facts.

12. **Depth mismatch** — use the same `--depth` value for assembly and QC. If the assembled report has the wrong depth, correct the merge command and repeat the downstream checks.

13. **Never bypass strict QC** — if Markdown tables or Mermaid blocks trigger readability errors, fix the detector or report structure and rerun `qc.py --strict`. A non-strict pass is diagnostic only and is never the final delivery gate.

## Verification Checklist

- [ ] Confirmation points match the state machine: regular confirms kickoff/survey/outline; plan confirms outline only; execution has no repository-defined confirmation.
- [ ] Phase 4: chapters registered via `register-chapters`, all drafts collected with `.md` + `.meta.json` pairs (schema v2)
- [ ] Phase 5: merge.py ran, aggregate_meta passed, editor ran with `-t file`, post-edit QC + claim-ledger audit passed
- [ ] Phase 6: screenshots captured, Diagram Design assets exported (or manifest empty), HTML rendered, evidence.py ran, `qc.py --strict --claim-ledger` passed, and `record-debt` completed.
- [ ] No `[[SRC` tags remain in final report
- [ ] No production-process text in reader text
- [ ] All inline images near supporting arguments
- [ ] Every external Diagram Design asset has source HTML, PNG, `figures.csv` entry, source IDs, supported claim IDs, and a nearby body reference; Mermaid is used only as fallback
- [ ] Workflow state machine reached `workflow_status=completed`
- [ ] Report delivered to `<delivery-dir>/<报告名>/`

## Paired review

For an explicit request to compare accepted reports, use `references/field_trial.md`. Keep questions and evidence comparable. Distinguish edits, archival reconstructions and reruns. Identify self-reviews, preserve regressions, and keep archived excerpts separate from original-source verification.
