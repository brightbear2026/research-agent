# research-agent

**用 Claude Code、Codex 或 Hermes 生成图文并茂、可追溯到原始资料的研究报告。**

research-agent 适用于行业研究、企业对标和技术方案分析。说明课题、读者和用途后，智能体会检索资料、核对证据、绘制图表，输出可分享的 **HTML 报告**和可编辑的 **Markdown 原稿**。

[下载正式版](https://github.com/brightbear2026/research-agent/releases/latest) · [下载 HTML 样稿](examples/helpdesk/report/research_report.html?raw=true) · [在线阅读 Markdown](examples/helpdesk/report/research_report.md) · [快速开始](#快速开始) · [使用指南](docs/guide.md) · [English](README.en.md)

[![报告首页展示章节目录、综合摘要、关键指标和对应证据](docs/images/report.png)](examples/helpdesk/report/research_report.html?raw=true)

*页面截图均来自使用模拟数据的公开样稿。下载 HTML 后用浏览器打开即可试读，无需安装工具。*

## 研究报告

- **摘要先给结论。** 逐项回应研究问题，把关键数据、统计口径和判断依据放在一起，说明哪些结论仍需验证。
- **正文按需阅读。** 从目录跳转到章节或图表，点击引用查看原始出处，展开图下的原表核对数字。支持深色模式、手机阅读和打印。
- **研究过程可复核。** 对照不同来源，识别重复转载，主动寻找反例。保留[证据矩阵](examples/helpdesk/evidence/evidence_matrix.csv)、资料清单和待核实事项，方便团队复审。

## 数据图表与逻辑图

**数据分析**　瀑布图拆解各项因素对总量的影响，流向图展示数量分布，趋势图和对比图呈现同一口径下的变化。图题直接写出主要发现。

[![深色模式下的报告正文，瀑布图逐项展示各环节对总工时的影响](docs/images/chapter.png)](examples/helpdesk/report/research_report.md)

**系统架构**　分层展示系统组件与职责，用不同线型区分控制指令和业务数据。配合时序图，可以逐步查看一次请求经过哪些系统。

[![系统架构图用虚线表示权限和配置下发，用实线表示工单与库存查询的数据流](docs/images/architecture.png)](examples/service-delivery/report/research_report.html?raw=true)

**因果分析**　用三种线型区分有对照证据支持的关系、仅观察到的相关性和待验证的推断。

[![因果图用三种线型区分对照支持、观察相关和待验证的关系](docs/images/causal.png)](examples/service-delivery/report/research_report.md)

[流向图](docs/images/flow.png) · [产业链图](docs/images/supply.png) · [时序图](docs/images/sequence-focus.png) · [决策图](docs/images/decision.png) · [下载含架构图的 HTML 样稿](examples/service-delivery/report/research_report.html?raw=true) · [导出可编辑图稿](references/local_tools.md)

## 快速开始

准备 [uv](https://docs.astral.sh/uv/) 和 Python 3.13 或更新版本。下载正式版并解压，或用 Git 克隆仓库。在项目根目录执行以下命令。

```bash
uv sync --locked
uv run python tools/check_env.py --offline
```

用支持联网检索、读写文件和执行命令的智能体打开整个项目。选择对应的入口，在对话框中输入研究任务。

| 工具 | 发起研究 |
| --- | --- |
| Claude Code | `/deep-research` 后接研究任务 |
| Codex / ChatGPT Work | 在支持项目技能的环境中输入 `使用 $deep-research-work`，后接研究任务 |
| Hermes | 加载仓库根目录的 [SKILL.md](SKILL.md)，再输入研究任务 |

```text
面向企业技术负责人，比较主流 AI 智能体平台的权限管理方案。
优先查阅官方文档和公开部署案例，提供架构图、能力对比表和选型建议。
```

报告保存在 `projects/<课题名>/report/`。打开 `research_report.html` 阅读，使用 `research_report.md` 继续编辑。[单文件分享](docs/guide.md#更新报告样式) · [环境配置与排障](docs/guide.md#安装与排障) · [可选工具](references/optional_skills.md)

<a id="编辑后如何核对结论"></a>

## 研究与交付指南

[自主研究](references/adaptive.md) · [逐题复核](references/synthesis.md) · [专业术语](references/terminology.md) · [图表设计](references/report_visuals.md) · [结论复核与离线演示](docs/guide.md#编辑后如何核对结论) · [专题跟踪](references/research_memory.md)

每个课题独立保存，`projects/` 和 `deliverables/` 默认由 Git 忽略。使用外部模型或搜索服务前，请确认材料可以发送给相应服务。自动检查能提示证据缺口，重要判断仍需查阅原文。

[更新记录](CHANGELOG.md) · [提交反馈](https://github.com/brightbear2026/research-agent/issues/new?template=report-feedback.md) · [MIT 许可证](LICENSE)
