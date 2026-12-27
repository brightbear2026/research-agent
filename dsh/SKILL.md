---
name: deep-research
description: "在 DSH 中执行有证据支撑的深度研究：按六阶段流程检索、交叉核验并交付带引用、图表、截图和证据矩阵的研究报告或决策简报。用户提出需要系统调研、行业/公司/技术/政策分析或正式研究报告的课题时使用。"
---

# Deep Research · DSH 技能入口

本技能由 DSH 插件 `dsh-research-agent` 提供。`<skill_resources>` 里的 Base directory 就是完整 research-agent 工具集（下称 `<skill-dir>`），包含 `tools/`、`templates/`、`references/`、`CLAUDE.md`、`.claude/`、`pyproject.toml`、`uv.lock` 等，不需要再克隆仓库。**不要在 `<skill-dir>` 里写文件。**

## 1. 准备工作目录

当前工作区为 `<cwd>`。用 DSH 的 shell 工具执行：

- 若 `<cwd>` 本身就是 research-agent 仓库（存在 `tools/scaffold.py` 与 `uv.lock`），令 `<work>` = `<cwd>`，不需要复制。
- 否则把工具集复制到 `<cwd>/.research-agent/`，令 `<work>` = `<cwd>/.research-agent`：

macOS / Linux（bash）：

```bash
mkdir -p .research-agent && cp -R "<skill-dir>/." .research-agent/
```

Windows（PowerShell）：

```powershell
robocopy "<skill-dir>" ".research-agent" /E /NFL /NDL /NJH /NJS
```

已有 `.research-agent/` 且含 `tools/scaffold.py` 与 `uv.lock` 时直接复用；先检查版本，不要覆盖用户已有改动。

## 2. 安装依赖（每个工作目录一次）

在 `<work>` 下依次运行：

```bash
uv sync --locked
uv run playwright install chromium
uv run python tools/check_env.py
```

若 `uv` 不存在或组件安装失败：说明具体缺项和受影响的步骤，并按 https://docs.astral.sh/uv/ 给出安装方向；不要假称已经跑过。`check_env.py` 失败时按 `docs/guide.md` 的「安装与排障」处理。

## 3. 按共享规则执行

在 `<work>` 中读取并严格遵循：

- `CLAUDE.md`（研究约定、红线、交付契约）
- `references/report_visuals.md`（用图表说明数量差异、交付关系、系统边界、消息顺序、原因与行动条件。图题和源标签紧邻原表，保留核算依据）
- `references/terminology.md`（按本课题语境核对专业术语，使用 `data/glossary.md` 统一摘要、正文和图表）
- `references/report_delivery.md`
- `.claude/commands/deep-research.md`（六阶段流程、确认点、各阶段产物）

这些文件里的相对路径都以 `<work>` 为根；课题写入 `<work>/projects/<slug>/`，不要复用其他课题输出。初始范围、模式（`regular` / `plan` / `execution`）和深度（`快速` / `标准` / `深度`）按用户要求或文件中的默认值执行。

### DSH 宿主映射

| 共享规则里的写法 | DSH 中的用法 |
| --- | --- |
| `Agent` 子代理 | `subagent` / `subagent_fork`（按章派发 `researcher`；可并行） |
| `TaskCreate` / `TaskUpdate` | `todo_write` |
| `AskUserQuestion` | `ask_user_question`（仅 `regular` / `plan` 的确认点） |
| `WebSearch` / `WebFetch` | `web_search` / `web_fetch` |
| 读写文件、执行命令 | `read` / `write` / `edit` / `bash`（Windows 用 `pwsh`） |

宿主没有子代理能力时，按单执行者模式逐章执行同一研究卡，契约见 `<work>/.codex/skills/deep-research-work/SKILL.md`；不要把章节压缩成摘要。无人值守时沿用启动约定；需要人工确认的模式保存进度等待确认。缺少联网、执行或文件权限时说明受影响的活动和产物。

决策需要解释运行过程或追查根因时，在对应 D 项登记 `focus` 为 `mechanism` 或 `root_cause`。研究卡分派起始条件、过程和结果，综合时为观察标注 `stage`、`method`，另写 `verification`。按 `references/analysis_review.md` 核实能区分不同解释的过程记录或对照观察。只有时间先后或单方自述时保留未决，说明缺口和验证方法。

组装前运行 `uv run python tools/terminology.py --root projects/<slug> --drafts`，按原文复核不同译法。优先修正草稿和对应元数据，保留引文、代码与产品原名。

选词可在分章前加 `--suggest 安全运营` 代替 `--drafts`，按 `references/terminology.md` 选择合适的领域。仅当用户明确要求时加 `--personal`。

专业读者更熟悉英文时保留原词，模型用量和计费写 `token`。新课题保留 `review_policy`、`evidence_policy` 和 `semantic_review`，观察填写 `kind`。核实语义提示，填写 `decisions` 的推理依据与边界。标准、深度档和登记分析问题的快速档逐项核对 `support`，在编辑后按 `references/independent_review.md` 复核必答题，交付时注明独立评审或自审。

保留 `cross_source_review`，按 `references/source_comparison.md` 检查转载、分歧和关键来源。有数值验收标准时在大纲登记 `decision_rule`，综合时填写 `measure` 或 `context_only`。可比读数跨越门槛时保留未决。

新课题保留 `discovery_review`。分章后按 `references/discovery.md` 运行 `uv run python tools/discovery.py --root <课题目录> --drafts`。核心问题没有实质答案时，即使原缺口清单优先级较低，也先换来源补查。交付前区分已知、推断、对标和建议，说明人手等限制及验证条件。

## 4. 交付前

按 `.claude/commands/deep-research.md` 的「阶段六 · 交付」跑完严格 QC（`uv run python tools/qc.py ... --strict`），向用户报告报告位置、`workflow_status` 与核心检查结果、advisory 债务和仍未验证的部分。最终报告在 `<work>/projects/<slug>/report/research_report.html`（以及 `.md`）。
