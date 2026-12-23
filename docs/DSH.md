# DeepSeek Harness（DSH）插件

`dsh-market` 分支把 research-agent 包装成一个 DSH 组合包（bundle）：注册 `deep-research` 技能，并随包携带完整的 research-agent 工具集。`main` 分支原有的 Claude Code、Codex、Hermes 入口和文件保持不动。

## 安装

- 插件市场：在 **插件** 页搜索 **Deep research agent**（包名 `dsh-research-agent`）安装。
- 从 GitHub 安装：`dsh plugin --profile <profile> add github:brightbear2026/research-agent`
- 从本地检出安装：`dsh plugin --profile <profile> add /path/to/research-agent`
- 本分支尚未合入 `main` 时，可安装分支版本：
  `dsh plugin --profile <profile> add github:brightbear2026/research-agent#dsh-market`

安装后 `deep-research` 会出现在技能目录里，所有工作区都能用，不必把 research-agent 仓库作为工作区打开。

## 使用

直接说要研究的问题即可，例如：

> 用 deep-research 研究：企业引入 AI 客服后，怎样判断是否节省了人工工时？面向运营负责人，depth=标准 mode=regular

技能会先把包内工具集复制到**当前工作区**的 `.research-agent/`（若当前工作区本身就是 research-agent 仓库则直接使用该仓库），之后该目录就是 `<work>`：

1. 在 `<work>` 安装锁定依赖：`uv sync --locked`、`uv run playwright install chromium`、`uv run python tools/check_env.py`；
2. 按 `<work>/CLAUDE.md`、`references/report_delivery.md`、`.claude/commands/deep-research.md` 执行六阶段流程（DSH 的提问、检索、子代理与确认点分别映射到 `ask_user_question`、`web_search`/`web_fetch`、`subagent`）；
3. 报告写到 `<work>/projects/<slug>/report/research_report.html`（以及 `.md`）。

## 需要什么

- DSH 0.3.0-rc.4 或更新版本（`engines.dsh: ^0.3.0-rc.4`）；
- `uv`、Python 3.13+，以及 Playwright Chromium（由 `uv sync --locked` / `uv run playwright install chromium` 准备）；
- 联网——由 DSH 的搜索/抓取工具提供检索，首次安装依赖和浏览器也需要网络；
- DSH 中的文件读写与命令执行权限。

`dsh plugin add` 只安装本插件（纯 Node ESM，无运行时依赖）；Python 环境、浏览器等由技能在 `<work>` 中按上面的命令准备，不是安装插件时自动完成的。

## 它是什么，不是什么

- 只新增一个技能（`deep-research`），不添加工具、命令、面板或设置；停用插件即移除该技能。
- 它不修改主仓库原有入口；已安装插件也不会改动你的工作区，除非你按技能提示开始一个研究课题（会把工具集复制到 `<work>/.research-agent/`，并把课题产物写入 `<work>/projects/`）。
- 技能自带的模型提示仍要求人工复核证据与结论；自动化 QC 是过程与格式检查，不代表事实正确性。

## 这次为 DSH 包装新增了什么

- `package.json`：`dsh.bundle` manifest、`engines.dsh`、展示与打包元数据；包名 `dsh-research-agent`（npm 上的 `research-agent` 已被占用）。
- `cordis.patch.yml` / `index.mjs`：向 `ctx.skills` 注册 `deep-research` 技能，`resourceBase` 指向包根。
- `dsh/SKILL.md`：安装态技能入口，负责把工具集复制到工作区并映射宿主工具。
- `locale/`、`icon.svg`、`assets/`、`docs/DETAIL*.md`、`docs/preview.svg`、`screenshots.json`：插件管理器和市场的展示资源。

验证状态见分支的提交说明与 PR；Windows 仅提供 PowerShell 命令，未在 Windows 上实测。
