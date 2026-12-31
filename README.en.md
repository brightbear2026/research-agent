# research-agent

**Create illustrated research reports with traceable sources in Claude Code, Codex or Hermes.**

Describe your topic, audience and intended use. Your agent searches for material, cross-checks evidence and prepares charts for industry research, company comparisons and technical assessments. You get a **shareable HTML report** and an **editable Markdown version**.

[Latest release](https://github.com/brightbear2026/research-agent/releases/latest) · [Download HTML sample](examples/helpdesk/report/research_report.html?raw=true) · [Read Markdown online](examples/helpdesk/report/research_report.md) · [Quick start](#quick-start) · [中文](README.md)

[![Report overview with chapter navigation, a summary, key metrics and supporting evidence](docs/images/report.png)](examples/helpdesk/report/research_report.html?raw=true)

*These screenshots show public Chinese-language samples built from simulated data. Download the HTML file and open it in your browser. No installation is required to read it.*

## Research reports

- **Start with the findings.** The summary addresses each question, defines the metrics and explains what the evidence leaves unresolved.
- **Explore the report.** Jump to a chapter or figure, open a citation in place or expand a chart’s data table. The reader supports dark mode, mobile screens and printing.
- **Review the evidence.** Researchers check for repeated sources and seek counterexamples. The [evidence matrix](examples/helpdesk/evidence/evidence_matrix.csv), source list and open questions are available for review.

## Charts and diagrams

**Quantitative analysis.** Waterfalls break down the change in a total. Flow diagrams trace quantities across stages. Trend and comparison charts use consistent measures. Each figure leads with its finding.

[![Dark-mode chapter with a waterfall chart showing how each activity changes total staff hours](docs/images/chapter.png)](examples/helpdesk/report/research_report.md)

**System architecture.** Separate layers show component responsibilities. Line styles distinguish configuration from operational data. A sequence diagram follows a request across the same systems.

[![Architecture diagram with separate control and data planes for a maintenance dispatch system](docs/images/architecture.png)](examples/service-delivery/report/research_report.html?raw=true)

**Causal analysis.** Distinct lines show links supported by a controlled comparison, observed associations and hypotheses that still need testing.

[![Causal diagram distinguishing supported, observed and hypothetical links](docs/images/causal.png)](examples/service-delivery/report/research_report.md)

[Flow](docs/images/flow.png) · [Supply chain](docs/images/supply.png) · [Sequence](docs/images/sequence-focus.png) · [Decision tree](docs/images/decision.png) · [Download the technical report](examples/service-delivery/report/research_report.html?raw=true) · [Editable diagrams](references/local_tools.md)

## Quick start

Install [uv](https://docs.astral.sh/uv/) and Python 3.13 or later. Unzip the release or clone the repository. Run these commands at the project root.

```bash
uv sync --locked
uv run python tools/check_env.py --offline
```

Open the whole project in an agent with web search, file access and command execution. Enter your research request in the agent chat.

| Tool | Start a study |
| --- | --- |
| Claude Code | Prefix your request with `/deep-research`. |
| Codex / ChatGPT Work | Use `$deep-research-work` in a workspace that supports project skills. |
| Hermes | Load [SKILL.md](SKILL.md) from the project root and enter your request. |

```text
Compare permission management across major AI agent platforms for an enterprise CTO.
Use official documentation and public deployments. Include an architecture diagram,
a feature comparison and recommendations for choosing a platform.
```

Open `projects/<topic>/report/research_report.html` to read the report. Edit `research_report.md` in the same folder. For live browser captures, run `uv run playwright install chromium` followed by `uv run python tools/check_env.py`.

## Further reading

[User guide in Chinese](docs/guide.md) · [Research planning](references/adaptive.md) · [Question review](references/synthesis.md) · [Terminology](references/terminology.md) · [Visuals](references/report_visuals.md) · [Source review](references/independent_review.md)

Each study has its own directory. Git ignores `projects/` and `deliverables/` by default. Check what you can share before sending material to external models or search services. Verify important conclusions against the original sources.

[Release notes](CHANGELOG.md) · [Send feedback](https://github.com/brightbear2026/research-agent/issues/new?template=report-feedback.md) · [MIT license](LICENSE)
