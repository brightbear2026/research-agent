# AI 客服试点复盘

[阅读 Markdown](report/research_report.md) · [下载交互版 HTML](https://github.com/brightbear2026/research-agent/raw/refs/heads/main/examples/helpdesk/report/research_report.html) · [检查证据矩阵](evidence/evidence_matrix.csv)

这是一个小型读者演示，全部数字由模拟数据构成。没有真实客户、产品实测或外部调查。示例只展示数字口径、证据边界和阅读方式，未执行完整的六阶段联网研究与严格验收。

## 自己算一遍

| 问题 | 算法 | 原表 |
| --- | --- | --- |
| 系统首次关掉多少工单？ | 720 ÷ 1,000 = 72% | [工单流转](data/queue.csv) |
| 自动关闭后有多少又转回人工？ | 90 ÷ 720 = 12.5% | [工单流转](data/queue.csv) |
| 有多少自动关闭且七天内未重开？ | (720 − 90) ÷ 1,000 = 63% | [工单流转](data/queue.csv) |
| 辅助流程用了多少人工？ | (3,360 + 1,800 + 240) ÷ 60 = 90 人时 | [工时记录](data/hours.csv) |
| 两种流程相差多少？ | (6,000 − 5,400) ÷ 6,000 = 10% | [工时记录](data/hours.csv) |

这两张表故意不提供分时段的队列数据。仅凭总工时差，无法判断晚班能否少排一人。阅读第三章，看看怎样设计下一轮验证。

[![第二章工时对照表（深色模式）](../../docs/images/chapter.png)](report/research_report.md)

## 复现页面和截图

在仓库根目录运行以下命令。第一条只需要 Python 依赖。第二条需要 Chromium 和中文字体，使用 Playwright 在断网的浏览器上下文中打开这份公开报告、点击引用、切换深色模式并验证移动端目录。

```bash
uv run python tools/render_html.py examples/helpdesk/report/research_report.md
uv run python -m tests.test_public_demo --out deliverables/demo-images
```

[引用登记表](data/citations.csv)连接上标和数据表。渲染使用[通用报告模板](../../templates/report.html.j2)。不同系统的字体与换行可能有细微差异。
