# 交付前怎样复核关键判断

研究员要回答的问题是“现有证据支持什么判断”。评审者再追问一句，“哪种看起来合理的说法，证据其实没有支持？”

例如[客服模拟案例](../examples/helpdesk/README.md)里的总人工时间从 100 人时降到 90 人时。这个结果支持“总工时减少 10%”。拿它来判断高峰班次可以少排多少人，还缺按时段统计的人工负荷、等待时间和重开量。

若登记了[机制或根因分析](analysis_review.md)，逐项比对取证方式与原文。查明过程记录能证明哪一步、对照组还有什么差别、其他解释能否产生同样的结果。只有同时发生或前后相继时，保留未决并检查下一步验证办法是否可行。

## 在哪一步做

新课题在 `sources/delivery_brief.json` 中保留 `"review_policy": "standard"` 和 `"evidence_policy": "per_claim"`。标准、深度档在终稿编辑后、严格验收前逐项复核 P0 必答题。快速档登记了分析问题也要填表。其他快速课题可在大纲前将 `review_policy` 设为 `"always"` 开启复核。大纲阶段记录这项选择。旧课题没有该字段时保持原流程，已有评审表则继续核对。

1. 先检查 `report/_assembled_report.md` 和 `report/research_report.md`。主笔在分章时为有答案的必答题登记证据 ID，至少一个证据片段需在 `data_points[].provenance` 中有本章来源、位置、原文短摘和访问日，并进入引用表。见[研究质量记录](research_quality.md)。
2. 运行下方的准备命令。它只读本课题材料，创建 `data/independent_review.json`。如果文件已存在，先查看现有记录。新稿需要重新评审时，把旧表改名保存在同一课题内，再生成新表。
3. 由未参与本稿写作的复核者阅读原始材料和终稿，将结果写回评审表。只有一个执行者时按同一清单另做一次自审。只有实际获得授权并且宿主支持时才交给其他执行者。无需安装额外模型。
4. 运行核验命令，处理缺口后再渲染、严格验收。程序验证证据关联、稿件版本和登记内容，无法代替审阅者判断原文是否真实、核实署名身份或自动打开来源。

```bash
uv run python tools/independent_review.py --root projects/my-topic --prepare
# 阅读原文并填写生成的评审表，再执行下一条
uv run python tools/independent_review.py --root projects/my-topic
```

## 先查摘录缺了什么

```bash
uv run python tools/independent_review.py --root projects/my-topic --scan
uv run python tools/independent_review.py --root projects/my-topic --scan --decision D1
```

两条命令均只读本课题，不打开外部链接，也不生成评审结果。第一条在组装并编辑好报告后使用。第二条只看指定决策的观察，可用于已有分析记录的旧课题。`missing_numbers` 列出未在留存摘录中找到的数字，`missing_dates` 单列日期。遇到日期提示，先检查发布日期与统计期是否混淆。空列表仅表示未发现此类差异。

## 评审者填写什么

顶层写明 `author` 与 `reviewer` 的实际角色标识。不同执行者填 `mode: independent`，同一执行者填 `mode: self`。自审会留下提示，交付时须明确告知读者。只在本地填写这些记录。保留 `digest` 与各题的 `context` 原样。

| 字段 | 填写方法 |
| --- | --- |
| `reason` | 指出哪段材料支持什么判断，核对对象、时间、方向、统计范围和分母。交代因果解释依赖的条件 |
| `alternative` | 写一个真正可能改变决策的替代解释，以及已有材料能否排除它 |
| `change_if` | 具体说明哪项可观察的变化会让自己改判 |
| `source_index` | 在本题的 `context.sources` 中选择实际复核的主要证据，从 0 起。同步检查其他支持和反对材料，把冲突写入依据 |
| `basis` | 打开对应版本原文并核对后填 `original`。只能看到留存摘录时填 `excerpt`，同时缩小结论范围 |
| `verdict` | 完整回答且复核过原文填 `supported`。部分回答或未回答、已披露缺口填 `limited`。待补证或发现冲突填 `needs_research` |

部分回答仍要提供可定位的证据。未回答时保留 `source_index` 为 null、`basis` 为空字符串。对部分回答或未回答的问题，正文与元数据须写清缺口及对决策的影响。不可只改评审表放行。

## 怎样填写逐项复核表

新课题除 `items` 总评外还要填 `support`。`ch01/Q1` 表示章节必答题，`D1/2` 表示 D1 的第二条观察。`context.text` 保存完整原句，`context.units` 按标点拆分，含多个数字时每个数字独占一项，保留上下文。按顺序填写同一行的 `checks`，不要更改 `context`。

1. 每项填写 `source_index`，从当前 `context.sources` 选取原文、网址和具体位置，编号从 0 开始。必答题只用该题关联并已引用的证据。分析观察只用同章、同证据、同一来源的原文段落。可在同一数据点的 `provenance` 保存多条原句。
2. `matches` 是该数字在摘录中的候选位置。分别填写 `scope`（主体、时间、单位、分母或适用条件）、`reason`（原句能证明什么）和 `basis`（核对原文填 `original`，仅对部分回答可填 `excerpt`）。没有数字的分句也要逐项复核。一个分句仍有多方主体或限定条件时，逐项说明，必要时先拆开原文再组装。
3. 已回答的必答题和事实填 `verdict: supported`，部分回答填 `limited`。来源自述填 `attributed`，研究判断填 `inferred`，待验证假设填 `untested`。后两项核实推理前提与来源，不能声称已经证实。未回答的问题仅填总评。
4. 原句不足、出现冲突或口径不一致，填 `needs_research` 并说明原因。缺少数字或来源时，严格验收会自动列出 `data/quality_scorecard.json` 的 `review.follow_up`。按题号补查，重新组装、编辑和评审。找不到材料时缩小结论范围，明确披露缺口。

### 算出来的百分比

如原表写“工时从 100 人时降到 90 人时”，摘录中没有直接出现 10%。在对应的 `checks` 项里记录计算依据，保留报告中的原始数和推导过程。

```json
{
  "source_index": 0, "basis": "original", "verdict": "supported",
  "scope": "同一批工单，含返工与质检",
  "reason": "期初 100 人时，期末 90 人时，减少量占期初的 10%",
  "calculation": {"operation": "decrease", "base": "100 人时", "value": "90 人时"}
}
```

`decrease` 为降幅，`increase` 为增幅，`share` 为比较值除以基数。只接受同一摘录内可定位、同单位、正基数的精确百分比。四舍五入、跨表推算或其他复杂测算，请在观察中列出各自的原始数据，在分析中另写公式、假设与误差范围。

工具能识别常见的阿拉伯数字、千位分隔、小数、百分比和部分中英文金额。中文数词、特殊单位、财年、产品编号、否定句和因果条件需人工判断。摘录未覆盖时先回查原文。数字相同也可能属于不同公司、年份或样本。

## 补研到什么时候

例如原文只给出了总工时，报告却建议削减高峰班次。此时填 `needs_research`，在 `reason` 写明缺少分时段数据，在 `search_for` 写“查同批工单高峰期人工负荷与等待时间”，在 `stop_when` 写“取得同口径记录，或核实没有分时段记录后停止”。

核验会按题号列出待办，严格验收会暂停交付。主笔沿用现有补研预算，只追可能改变决策的证据。找不到时保留原始缺口，收窄建议，更新章节与元数据，重新组装、编辑和评审。评审者不得替主笔修改终稿或编造原文。核验不会自行发起联网搜索。

`data/quality_scorecard.json` 的 `review` 记录方式、问题和 `follow_up` 待办。变更稿件、证据、术语表或研究约定后须重新复核。修改评审记录后须重新终检。

## 自动核对的边界

声明检查会比对原句和改写，识别部分否定变化、增减反转、地域或样本范围变化、工时与人数混用及行动建议反转。报错列出前后行号。若原意确实需要调整，回到原证据修正草稿再组装。重排、重复出现的相似句子、复杂改写和隐含因果仍需要评审者核对。未触发规则不能证明事实正确。

可用 `uv run python -m unittest tests.test_meaning tests.test_independent_review tests.test_e2e_workflow` 复查公开模拟用例。
