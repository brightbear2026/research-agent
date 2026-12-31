# research-agent

**Research reports with a visible trail from the decision to the source.**

[中文](README.md) · [Latest release](https://github.com/brightbear2026/research-agent/releases/latest) · [Read the sample](examples/helpdesk/report/research_report.md) · [Download the interactive report](examples/helpdesk/report/research_report.html?raw=true) · [CI](https://github.com/brightbear2026/research-agent/actions/workflows/ci.yml)

**What's new in 4.2.0** — If dispatch is six minutes faster, how much sooner is equipment back in service? Dispatch time alone cannot answer that question. Researchers check their interpretation before searching, map every question to the outline and compare the opening answers with the original request. Reviewers check what the evidence supports and explain what remains unknown. Earlier studies retain their original checks. [Workflow examples](references/synthesis.md)

**Try it with your model.** Give it the [simulated account review](examples/account-review/question.md) using only the four supplied records. Does it address both the proposed minimum 10% turnover next year and the allocation of 120 executive hours per quarter? [Share a redacted example](https://github.com/brightbear2026/research-agent/issues/new?template=report-feedback.md) if it misses a question, substitutes a metric or produces an unclear chart.

New projects include a [source review](references/independent_review.md) before delivery. Reviewers check priority answers against the original material, record alternative explanations and specify what would change the decision. The review form lists each figure and clause separately. Use `uv run python tools/independent_review.py --root projects/my-topic --scan` to see which figures and dates are missing from cited excerpts. Try `uv run python tools/independent_review.py --demo` offline. The same figure can refer to hours saved or staff reductions. For new projects, reviewers check flagged statements against their selected passages, then link decisions to observations and explain what the evidence cannot establish. The review flags changes to named organizations and checks for switches between totals and per-unit averages. These rules flag common discrepancies and leave the final interpretation to a reviewer. Analysis passages distinguish facts, attributed statements, interpretations and untested hypotheses. Solo authors disclose self-review. Automated checks flag some changes to meaning during editing.

Open this repository in Claude Code, Codex or Hermes. Your agent finds sources, compares explanations and writes the report. The Python tools assemble chapters, check citations and generate Markdown, interactive HTML and an evidence matrix. The default report language is Chinese.

## Try the reader without installing anything

If an AI support system closes 72% of tickets automatically, how much staff time does it save? In this [simulated example](examples/helpdesk/README.md), 90 tickets reopen. Rework and quality checks reduce the saving to 10%. The data cannot tell us how many people need to cover the busiest shift.

[![Report showing three metrics with different denominators](docs/images/report.png)](examples/helpdesk/report/research_report.md)

Open the [HTML file](examples/helpdesk/report/research_report.html) on GitHub, click **Download raw file**, then open the saved file in a browser. Click the superscript `2` next to the 10% row to check [the original timesheet](examples/helpdesk/data/hours.csv). Press Escape to return to the same paragraph.

[![An inline citation opens the source without leaving the report](docs/images/citation.png)](examples/helpdesk/data/hours.csv)

**Read by figure.** The HTML outline links to a flow diagram of reopened tickets, a waterfall chart of hours saved and spent, and a decision tree for changing shifts. Enlarge a figure, inspect its source table or follow the citation. [Authoring guide](references/report_visuals.md) also covers bar charts and annual trends.

[![Flow chart showing 90 reopened tickets joining 280 direct handoffs](docs/images/flow.png)](examples/helpdesk/report/research_report.html?raw=true)

<details>
<summary>View the waterfall chart and the staffing decision tree</summary>

[![Chapter two in dark mode with a breakdown of the 10-hour saving](docs/images/chapter.png)](examples/helpdesk/report/research_report.md)

[![Checks required before trying a new staffing schedule](docs/images/decision.png)](examples/helpdesk/report/research_report.html?raw=true)

</details>

[Can the evening shift spare one person?](examples/helpdesk/report/explanation.md) The [interactive example](examples/helpdesk/report/explanation.html?raw=true) uses the same simulated data. It follows the work from automatic closure through reopening and review, then shows which missing records could change the scheduling decision.

## Does faster dispatch reduce downtime?

In a [simulated maintenance case](examples/service-delivery/report/research_report.md), dispatch takes six fewer minutes. The [offline HTML report](examples/service-delivery/report/research_report.html?raw=true) maps suppliers and system boundaries, then traces seven messages across five roles. Step through the sequence to see why a ticket can be accepted while a part is unavailable. The final diagram distinguishes controlled comparisons, observed associations and untested explanations.

<details>
<summary>View the inventory response at step four</summary>

[![The highlighted response says the part is unavailable](docs/images/sequence-focus.png)](examples/service-delivery/report/research_report.html?raw=true)

</details>

## Four of five reports clear 90%. Why wait?

In the simulated pilot, one report repeats the service desk figure, one excludes open tickets and one covers the previous month. The two remaining records give 92% and 86%. The team needs to reconcile the recovery timestamps before expanding the pilot.

Reports show the table, decision and sensitivity interval without requiring interaction. The [offline teaching example](examples/source-check/report/research_report.html?raw=true) opts into an additional slider using YAML `threshold_lab: true` for readers who request a what-if exercise. [Read the example](examples/source-check/report/research_report.md) · [Inspect the records](examples/source-check/records) · [Set a decision rule](references/source_comparison.md)

<details>
<summary>See the source comparison and interactive threshold</summary>

[![The two comparable readings, 86% and 92%, fall on opposite sides of the 90% threshold](docs/images/threshold.png)](examples/source-check/report/research_report.html?raw=true)

</details>

## Can six engineers cover 35 sites next month?

Last month the team visited 24 sites. The log omits travel time and spare hours. At four, five or six sites per engineer, the team would need nine, seven or six people respectively. [The simulated report](examples/field-service/report/research_report.md) separates those assumptions from the observed workload and explains how to check them.

[Offline HTML with chart](examples/field-service/report/research_report.html?raw=true) · [Handling incomplete evidence](references/discovery.md)

Try `uv run python tools/discovery.py --root examples/field-service` for an offline, read-only check. For chapter drafts, add `--drafts`. The research agent follows up using its own available sources.

## Run a research project

You need Git, [uv](https://docs.astral.sh/uv/), Python 3.13+ and an agent with web search, file access and command execution. Your agent supplies the model and search services. Their usage limits and charges apply.

```bash
git clone https://github.com/brightbear2026/research-agent.git
cd research-agent
uv sync --locked
uv run python tools/check_env.py --offline
uv run python tools/export_diagrams.py --root examples/service-delivery deliverables/demo-figures
```

The demo exports four editable draw.io pages, D2 source files and a citation index to a new directory. Add `--render` for SVG and PNG with a local D2 installation. See [local tools](references/local_tools.md) for shared diagram definitions and searching saved sources.

For web screenshots, custom HTML diagram captures and interactive browser tests, also run

```bash
uv run playwright install chromium
uv run python tools/check_env.py
```

Open the **whole repository** and use one of the following prompts in the agent chat.

| Host | Example |
| --- | --- |
| Claude Code | `/deep-research How should a support team measure AI-assisted labor savings? Compare closure, rework and total hours. mode=regular` |
| Codex / ChatGPT Work with workspace skills | `Use $deep-research-work to assess how support teams should measure AI-assisted labor savings. mode=regular` |
| Hermes or another compatible host | Load [SKILL.md](SKILL.md) from the repository root. Keep the accompanying tools, templates and references. |

Use `mode=plan` for a preliminary survey and outline, `mode=regular` for three review checkpoints or `mode=execution` for continuous work subject to host permissions. Choose `depth=快速`, `depth=标准` (default) or `depth=深度` for stronger verification. New studies follow [adaptive research](references/adaptive.md). The lead model may revisit the plan while preserving the original decision, scope and evidence requirements. See the [simulated account review](examples/account-review/report.html?raw=true) and [three-way evaluation protocol](references/blind_trial.md).

Reports are written to `projects/<topic>/report/research_report.html` and `research_report.md`. Inspect `data/citations.csv`, `evidence/evidence_matrix.csv`, `evidence/research_gaps.md` and `data/qc_debt.json` before using a conclusion. Automated checks cover evidence links and editing drift. A reviewer still needs to evaluate interpretation, recency and sample quality.

To distribute a single file, replace `my-topic` with your project folder. Convert remote images and Mermaid diagrams to local static images first.

```bash
uv run python tools/export_report.py projects/my-topic deliverables/my-topic.html
```

Research starts independently by default. Local report indexing and topic tracking are opt-in. Git ignores research projects, exported reports and local watches. Review sensitive data before sharing or passing it to external services.

Chinese reports keep familiar English terms such as `token` for model usage and billing. For Chinese reports, use the [project glossary](references/terminology.md) to agree on terms by meaning. Run `uv run python tools/terminology.py --root projects/my-topic` for a read-only check. Add `--drafts` to review chapters before assembly.

Before drafting, try `uv run python tools/terminology.py --root projects/my-topic --suggest "AI 智能体" --suggest 安全运营`. Five domains offer 37 suggestions. Only `--personal` with `--suggest` reads a local `glossary.local.md`. The project glossary takes precedence. Editorial hints are advisory and never rewrite reports.

For questions about mechanisms or root causes, register a [focus in the outline](references/analysis_review.md). A timeline or a vendor statement alone cannot justify choosing a cause. Authors must show the records, alternatives and a way to test their account. Reviewers still check the underlying sources.

## Check what the reader actually asked

Before research, record the original questions and your interpretation in the project brief. Keep the requested population, outcome and period separate from easier questions. For instance, a cache hit rate alone cannot establish a change in response time. The [worked example](references/synthesis.md) shows how to map each question to its chapter evidence. Run the first command before research and after outlining, and the second after assembly and editing.

```bash
uv run python tools/independent_review.py --root projects/my-topic --understanding
uv run python tools/independent_review.py --root projects/my-topic --editorial
```

## Compare real reports

[Paired review](references/field_trial.md) presents the same decision from two accepted reports in a randomized order. Reviewers quote both passages and compare subject expertise, reasoning, Chinese readability and usefulness for the decision. The evidence audit separates original sources from archived excerpts. The result page groups edited passages, reconstructed samples, historical pairs and independent runs separately. Use `uv run python tools/field_trial.py --help` for the two steps. Keep plans, keys, reviews and outputs under `deliverables/`.

## Checks and troubleshooting

Use `uv run python -m tests core` for non-browser tests or `uv run python -m tests` for the full suite. On Linux, use `uv run playwright install --with-deps chromium` if system libraries are missing. If a restricted macOS session rejects Chromium with error 1100, run `uv run python -m tests browser` from a terminal that permits browser startup or use CI.

[Guide in Chinese](docs/guide.md) · [Release notes](CHANGELOG.md) · [Issues](https://github.com/brightbear2026/research-agent/issues) · [MIT License](LICENSE)
