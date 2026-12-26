# 用真实课题对照两份报告

同一组数据交给两种写法，读者会采取不同的行动吗？原因来自证据、分析还是表达？研究者可以用下面的方法分别核对。评测针对同题报告中的指定决策段落，不能据此评价整本报告或所有未来任务。

## 选择实验

| design | 可以比较什么 | 需要保持什么 |
|---|---|---|
| `edit` | 一份历史稿与一份定向改稿 | 同一问题、资料库、选用的证据与来源。只在副本中编辑，写明改动范围 |
| `rebuild` | 老课题没有结构化分析时，在两份独立副本中按同一计划重建两稿 | 与定向改稿相同。明确标为重建，不能冒充当时生成的报告 |
| `archive` | 复盘过去已经完成的两份报告 | 同一问题、资料库。可以选用不同的观察 |
| `rerun` | 两次独立运行 | 同一问题、资料库。另行控制模型、工具和预算，记录实际版本与参数 |

每组都须通过[同题评测](benchmark.md)的严格验收、题目、截止日、语料、假设和口径检查。子问题与顺序、机制或根因的要求也要一致。复核工具会核对终稿中是否存在整段有序的分析原文。资料有更新或决策问题有变动时，另立研究基线。不要回改已封存的课题来凑对。

## 1. 登记计划

把下面的内容存为 `deliverables/trial-plan.json`。示例假设已有 `projects/baseline` 和 `projects/candidate` 两个通过验收的课题。路径相对于计划文件。比较多个题目时，在 `cases` 里增加对象，编号用 T2、T3 等。同一语料和同一题目只登记一次。

```json
{
  "cases": [{
    "id": "T1",
    "left": "../projects/baseline",
    "right": "../projects/candidate",
    "decision": "D1",
    "design": "edit",
    "baseline": "原排班分析",
    "candidate": "补充高峰检验条件",
    "scope": "同一批入站工单，按班次比较人工总工时、等待时间和积压，包含七天内重开工单。"
  }]
}
```

`scope` 供评阅者阅读，写清对象、期间、统计分母和适用范围，避免暗示稿件顺序。它不能替代大纲阶段的 `benchmark_scope`。稿件标签和路径只给组织者使用。

已有原文核验表时，可给对应题目加上 `"fact_review": "earlier/benchmark-review.json"`。仅接受[单题评测](benchmark.md)中与两稿及顺序完全匹配的核验表。工具会复用历史事实核验及日期，保留原评审说明，不继承主观评价。不要把旧核验套在新稿上。

## 2. 准备匿名对读

```bash
uv run python tools/field_trial.py prepare --plan deliverables/trial-plan.json \
  --out deliverables/trial/packet
```

- 把 `trial-reader.html` 和 `trial-form.json` 交给评阅者。前者可离线打开，后者用于填写。
- 组织者单独保存 `trial-key.json` 和计划。每题独立随机排列 A、B，隐藏路径和版本标签。正文、链接和存档摘录中可能仍有身份线索，分享前核对保密范围。顺序文件用于恢复两稿位置，无法证明评阅者未见过稿件。
- 评阅者复制表格为 `deliverables/trial/trial-review.json`，填写 `reviewer` 和 `mode`。`self` 表示参与写作或改稿，`peer` 表示他人明评，`blind` 表示确实不知道版本的他人评阅。

## 3. 逐项核对

先看两稿是否会让读者选错方向，再评文字。保留四个维度。`domain` 看专业概念与指标边界，`analysis` 看其他解释和可验证性，`clarity` 看中文能否直接读懂，`decision` 看谁做什么和何时改变行动。

每项的 `choice` 可填 `A`、`B`、`tie`（相当）、`unclear`（难以判定）或 `pending`（待评）。判定占优或相当时，分别在 A、B 栏复制可在该稿中找到的连续原句片段，不含 Markdown 标记。填写 `reason`，说明具体差异和对读者的影响。难以判定也要说明缺什么。下面是客服模拟例子，实际填写时引用自己的稿件。

```json
{
  "choice": "B",
  "A": "先维持晚班人数",
  "B": "先维持晚班人数，补记分时数据",
  "reason": "两稿建议相同。B 说明了下一班要补记什么，便于检验是否可以调班。"
}
```

**事实核对独立进行。** 按[事实记录说明](benchmark.md#评审表填写)填写 `facts` 中的 `basis`、`result` 和 `reason`。只有亲自核对原文才选 `original`，并填写 `checked_on` 和能确认的 `version_on`。只有存档短句时选 `archive`。一句包含几个数字而摘录只能核对其中一个时，整条记 `unclear`，说明其余数字分别缺什么。只有来源明确冲突才记 `contradicted`。未检查的观察保持原样。已指定历史核验表的题目保留空的 `facts` 对象。

## 4. 查看结果

```bash
uv run python tools/field_trial.py score --plan deliverables/trial-plan.json \
  --key deliverables/trial/packet/trial-key.json \
  --review deliverables/trial/trial-review.json --out deliverables/trial/result
```

打开 `trial-result.html`，在同一组实验内逐项比较，展开原文段落和证据记录复查。`trial-result.json` 保留两稿摘要值、判断、摘录和核验记录。工具校验版本绑定、证据位置和摘录，不替评阅者判断语义。改变报告、研究记录、已登记用量、既有审核表或顺序后，重新准备并评阅。输出只使用参评课题之外的新目录或空目录。

事实相符、原文核验覆盖和截止日前版本覆盖分开展示。相同事实出现在两稿时，不能把分母相加当作独立样本。不同实验分组统计，保留相当、难判断和待评项，不折算综合提升百分比。出现退步时保留当轮记录，在新副本上修订，再单独验证。

评测只读取指定课题，不回写报告或后续提示。计划、顺序、评语和 HTML 都可能含私有材料。请放在 `deliverables/` 内，避开公开示例和打包目录。
