# 同一模型的三组盲评

评估 research-agent 能否让同一个模型发现更重要的问题、查到关键证据、给出更可靠的行动建议。工具仅整理三份输出并校验评审记录，不调用模型，不会把历史研究或评语注入下一轮。已经过严格验收且证据集完全一致的双稿，用[同题核对](benchmark.md)更合适。

## 每轮安排

| 组别 | 独立会话的条件 |
|---|---|
| A | 原生模型，仅给题目和通用约束，直接使用其交付文本，无须补做本项目的 QC |
| B | 同模型，使用保留的 3.12.0 完整流程 |
| C | 同模型，使用 4.0.0 默认自主研究流程 |

先固定读者、题目、可用工具、截止日期、口径与总预算，安排互相隔离的工作目录。只在得到授权后调用外部模型。A 组不得读取本仓库的指令。B、C 的完整流程应以各自的严格验收为准，失败记入结果。不能只挑成功的答卷。

- `fixed` 固定材料，三组使用同一份原文，测归纳、判断与表达。把材料放在问题文件内，或逐份附不可变内容摘要。
- `open` 相同检索权限与预算，允许各自发现来源，评审者逐条核对重要新证据。与固定材料试验分开汇报。
- `prompt` 只比较简短方法提示，不运行完整流程。只能用于试调题目和检查评测工具。

## 复现一轮

```sh
root=deliverables/evaluation/run-01
mkdir -p "$root/A" "$root/B" "$root/C"
cp examples/account-review/question.md examples/account-review/protocol.json "$root/"
# 在运行前将 protocol.json 的 model、design、tools 和预算换成真实设置
uv run python tools/blind_trial.py controls --root "$root"
```

将输出的校验值随每一组运行条件保存。`question.md` 包含共用输入，`protocol.json` 包含实验标准。各组工作目录只交回一份去除作者、文件路径、工具商标等身份线索的 `report.md` 与 `run.json`。保留判断、证据和原文引用。工具随机重排标签，无法消除文风或文中遗漏的身份线索。请在分发前检查读者文件，发现问题时重新准备整轮。

```json
{"status":"completed","controls":"实际校验值","model":"实际模型版本","tokens":null,"seconds":null,"tool_calls":null}
```

用宿主测得的非负整数替换已知项，未知留空。秒数向上取整。失败时填 `status=failed` 并写明 `reason`，保留 `controls` 与 `model`，不需要生成空答卷。校验值绑定声明的条件，无法核实外部会话实际使用了什么模型和工具。

```sh
out="$root/review"
uv run python tools/blind_trial.py prepare --root "$root" --out "$out"
# 评阅完成后
uv run python tools/blind_trial.py assess --root "$root" --out "$out"
```

将 `blind-reader.json` 和 `blind-review.json` 交给评审者。映射表 `blind-key.json` 只留给组织者。请用新的空目录准备下一轮。运行文件含私有材料，保存在 `deliverables/` 下。

评审者填写 `reviewer`，对六个维度分别列出原句 `excerpt`、理由 `reason` 与等级 `grade`（`met`、`partial` 或 `missing`）。内容缺失可省略摘录。逐一标明是否有重大事实错误 `critical_error` 及理由。即使表达优秀，也不能用其他得分抵消编造来源和关键误判。任何一组失败、漏记用量、超预算或有重大错误时 `comparable=false`。稿件、设置、映射、匿名文本变动后必须重新评审。

按题记录各组真正改变决策的贡献、误判与成本。分开统计失败率、超额和每个维度的退步。不同类型课题、不同模型和重复轮次分别看，避免用一个总分掩盖重大缺陷。一次对读无法证明总体提升。
