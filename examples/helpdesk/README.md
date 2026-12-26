# AI 客服试点复盘

[阅读 Markdown](report/research_report.md) · [下载交互版 HTML](report/research_report.html?raw=true) · [检查证据矩阵](evidence/evidence_matrix.csv)

这是一个小型读者演示，全部数字由模拟数据构成。没有真实客户、产品实测或外部调查。示例只展示数字口径、证据边界和阅读方式，未执行完整的六阶段联网研究与严格验收。

## 按图阅读

在 HTML 目录里依次打开三张图。流向图解释 370 张人工工单从哪里来，瀑布图解释净节省为何只剩 10 人时，决策图说明为什么现在还不能调整排班。点「查看原表」检查各项数据。另见[图表写法](../../references/report_visuals.md)。

## 工时降了，能调班吗？

读[一页分析](report/explanation.md)或[下载带引用的 HTML](report/explanation.html?raw=true)。两张表能算出总工时差，却没有给出晚高峰的负荷。样稿保留两种解释，并列出下一轮需要收集的记录。

[分析输入](explanation.json)把大纲问题、综合记录和两章的证据定位放在一起，便于对照。实际课题的文件位置见[分析约定](../../references/analysis_review.md)。测试用公开的 `data/citations.csv` 绑定引用，校验摘录和正文，再重新渲染并逐字节比对 HTML。

[![两种解释各自预测什么，下一步如何验证](../../docs/images/verification.png)](report/explanation.html?raw=true)

## 自己算一遍

| 问题 | 算法 | 原表 |
| --- | --- | --- |
| 系统首次关掉多少工单？ | 720 ÷ 1,000 = 72% | [工单流转](data/queue.csv) |
| 自动关闭后有多少又转回人工？ | 90 ÷ 720 = 12.5% | [工单流转](data/queue.csv) |
| 有多少自动关闭且七天内未重开？ | (720 − 90) ÷ 1,000 = 63% | [工单流转](data/queue.csv) |
| 辅助流程用了多少人工？ | (3,360 + 1,800 + 240) ÷ 60 = 90 人时 | [工时记录](data/hours.csv) |
| 两种流程相差多少？ | (6,000 − 5,400) ÷ 6,000 = 10% | [工时记录](data/hours.csv) |

这两张表故意不提供分时段的队列数据。仅凭总工时差，无法判断晚班能否少排一人。阅读第三章，看看怎样设计下一轮验证。

[![第二章工时增减（深色模式）](../../docs/images/chapter.png)](report/research_report.md)

## 复现页面和截图

在仓库根目录运行以下命令。前两条只需要 Python 依赖。最后一条需要 Chromium 和中文字体，使用 Playwright 在断网的浏览器上下文中打开这份公开报告、点击引用、切换深色模式并验证移动端目录。

```bash
uv run python tools/render_html.py examples/helpdesk/report/research_report.md
uv run python tools/render_html.py examples/helpdesk/report/explanation.md
uv run python -m tests.test_public_demo --out deliverables/demo-images
```

[引用登记表](data/citations.csv)连接上标和数据表。HTML 的原文链接固定到生成样稿时的数据版本，便于日后复算。渲染使用[通用报告模板](../../templates/report.html.j2)。不同系统的字体与换行可能有细微差异。
