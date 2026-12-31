# research-agent 使用指南

[返回项目首页](../README.md) · [公开样稿](../examples/helpdesk/README.md) · [完整交付约定](../references/report_delivery.md)

## 4.2 新课题

先读[原题与终稿复核](../references/synthesis.md)。直接提出研究问题即可，主笔负责将它们映射到章节和图表。想复盘既有研究，可运行 `uv run python tools/inquiry.py --root projects/my-topic`。旧稿不需要重新组装。已登记竞争性假设时，增加 `--background "机构名"` 可以查看移除该机构材料后哪些判断需要重新审视。

## 自主研究

[自主研究](../references/adaptive.md)说明如何在新证据出现时重开一章、按预算选取最有用的下一步，以及在交付前复核关键推断。已有课题无需迁移。[三组盲评](../references/blind_trial.md)提供单独的研究效果评估办法。

## 安装与排障

先完成[快速开始](../README.md#快速开始)。命令均在仓库根目录执行。只想体验报告时，下载样稿即可，无需安装浏览器驱动。

| 现象 | 建议 |
| --- | --- |
| 对话里找不到研究入口 | 打开完整仓库，确认工作区能读到 `CLAUDE.md` 和 `tools/`。Claude Code 入口在 [commands](../.claude/commands/deep-research.md)，Codex 可使用 [deep-research-work](../.codex/skills/deep-research-work/SKILL.md) 或 [deep-research](../.agents/skills/deep-research/SKILL.md)。 |
| 没有可用的搜索、命令或文件工具 | 检查宿主的模型和工具配置。仓库提供工作流与程序，不包含模型或联网服务。 |
| Python 版本或依赖不一致 | 运行 `uv python install 3.13`，再运行 `uv sync --locked --python 3.13`。 |
| Chromium 缺失或版本不匹配 | 在同一环境中运行 `uv run playwright install chromium`，再执行 `uv run python tools/check_env.py`。Linux 上可改用 `uv run playwright install --with-deps chromium`。 |
| macOS 出现 `MachPortRendezvousServer … Permission denied (1100)` | 当前进程无法注册浏览器通信服务。在允许浏览器启动的本机终端或 CI 环境运行浏览器验收。可先用 `--offline` 验证本地交付。仅重新下载 Chromium 通常无助于解决权限问题。 |
| HTML 在 GitHub 上只显示源码 | 点击文件页的 Download raw file，下载到本地后用浏览器打开。 |
| 导出单文件时提示依赖资源 | 将外部图片或 Mermaid 图转为项目 `images/` 中的静态图，保留标注，更新正文并重新渲染、验收。 |

## 怎样写第一条任务

给出用途、读者、时间范围和最担心的误判。对于影响投入或选型的研究，明确哪项新证据会改变行动。例子中的范围和时间请按需要调整。

```text
请比较两种客服自动化方案，供运营负责人决定下一季是否扩大试点。
优先使用最近一年的公开客户案例和产品文档，区分首次响应、一次解决、转人工和总工时。
把客户可核验数据与厂商自述分开。如果没有可比样本，请给试点验收方法，不做效果排名。
depth=标准 mode=regular
```

[工作流配置](../config/workflow_modes.yaml)定义启动、广泛调研、大纲、分章研究、组装编辑、交付六个阶段。支持委派的宿主可以分章研究，单个执行者也能按研究卡逐章完成。`mode=plan` 在大纲确认后结束，不交付全文。`mode=execution` 仍受外部权限和预算约束。

可选阅读：[研究卡](../templates/research_card.md) · [研究质量要求](../references/research_quality.md) · [竞争性解释和子问题](../references/analysis_review.md)。

## 中文术语怎么统一

按[中文术语约定](../references/terminology.md)填写本课题的 `data/glossary.md`。每个概念确定一个正文名称，分开记录同一原词的不同含义。旧报告可直接运行 `uv run python tools/terminology.py --root projects/my-topic` 查看疑似直译及所在行，文件内容不会改变。检查章节草稿时加 `--drafts`。

写作前可运行 `uv run python tools/terminology.py --root projects/my-topic --suggest 安全运营`，查看领域用词和待核问题。选词依据写入本课题，个人候选仅在显式加上 `--personal` 时读取。若问题要求解释机制或根因，按[分析约定](../references/analysis_review.md)登记 `focus`。[模拟案例](../examples/helpdesk/report/explanation.md)展示了结果明确、原因仍需核对时如何写建议。

## 中断后继续

先找到已有课题目录，用实际目录名替换 `my-topic`。第一条查看阶段和验收状态。第二条用于已登记章节的分章研究阶段。

```bash
uv run python tools/workflow_policy.py status --root projects/my-topic
uv run python tools/workflow_policy.py next-chapter --root projects/my-topic
```

在智能体对话中明确要求“继续 `projects/my-topic`，读取工作流状态，从未完成阶段继续，保留原稿和证据”。新建课题则使用新目录。不要对已有研究重新执行初始化。

## 更新报告样式

只改样式时可以沿用原有数据。在需要保留已验收版本时先复制课题到单独的本地目录。第一条在终稿旁重建 HTML，不会重新检索。对具备完整研究材料的课题，按原档位运行第二条进行验收。更新 HTML 或索引文件会使旧验收记录过期。

```bash
uv run python tools/render_html.py projects/my-topic/report/research_report.md
uv run python tools/qc.py --root projects/my-topic --depth 标准 --strict
uv run python tools/export_report.py projects/my-topic deliverables/my-topic.html
```

项目版使用相对路径，发送时需保留相邻的 `images/`。第三条导出的副本将引用的 PNG、JPEG、GIF 和 WebP 嵌入 HTML，适合单独转发。打开原始网站仍需联网。检查原始长截图和链接是否适合目标读者。

## 编辑后如何核对结论

在仓库根目录运行离线演示，无需创建课题。演示使用模拟的工时记录，展示检查工具如何发现增减方向写反、样本范围扩大和指标替换。

```bash
uv run python tools/independent_review.py --demo
```

复核自己的报告时，将 `my-topic` 换成实际课题目录名。下面三条命令均为只读检查，分别在相应阶段使用。

| 阶段 | 命令 | 核对内容 |
| --- | --- | --- |
| 启动及大纲 | `uv run python tools/independent_review.py --root projects/my-topic --understanding` | 对照原话、研究者的理解和分章问题，确认对象、范围和指标一致。 |
| 组装及编辑 | `uv run python tools/independent_review.py --root projects/my-topic --editorial` | 对照原题、组装稿和现稿，确认开头直接回答问题，理由和限制清楚。 |
| 交付前 | `uv run python tools/independent_review.py --root projects/my-topic --scan` | 核对引用摘录与报告中的数字、方向和对象。加上 `--decision D1` 可只检查指定判断。 |

工具只提示需要核实的内容。按[逐题复核说明](../references/synthesis.md)和[原文复核说明](../references/independent_review.md)回看材料，再决定补证据、修改结论或保留原文。

## 交付前看什么

- 先核对 `report/research_report.md` 中的判断、限制和改判条件。正文修改应从 Markdown 和对应证据开始，再生成 HTML。
- `data/claim_ledger.json` 保留组装阶段的事实记录。严格检查核对数字、引用、实体和部分措辞变化。需要引入新判断时回到研究阶段补证，重新组装。
- `data/quality_scorecard.json` 反映证据覆盖、反向检索和来源定位情况。`data/qc_debt.json` 记录错误和警告。自动检查不能判断所有引文是否支持结论。
- 终检遇到失效链接、论文题名不匹配或时效性警告时，请核实关键原文，并在交付说明中记录仍未解决的限制。离线使用 `--skip-links` 时应披露未检查外链。
- 阶段推进返回退出码 3 表示等待确认，4 表示章节未完成或未登记，5 表示需要处理交付验收状态。详见[验收流程](../references/report_delivery.md)。

## 管理本地研究

日常新课题默认不读取其他项目。需要回顾时，下面的命令会主动扫描本地 `projects/`，生成 `projects/research-index.html`。打开页面可按课题、结论或段落检索。索引包含项目内容，分享前单独检查。

```bash
uv run python tools/research_index.py
```

已安装 Node.js 20 或更新版本时，还可以在终端中查询。

```bash
node tools/search_research.cjs 客服 工时 --kind paragraph --limit 3
node tools/search_research.cjs 试点 --kind claim --quality pass --brief
```

持续跟踪仅在手动刷新时比较本地档案。先按当前问题独立检索，再核实历史原文的适用范围、日期和版本。详见[专题跟踪](../references/research_memory.md)和[同题对照](../references/benchmark.md)。

## 两份报告怎样对读

按[多题对照评阅](../references/field_trial.md)准备计划和两份通过验收的报告。`prepare` 生成对读页、空白评阅表和顺序文件。`score` 在复核稿件和摘录后生成分组结果。评阅人参与过写作时选择作者自评。保留本轮结果，另建副本处理退步。

## 开发与验证

| 命令 | 用途 |
| --- | --- |
| `uv run python tools/check_env.py --offline` | 实测本地 HTML、统计图和关系图导出。见[本地工具](../references/local_tools.md) |
| `uv run python tools/check_env.py --skip-smoke` | 静态检查依赖与 Chromium 安装位置 |
| `uv run python -m tests core` | 无需启动浏览器的测试 |
| `uv run python -m tests browser` | 真实浏览器、图表、报告交互与窄屏验收 |
| `uv run python -m tests` | 完整测试 |
| `uv run python -m tests.test_public_demo --out deliverables/screenshots` | 重新截取公开示例的首页、引用弹窗和深色章节 |

问题反馈请附操作系统、宿主、Python 版本、失败命令和去除敏感信息的报错。请勿上传私人课题、密钥、原始日志或内部网页截图。

## 维护者发布正式版

普通合并只更新主分支。[正式版下载页](https://github.com/brightbear2026/research-agent/releases/latest)由新建的稳定版标签触发更新。

1. 在同一个 PR 中更新 `pyproject.toml`、`package.json`、`SKILL.md` 和 `uv.lock`。在 `CHANGELOG.md` 最上方加上形如 `## X.Y.Z · YYYY-MM-DD` 的标题及更新说明，使用实际版本号和日期。
2. 合并并确认测试通过后，为已合入 `main` 的目标提交创建并推送 `vX.Y.Z` 标签。分支和预发布标签（如 `vX.Y.Z-beta.1`）不会发布正式版。
3. [CI](../.github/workflows/ci.yml) 重新测试并检查版本及更新说明。成功后从标签对应的 Git 提交生成 ZIP 与 SHA256 校验文件，创建 GitHub Release。发布步骤不覆盖已有版本。核对 Latest 指向的版本和附件。

下载 ZIP 与同名的 `.sha256` 文件后，可在下载目录运行 `shasum -a 256 -c research-agent-X.Y.Z.zip.sha256`，将 X.Y.Z 换成实际版本号。
