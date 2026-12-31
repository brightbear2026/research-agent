# 哪些分歧会改变决定？

[维修试点样稿](../examples/source-check/report/research_report.md)用五份模拟材料演示一个问题。约定四小时内复机率至少为 90%，服务台报 92%，设备班组报 86%。转载、只统计已结单工单的报告和上月数据都无法解决这次分歧。下一步要查同一张工单的两个复机时间。

## 大纲先约定判断条件

新建课题默认保留 `cross_source_review: true` 和 `semantic_review: true`。只有登记了[分析问题](analysis_review.md)才会生成分析段落。没有明确数值标准时，照常对比解释、查阅反证，无需编造门槛。旧课题未配置这两项且未登记门槛时沿用原流程。

有验收约定时，将下列对象放在 `sources/delivery_brief.json` 的 `analysis_plan.D1.decision_rule`。在大纲说明标准由谁提出、适用于什么条件。大纲确认后，复核会检查规则是否被修改。[完整交付约定](../examples/source-check/sources/delivery_brief.json)

```json
{
  "indicator": "四小时内复机率",
  "scope": "甲厂一号线",
  "period": "2026年6月",
  "basis": "分母为当月全部报障工单",
  "direction": "at_least",
  "threshold": "90%"
}
```

`at_least` 包含下限，`at_most` 包含上限。应把会影响可比性的条件写进 `basis`，包括测量方法、分母、起止事件和版本。尚不清楚时写明缺口，保持未决。示例只登记了分母，研究者还要查清复机时间的定义。

## 每条观察都回到自己的原文

在 `data/analysis_review.json` 的 `D1.observations` 逐条填写。下面是设备班组的记录。[完整分析记录](../examples/source-check/data/analysis_review.json) · [摘录与出处](../examples/source-check/data/chapter_meta.json)

```json
{
  "chapter": "ch02", "evidence": "E3", "source": "S3",
  "kind": "fact",
  "finding": "设备班组记录的2026年6月四小时内复机率为 86%。",
  "measure": {
    "indicator": "四小时内复机率", "scope": "甲厂一号线",
    "period": "2026年6月", "basis": "分母为当月全部报障工单",
    "value": "86%"
  },
  "effects": {"H1": "-", "H2": "+"}
}
```

- `effects` 对各解释分别填 `+` 支持、`-` 反对、`?` 无法区分。推测和判断只能填 `?`。对于被排除的读数和背景材料也填 `?`。
- 设置门槛后，每条 `fact` 或 `reported` 必须填实际的 `measure`，或用 `context_only` 写出只供背景的理由。数值必须带单位，并原样出现在观察与该来源首条有效定位摘录中。估计、范围和未核实的推算请留作背景。
- 按指标、对象、时段、口径和单位逐一比对。不同的字段会在表中列出。程序可统一全半角和部分空白，无法判断两个术语的含义是否相同。核实原文后再统一表达，不要为凑齐读数而改口径。
- `origin_url` 用于指向转载的原始材料。整理好来源的机构、URL 和独立性分组。相同来源组只算一次，保留每条记录以便发现同源矛盾。程序无法发现所有未标明的转载。

## 怎么读判断和反证

| 核对结果 | 对判断的约束 |
|---|---|
| `missing` 无可比记录 | 保留未决，检查对象、时段、单位与分母 |
| `single` 仅一组来源，或 `reported` 独立事实不足 | 保留未决，补充独立事实记录 |
| `split` 可比记录给出相反结果 | 保留未决，不投票、不平均，查找造成差异的原始记录 |
| `met` 全部达到，或 `missed` 全部未达到 | 至少两组独立事实且所有可比读数同向。仍须评估解释和行动能否成立 |

未决时填 `preferred: null`，说明 `gap`、`action` 和 `change_if`。某种解释既有支持又有反证，仍要选它时需在同题 `counterevidence` 中单独说明反证为何不能推翻判断、哪些条件仍不确定。只有一组 A/B 级材料能区分所选解释与另一种解释时，正文会指出去掉它后哪种解释无法排除。涉及机制或根因，区分解释还须依靠过程记录或对照观察。

正式报告默认保留原始门槛、静态表格、敏感区间与结论。只有读者明确要自行试算时才在 Markdown 文件顶部的 YAML 中写入布尔值 `threshold_lab: true`。交互内容只作补充，打印和关闭脚本后仍应能核对原判断。

在[离线 HTML](../examples/source-check/report/research_report.html?raw=true)里，门槛高于 86% 且不超过 92% 时两份记录给出相反判断。等于 86% 时均达到，超过 92% 时均未达到。若标准是上限，敏感区间则包含较低值、排除较高值。滑块只模拟数值关系，适用于 0% 至 100% 内、最多两位小数且有 2 至 8 个不同可比读数的简单百分比。关闭脚本或使用其他单位仍可读表和判断。

## 复核时防止只选支持一方

```bash
uv run python tools/independent_review.py --root examples/source-check --scan --decision D1
```

这条命令只检查样稿并输出核对线索。正式评审按[评审与定向补研](independent_review.md)执行。`decisions.D1.context.must_review` 给出必须纳入 `basis` 的观察编号，例如 `D1/3`。`excluded_from_decision` 列明不能用作判断依据的观察，仍须查原文确认排除合理。`cross_source` 内部的 `index` 从 0 起，正文使用实际引文号。

复核者要核对每次标注的真实含义，尤其要查指标定义是否完整、反证是否被漏掉、建议是否超过证据范围。系统只比对当前课题已登记的观察，不会自动引入其他课题或历史报告的判断。
