# research-agent

**把一个研究问题做成一份能追到原文、经得起追问的报告。**

[English](README.en.md) · [下载正式版](https://github.com/brightbear2026/research-agent/releases/latest) · [在线读样稿](examples/helpdesk/report/research_report.md) · [下载 HTML 样稿](examples/helpdesk/report/research_report.html?raw=true) · [快速开始](#快速开始) · [使用指南](docs/guide.md) · [更新记录](CHANGELOG.md)

[![CI](https://github.com/brightbear2026/research-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/brightbear2026/research-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-286252)](LICENSE)

把这个仓库放进 **Claude Code、Codex 或 Hermes**，用一句话发起研究。你选定读者、问题和范围，智能体负责检索、交叉核对和写作，仓库里的工具负责整理引用、检查证据、生成 Markdown 和可交互的 HTML。

## 先看一个问题

**AI 客服自动关闭了 72% 的工单，排班能减少多少？**

在这组模拟数据里，720 张自动关闭的工单中，有 90 张重新进入了人工队列。算上返工和抽检，人工总工时只下降了 10%。能不能少排一个班，还得看最忙时段的等待时间。

[![模拟案例的报告首页，显示决策问题、排班判断，以及自动关单率、重开率、人工工时降幅的三种统计口径](docs/images/report.png)](examples/helpdesk/report/research_report.md)

**按图阅读。** 打开 HTML 目录，先从流向图看 90 张工单如何回到人工队列，再用瀑布图核对 44 人时的节省为何只剩 10 人时。最后沿决策图逐步判断是否具备调整排班的条件。每张图都能放大、查看原表和追溯出处。还支持同口径对比图和年度趋势图。[给自己的报告加图](references/report_visuals.md)

[![工单流向图，630 张七天内未重开，90 张重开和 280 张首次转人工组成 370 张人工工单](docs/images/flow.png)](examples/helpdesk/report/research_report.html?raw=true)

**用半分钟验证这个判断。** 下载 [HTML 文件](examples/helpdesk/report/research_report.html?raw=true)，在浏览器里打开，点击「10%」这一行的上标 `2`。你会看到工时表的出处。按 `Esc` 回到正文，再从目录跳到第二章，核对 100 人时是怎样变成 90 人时的。

[![点击正文上标后，同页显示人工工时对照表的来源和链接](docs/images/citation.png)](examples/helpdesk/data/hours.csv)

<details>
<summary>展开看工时瀑布图和排班决策图</summary>

[![第二章的工时瀑布图，首次人工处理节省 44 人时，扣除返工 30 人时和抽检 4 人时，净节省 10 人时](docs/images/chapter.png)](examples/helpdesk/report/research_report.md)

[![决策图，按分时记录、高峰负荷和等待时间逐步判断能否试调班次](docs/images/decision.png)](examples/helpdesk/report/research_report.html?raw=true)

</details>

以上截图均由 Chromium 打开这份样稿后截取。样例使用[两张可复算的模拟数据表](examples/helpdesk/README.md)，仅演示阅读与取证方式。另有[厂商比较样章](examples/vendor-comparison.html)、[分析图示例](examples/diagram-design/README.md)和[证据矩阵](examples/minimal/evidence/evidence_matrix.csv)可查看。

**再追问一步，晚班能少排一人吗？** 初次处理省下 44 人时，返工和抽检又花了 34 人时。工时表没有记录这些工作发生在哪个时段。[看分析过程](examples/helpdesk/report/explanation.md)或[下载 HTML](examples/helpdesk/report/explanation.html?raw=true)，检查两种解释分别需要什么证据。

## 派单快了，设备就能更早复机吗？

[在线读案例](examples/service-delivery/report/research_report.md) · [下载交互版 HTML](examples/service-delivery/report/research_report.html?raw=true) · [按同样格式制图](references/report_visuals.md)

模拟回放里，自动派单平均省了 6 分钟。沿产业链图看谁负责供货，沿架构图看哪个系统检查库存，再打开时序图点「逐条看」。第 4 步已知缺货，第 7 步终端却显示“已受理”。因果图标出了从派单提速到设备复机之间还缺什么证据。

<details>
<summary>查看第 4 步，备件库向派单服务返回“暂无现货”</summary>

[![高亮时序图中的第 4 条消息，以及这条消息涉及的两个角色](docs/images/sequence-focus.png)](examples/service-delivery/report/research_report.html?raw=true)

</details>

## 五份材料里有四份超过 90%，为什么还不能推广自动派单？

同一试点的五份模拟材料给出了 92%、92%、86%、96% 和 94%。第二份转载第一份，第四份只算已结单工单，第五份统计的是上个月。剩下的服务台和设备班组，对“复机时间”各有一套记录。

打开[离线 HTML](examples/source-check/report/research_report.html?raw=true)，把模拟门槛从 90% 拖到 86%，再调到 93%。两份记录从意见相反变为都达标，再变为都未达标。报告保留原门槛，提示下一步按工单号核实两个时间戳。

[在线读案例](examples/source-check/report/research_report.md) · [核对五份模拟原文](examples/source-check/records) · [给自己的研究设置决策门槛](references/source_comparison.md)

<details>
<summary>查看五份记录的对照表和门槛模拟</summary>

[![维修试点的 90% 门槛。五份记录中，一份同源、两份范围不同，剩下的 86% 和 92% 得出相反判断](docs/images/threshold.png)](examples/source-check/report/research_report.html?raw=true)

</details>

## 上月巡检了 24 个站点，下月能承诺 35 个吗？

6 名工程师上月完成了 24 个站点。月报没写路上花了多久，也没写还有多少空闲时间。按人均 4、5、6 个站点分别测算，至少需要 9、7、6 人。三种情况只有最后一种不用借调，接下来应核对哪些记录就很清楚了。

[读模拟案例](examples/field-service/report/research_report.md) · [下载带图表的 HTML](examples/field-service/report/research_report.html?raw=true) · [缺少数据时如何继续研究](references/discovery.md)

已准备好环境的读者可以用 `uv run python tools/discovery.py --root examples/field-service` 查看需要核实的假设。换成自己的课题目录也能只读检查，不修改历史报告。

## 快速开始

**只想试读？** 在 [HTML 样稿页](examples/helpdesk/report/research_report.html)点击 **Download raw file**，保存后用浏览器打开。试读无需安装依赖、登录模型或配置 API Key。GitHub 网页可能直接显示源码。

### 1. 准备环境

生成自己的报告需要 Git、[uv](https://docs.astral.sh/uv/)、Python 3.13 或更新版本，以及一个能检索网页、读写项目文件和执行命令的智能体。模型、联网搜索能力和相应费用由你使用的宿主提供。以下命令安装项目工具并检查截图能力。

```bash
git clone https://github.com/brightbear2026/research-agent.git
cd research-agent
uv sync --locked
uv run playwright install chromium
uv run python tools/check_env.py
```

Linux 缺少浏览器系统库时，可用 `uv run playwright install --with-deps chromium`。检查遇到问题时参阅[安装与排障](docs/guide.md#安装与排障)。

### 2. 用你的智能体打开整个仓库

选择一个入口，把下面的示例粘贴到**智能体对话框**。第一次建议先确认问题和范围。若希望只看研究计划，把示例里的 `mode=regular` 换成 `mode=plan`。

**Claude Code**

```text
/deep-research 企业引入 AI 客服后，怎样判断是否节省了人工工时？面向运营负责人，优先找公开试点数据，区分自动关单、返工和总工时。depth=标准 mode=regular
```

**Codex / 支持项目技能的 ChatGPT Work**

```text
使用 $deep-research-work 研究企业引入 AI 客服后，怎样判断是否节省了人工工时。面向运营负责人，优先找公开试点数据，区分自动关单、返工和总工时。depth=标准 mode=regular
```

**Hermes / 其他兼容 Agent Skills 的工具**

从仓库根目录加载 [SKILL.md](SKILL.md)，保留 `tools/`、`templates/` 和 `references/`。如果宿主没有显示快捷入口，可以直接输入以下指令。

```text
请阅读当前仓库的 SKILL.md 和 CLAUDE.md，按六阶段流程研究 AI 客服试点的工时节省如何验收。depth=标准 mode=regular
```

### 3. 选好节奏，找到报告

| 你想要什么 | 参数 | 工作流会在哪里停下 |
| --- | --- | --- |
| 先评估选题和资料是否充足 | `mode=plan` | 做完初步调研与大纲，确认后结束 |
| 随时校准研究方向 | `mode=regular` | 启动、广泛调研、大纲之后分别确认，默认模式 |
| 已有明确范围，希望连续执行 | `mode=execution` | 仓库流程不设确认点，宿主权限和网站访问限制仍生效 |

研究深度可选 `depth=快速`（3–5 章）、`depth=标准`（5–8 章，默认）或 `depth=深度`（6–10 章，增加反例检索和原文核验）。先用小课题估计时间和模型消耗。

每个课题写入独立的 `projects/<课题名>/`。完成后先打开 `report/research_report.html`。

| 你要做的事 | 打开课题目录中的文件 |
| --- | --- |
| 读结论、查看图表、点开文献 | `report/research_report.html` |
| 二次编辑、做版本比较 | `report/research_report.md` |
| 核对来源及正反证据 | `data/citations.csv`、`evidence/evidence_matrix.csv` |
| 看哪些问题没答完、哪些材料待复核 | `evidence/research_gaps.md`、`data/qc_debt.json` |

**需要转发单个文件？** 将 `my-topic` 换成真实课题目录名，在仓库根运行以下命令。导出时会嵌入正文图片和链接指向的长截图。若报告用到了在线图片或 Mermaid 脚本，请先按[分发说明](references/report_delivery.md)转为本地静态图。

```bash
uv run python tools/export_report.py projects/my-topic deliverables/my-topic.html
```

## 让各章说同一种专业语言

专业读者更熟悉英文时直接保留原词。例如“输入 2,000 个 token”“每百万 token 的费用”。身份认证场景中的 `access token` 可写“访问令牌”，接口字段 `access_token` 保留原样。分章前让主笔按语境记录到[课题术语表](references/terminology.md)，并注明依据。

在仓库根目录运行下列命令，把 `my-topic` 换成已创建的课题。第一条查看候选用语与调研问题，第二条检查已写好的章节。

```bash
uv run python tools/terminology.py --root projects/my-topic --suggest 安全运营 --suggest "AI 智能体"
uv run python tools/terminology.py --root projects/my-topic --drafts
```

内置 37 组候选表达，另可选择企业销售、半导体与算力、财务与经营。命令只读。编辑建议会标明所在行，方便核对“赋能”具体指什么操作，或“设计目标”是否被误写成实际效果。

## 编辑后如何核对结论

假设原始记录只写了一句话，“试点期间总工时减少 10%”。让报告改写这句话，数字都对，含义却可能变化。无需创建课题就能在本地试一次。

```bash
uv run python tools/independent_review.py --demo
```

| 报告写法 | 系统会怎样处理 |
| --- | --- |
| 工时下降 10% | 未触发规则，仍需确认时间和样本 |
| 高峰期可减少 10% 的人手 | 要求补充分时负荷、排班和服务水平记录，或收窄结论 |
| 工时增加 10% | 提示增减方向相反，要求修正 |
| 所有团队工时都减少 10% | 提醒核对试点覆盖了哪些团队，是否能推广到总体 |

同样的检查也适用于经营数据。如果把甲公司的续签率写到乙公司名下，系统会提示核对机构名称。如果总收入与客户数都增长 6%，每位客户的平均收入保持不变。直接把总收入增幅写成户均增幅，严格验收会要求修正。

在上面的排班案例中，能给出的建议是**先保留原排班，核对高峰期等待时间与工作量，再决定是否调整**。新课题会把综合判断和行动建议一起交给评审者，要求说明用了哪些观察、推理依据是什么、哪些决定还做不了。

新建的标准和深度课题会在交付前[逐题核对原文](references/independent_review.md)，说明另一种可能的解释，以及什么证据会改变建议。单人执行会明确标注自审。快速档登记了分析问题也要复核。旧课题无需补表。

例如一份模拟简报写着“合同额达到 17 亿美元，客户平均收入增长 30%”。留存原句只提到 `$1.7 billion`。工具能认出这两种金额写法一致，同时指出缺少 30% 的出处。主笔须补齐证据，或删去没有依据的增幅，在报告里交代缺口。读者还能在综合摘要里区分事实、来源自述、研究判断和待验证假设。

已有课题可以先做一次只读检查。指定 `--decision D1` 时只看这一项分析，省略它则扫描所有分析问题和已有答案的必答题。`semantic_flags` 列出需核对的分句、来源编号和具体原因。

```bash
uv run python tools/independent_review.py --root projects/my-topic --scan --decision D1
```

## 报告怎样经得起追问

| 评审时的问题 | 研究流程如何处理 |
| --- | --- |
| 同一个英文词，为什么各章译法不同？ | [按语境登记术语](references/terminology.md)，在组装和终稿阶段核对译法。专名与原始引文保留原样。 |
| 两个数字能直接比较吗？ | 记录统计对象、时间、单位和分母。把口径差异放在数字旁。 |
| 几篇文章是否都在转述同一条消息？ | 按原始生产者归组，区分独立证据、转载和相反材料。 |
| 怎样区分先后关系和根因？ | [核对过程证据](references/analysis_review.md)，列出其他解释、验证方法和改判条件。只有发生顺序或单方陈述时保留未决。 |
| 润色后有没有改错数字？ | 组装时冻结声明和引用，交付前核对终稿、HTML、图像与编号。 |

自动检查能发现漏引、缺图和部分表述漂移。原文是否支持因果判断、样本是否有代表性，仍需要人复核。交付前请查看待核清单，尤其是来源失效和文献匹配警告。

## 怎样知道改稿有没有进步

先把两稿放到同一问题下。例如“客服工时少了 10%，能不能少排一人？”读者需要知道晚高峰是否也省了时间。只把原句写短，仍然回答不了这个问题。

[用真实课题对照评阅](references/field_trial.md)可以隐藏两稿的版本名称，让评阅者逐题比较专业深度、分析能力、中文可读性和决策价值。事实单独核对。存档只摘了一句话时，工具会区分能从这句话核实什么、哪些内容还要回到原文。

准备好两份通过验收的报告和[评测计划](references/field_trial.md#1-登记计划)后，在仓库根目录运行以下命令。

```bash
uv run python tools/field_trial.py prepare --plan deliverables/trial-plan.json --out deliverables/trial/packet
```

打开 `trial-reader.html` 对读。评阅者填写评阅表后，按指南生成含原句、证据和退步项的结果页。工具不会替人打分。

## 数据与隐私

新课题默认独立启动。个人用词文件 `glossary.local.md` 默认由 Git 忽略，选词命令仅在加上 `--personal` 时读取。跨报告索引和专题跟踪需要显式运行，不会把旧结论自动写进新研究。`projects/`、`deliverables/`、个人订阅和本地快照默认由 Git 忽略。使用外部模型和搜索工具时，仍需遵守所在组织的数据要求。转发前检查原始截图、链接和报告中的敏感内容。

## 继续使用

- [中断后续跑、重新渲染、生成本地索引与运行测试](docs/guide.md)
- [设计研究问题与验证路径](references/analysis_review.md) · [来源分级](references/source_rubric.md) · [报告验收](references/report_delivery.md)
- [跟踪专题与查找历史原文](references/research_memory.md) · [同题评测](references/benchmark.md)
- [提交问题或建议](https://github.com/brightbear2026/research-agent/issues) · [MIT 许可证](LICENSE)
