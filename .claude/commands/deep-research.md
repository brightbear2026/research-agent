---
description: 围绕课题执行六阶段深度研究，产出 Markdown+HTML 双格式报告与证据矩阵
argument-hint: <研究课题> [depth=快速|标准|深度] [mode=regular|plan|execution]
---

你现在是「深度研究」流程的**调度方（orchestrator）**。从 **$ARGUMENTS**、本次对话和用户指定材料识别课题。缺少研究对象时先询问题目。

严格遵循本仓库 `CLAUDE.md` 的全部约定。按下面 **6 阶段**推进；确认点和停止位置必须服从 `tools/workflow_policy.py` 的状态结果，不得只凭提示词自行判断。

开始时先读 `references/adaptive.md` 和 `references/synthesis.md`。使用 4.2 新建课题时，保留 `synthesis_review`，启动结束前在 delivery_brief.json 写入原题 `questions`，大纲登记 `p0_question_text`、`question_map` 和图示计划。分析题注明原题编号，逐观察核对 role。效果、机制和预测各按对应问题要求取证。主研究员独立选择最适合本题的方法和章节结构。遇到改变判断的发现时，使用 `workflow_policy.py replan` 保留原题、增加验证或重开受影响章节。勿把暂定结论变成只能证明的目标。

## 0. 解析与初始化
- 新课题从当前问题、资料截止日和验收依据开始。默认隔离其他课题、知识地图和专题订阅。用户明确要求延续研究时，先列本轮要独立验证的假设和失效条件。
- 从参数解析 `depth`（默认「标准」）。规则：
  - 快速：优先核实核心问题；重要结论 ≥1 个 A/B 级来源，数值声明仍须 ≥2 个独立来源；截图按需。
  - 标准：按论证需要分章；重要结论 ≥2 个独立来源且至少含 A/B 级；需读者辨认原文、图表或界面时采集关键区块。
  - 深度：根据问题难度安排深研，标准要求 + 对高影响判断主动寻找反例 + 关键原始材料按需留档。
- 从参数解析 `mode`（默认 `regular`）：`regular`=阶段一/二/三各确认一次；`plan`=仅大纲后集中确认一次并停止；`execution`=仓库流程零确认。三种模式都可访问公开来源，但不得绕过登录、验证码、付费墙或网站访问控制。
- **项目目录名 = `projects/<课题slug>`**（如「AI Agent 安全」→ `projects/ai-agent-security`；slug 用课题英文/拼音短名、kebab-case）。**每个课题一个独立 slug 文件夹，绝不复用旧目录**，从源头避免覆盖上一课题。
- 运行 `uv run python tools/scaffold.py projects/<课题slug>` 建骨架。若该目录已存在且非空，scaffold 会**拒绝**（需换 slug；或加 `--force`——会先把旧目录备份为 `<slug>-backup-<时间>`，不直接清空）。
- 运行 `uv run python tools/workflow_policy.py init --root projects/<课题slug> --mode <mode>` 初始化机器可执行状态。每阶段完成后运行 `advance`：退出码 3 时请求用户确认本阶段产出，确认后用 `advance --confirmed`；退出码 4 表示章节未登记或尚未全部完成，必须留在阶段四；返回 `stop` 必须停止。外部来源失败用 `record-failure` 登记，重试预算耗尽后转资料缺口继续，不得无限循环。**章节级重派受 `config/workflow_modes.yaml` 的 `max_chapter_attempts`（默认 3）约束**：达上限后 `chapter --status in_progress` 会被拒（返回非 0 + 升级提示），须升级检索策略、换维度或转资料缺口，不重派——这是对研究型子代理空转的兜底熔断。
- 预检当前宿主能否发现 `diagram-design` skill。可用时在课题根写 `.diagram-design`，内容为用户显式/已保存 profile；没有指定时写 `profile: default`。不可用时记录“Mermaid fallback”，不得因此阻断研究或新增确认点。该插件只生成解释性图，不改变证据标准。
- 按 `references/optional_skills.md` 核对本次需要的能力。只试运行使用者或宿主明确提供的可信工具路径。缺少增强工具时保留内置能力。
- 用 `TaskCreate` 建立阶段一~六的任务，逐个 `in_progress`/`completed`。

## 阶段一 · 研究启动（先调研再设计大纲）
先执行 `CLAUDE.md` 的「阶段一的需求澄清」，把研究需求写入启动记录开头，再展开以下内容。常规模式中的需求提问发生在阶段内部，`advance` 的退出码 3 用于阶段结束时的确认。
新课题按 `references/synthesis.md` 填写 `question_understanding`。主笔对照用户原话说明自己的理解、关键假设、回答标准和容易混淆的问题。启动和大纲结束前各运行一次 `uv run python tools/independent_review.py --root <项目名> --understanding`。按既有模式澄清，保留原有确认次数。

产出（写入 `sources/stage1_kickoff.md`）：
1. 课题定义与边界（研究对象、不研究什么、时间/地域/分析层级范围）。
2. **概念分解与辨析（关键，不可跳）**：若课题标题含多个概念（如「A 与 B」），必须把每个概念作为**对等概念**独立定义，并辨析它们的关系（包含/交叉/因果/层级）+ 一张概念关系图。**这些定义须作为 Ch1「§概念定义与辨析」节写进报告正文**（不只停在过程文档）——这是最常被漏掉的环节。
3. **术语表 `data/glossary.md`**：按照 `references/terminology.md` 填写脚手架创建的六列表格。先辨别原词在本行业的含义和相邻概念，再核实行业用例。英文更易懂时原词可直接作正文用语，模型计费用 token。分章前由主笔统一正文用语和简称，保留交付约定中的 `glossary_required`。

   分章前按题目选用 `uv run python tools/terminology.py --root <项目名> --suggest 安全运营`。领域可换为企业销售、"AI 智能体"、半导体与算力或财务与经营，跨领域可重复指定 `--suggest`。只采纳经原文和当前中文用法核实的义项。除非用户明确要求使用个人候选，不加 `--personal`。
4. **影响判断的研究问题**，按类划分（定义/历史/现状/数据/技术/企业/人物观点/竞争/应用/风险/趋势/战略）。
5. 中英文关键词矩阵（中/英/学术/企业/政策/数据/券商与投行研报/反方/争议/年份/地域；按需加入“行业深度/公司深度/盈利预测/一致预期/equity research/sell-side research/industry report”等组合词）。
6. 搜索策略与预期资料类型、研究风险。
→ 完成后调用状态机 `advance`；仅当返回 `needs_confirmation` 时用 `AskUserQuestion` 确认，再 `advance --confirmed`。

## 阶段二 · 广泛调研
独立检索本轮原始证据，记录初判、反例与缺口。忽略旧的 `sources/prior_research.md`。用户要求延续研究时，在独立初判之后才按 `references/research_memory.md` 回查指定资料。研究对象、时间、版本或分母发生变化时另立问题，逐项重新取证。

按课题从学术论文、关键人物、头部企业、政策标准、市场数据、券商与投行研报、案例等方向选择有效来源。优先查能区分竞争性解释的原始材料，必要时增加其他方向，含反方检索。产出（写入 `sources/stage2_survey.md`）：
- 只列出适用的来源与案例清单，正反结果均保留。券商研报候选清单至少记录机构、分析师、报告类型、覆盖对象、发布日期、预测期、关键假设、原始链接/页码、访问限制、利益冲突披露和可用于验证的论点；最终实际采用的研报在阶段五从章节元数据聚合到 `data/broker_report_list.csv`。
- 初步重要发现、争议点、资料缺口（同步填 `evidence/research_gaps.md`）。
- 关键论文/人物/企业尽量读一手原文（WebFetch）。
- 券商评级、目标价、盈利预测和市场空间测算仅作为机构观点；研报转引的数据尽量回溯财报、政策、标准或原始数据库。完整研报通常为 B 级，转载摘要降为 C 级，来源不明的聚合页仅作 D 级线索。不得绕过付费墙或传播未授权全文。
- **模型分级**：若 Agent 工具支持为子代理指定模型，本阶段的并行检索子代理可用轻量模型（发现型任务对推理深度要求低）；阶段四分章深研保持主力模型。
→ 完成后调用状态机 `advance`；仅当返回 `needs_confirmation` 时确认。

## 阶段三 · 论证地图与正式大纲（基于调研，非预设）
对影响决策的分歧，按 `references/analysis_review.md` 在交付约定的 `analysis_plan` 中登记竞争性解释和预期观察。保留 `cross_source_review`。有事先约定的数值标准时，按 `references/source_comparison.md` 登记 `decision_rule`，写清对象、时间和分母。复杂因果问题拆成 `subquestions`，随研究卡下发。

决策需要解释运行过程或追查根因时，在对应 D 项登记 `focus` 为 `mechanism` 或 `root_cause`。研究卡分派起始条件、过程和结果，综合时为观察标注 `stage`、`method`，另写 `verification`。按 `references/analysis_review.md` 核实能区分不同解释的过程记录或对照观察。只有时间先后或单方自述时保留未决，说明缺口和验证方法。
从启动记录逐项分配必答问题到章节，离开大纲阶段前将章节和题号写入 `sources/delivery_brief.json` 的 `p0_questions`，按 `references/research_quality.md` 下发给研究者。计划模式在大纲确认时一并处理待定取舍，将用户修正同步到启动记录、大纲和检索任务。
先按 `references/local_tools.md` 选择工具。已保存的长资料用 `read_source.py` 定位，缺少正文时核对原页或另找来源。多图复用同一关系时由主笔维护课题内的图形模型，并把视图 ID 分配给相关章节。需要可编辑图稿时对已核对的成稿运行 `export_diagrams.py`。
标准和深度报告按 `references/report_visuals.md` 逐章分配图解任务。摘要选能解释核心判断的总览，关键差异、流向、增减、趋势与行动分支在对应章节就近配图，避免重复。先让研究者在草稿中交付带来源的图题及原表，确认统计口径、单位与适用范围。资料不足时明示缺口，不凑图。
涉及供应和交付、权限与业务执行、多角色交互、原因与结果时，优先按同一份章节原表生成产业链图、架构图、时序图或因果图。先写明每张图要回答的问题，逐个核对箭头与证据。只选择有助于理解本章的图。
超出内嵌图范围的关系、架构、流程、时间轴、象限或竞争格局另行规划 Diagram Design 图，独立制图通常每章不超过 2 张；记录 `fig_id / visual_type / size / detail / profile / source_ids / supports_claim_ids`。简单关系保留 Mermaid 或正文，不机械制图。
先产出 `sources/stage3_argument_map.yaml`：研究问题、一句话答案、总论点、关键分论点、分论点依赖关系、所需正反证据、承载章节与决策含义。再据此产出三级大纲 `sources/stage3_outline.md`。**不默认套用固定 13 章**；历史、人物、政策、企业等材料只有在支撑核心论点时才独立成章，否则放进最相关章节或证据附件。每章列出：读者问题、一句话结论、在总论证中的作用、依赖/交给相邻章节的问题、交付形态、所需正反证据、预期图表与截图。大纲必须是调研结果，不是预设答案的包装。
**检索任务类型化**：大纲定稿时为每章编译类型化检索任务清单（写入 `sources/stage3_search_tasks.yaml`，随研究卡下发）：`explore`=章节探索、`refute`=反方/局限/失败案例检索、`pin`=必引原文定向锁定（回到提出方法、数据集、指标的一手来源，不引二手转述）。每条任务带 `task_id / focus / 预期证据`，阶段四登记进章节 `search_tasks` 并回填状态；未完成的 refute 任务终检给补研建议。确实无反证也是合法结果，记录查询即可，不得虚构反证。
→ 完成后调用状态机 `advance`；仅当返回 `needs_confirmation` 时确认。若返回 `stop`（计划模式），在此停止，不得进入阶段四。

## 阶段四 · 分章深研（派 researcher 子代理）

**宿主没有子代理时（单执行者模式，见 `.codex/skills/deep-research-work/SKILL.md`）**：调度方自己按研究卡逐章执行 researcher 契约，重课题一章一个会话，用 `next-chapter` 恢复；不得因上下文压力把章节写成摘要，宁停不压缩。证据与复核要求不变。
进入本阶段时，先从正式大纲提取全部 `chNN`，运行：
`uv run python tools/workflow_policy.py register-chapters --root <项目名> --chapter ch01 --chapter ch02 ...`。
若任务中断，先运行 `next-chapter`；`chapter_progress` 中已为 `completed` 且配对 `.md`/`.meta.json` 仍存在的章节必须跳过，不得重复调研。

对每一章：
1. 先写「研究卡」（可基于 `templates/research_card.md`），读取 `references/research_quality.md`；预先登记问题 ID 与验收条件，让研究者回填问题覆盖、检索结果和原文定位；研究卡同时下发阶段三编译的 explore/refute/pin 检索任务，由研究者登记进 `.meta.json.search_tasks` 并回填状态；核心结论可在 `.meta.json` 标 `priority: P0`（P0 声明必须有 A/B 级来源背书，终检强制）。
   调度方须在并行派发前预留全局唯一的所有截图与 Diagram Design `fig_id`，避免子代理碰撞。
2. 派发前运行 `workflow_policy.py chapter --root <项目名> --chapter <chNN> --status in_progress`。主模型负责核心判断。仅在获授权且适合拆分时，使用 `researcher` 处理独立取证任务。单人执行时遵守同一证据标准。**每个 researcher 的 prompt 必须前置：「先读 `data/glossary.md`，用本章对应的义项。新增用语及原文位置交主笔核定，不自行修改共享表」**，并告知本章涉及的术语条目。子代理同时产出 `report/_draft_<chNN>_<slug>.md`（只含读者正文）与同名 `.meta.json`（数据点、截图、争议、缺口）。正文使用内联源标签 `[[SRC|...]]`（见 researcher 契约）。在论断旁内联必要的证据局部，复核用的整页截图按研究卡格式给出普通链接（详见 researcher 契约）。派发的 researcher 受其契约熔断约束（连续 3 轮检索无新可验证来源或进展即返回 `verified:false` + 已查清单）；若子代理返回未验证，据返回决定升级检索策略、换维度、转资料缺口或标 `failed`，**不得原样重派同一维度**——这正是 `max_chapter_attempts` 兜底要防的空转。
3. 两个文件完成后运行 `workflow_policy.py chapter ... --status completed`。工具会验证配对文件存在；失败章节标记 `failed`，保留错误并从 `next-chapter` 继续。
4. 收齐所有章节草稿；只有 `next_incomplete_chapter=null` 才能推进到阶段五。
→ 完成后调用状态机 `advance`。

## 阶段五 · 确定性组装 + 总编辑
0. **综合前补研轮**　保留 `discovery_review`，先运行 `uv run python tools/inquiry.py --root <项目名> --drafts`。它同时执行缺口扫描。按 `references/adaptive.md` 选择可能改变行动的问题，必要时重开受影响章节。按 `references/discovery.md` 逐条处理 `follow_up`，必答题优先于旧缺口等级。核实 `signals` 的差异和约束，按现有预算更换来源补研，再运行一次。只有原始事实能解除缺口。无法继续时记录限制，按原状态给出有条件的行动。读 `evidence/research_gaps.md`、各章 `gaps` 与 `data/quality_scorecard.json`（若已有），只挑可能改变章节结论或总论点的缺口补研；补到的证据回写章节草稿与 `.meta.json`，补不到的 P0 题要写入 `decision_response` 并保留证据边界。不做与结论无关的扩展检索。
保留 `evidence_policy`、`semantic_review` 和 `cross_source_review`。同时查找反对所选解释的原文，保留该解释时用 `counterevidence` 说明理由。有门槛的题逐条填写 `measure` 或 `context_only`。可比记录跨越门槛或独立事实不足时保留未决。分析观察填写 `kind`，区分事实、来源自述、研究判断与待验证假设。对已登记的分析问题，按 `references/analysis_review.md` 汇总 `data/analysis_review.json`，在综合摘要逐题放置 `<!-- analysis:D1 -->`。有子问题时用 `addresses` 绑定观察，逐项写 `checks`。把首要决策放在摘要开头。证据不足就说明未决原因，禁止按来源票数选答案。
先按 `references/report_delivery.md` 完成并核证 `report/_synthesis.md`：按必答问题逐题写判断、为什么、证据边界（含改变判断的信号），`merge.py` 会校验结构。逐条处理摘要复核提示，核对比较指标、主体定义、反证范围和结论边界。

运行 `uv run python tools/terminology.py --root <项目名> --drafts`。先处理明确冲突，再核对待审译法和图中文字。需要改动结论时同步核查原文和章节元数据。

1. 运行 `uv run python tools/merge.py <项目名> --require-meta --require-synthesis --depth <档位> ...`，把所有草稿中的源标签按 URL 去重并分配全局 `[n]`，生成 `data/citations.csv`、`data/chapter_meta.json`、`data/claim_ledger.json` 与 `report/_assembled_report.md`。声明账本冻结编辑前的声明—证据关系以及数字、日期、实体、确定性和限制条件锚点。
2. 运行 `uv run python tools/aggregate_meta.py --root <项目名> --dry-run` 校验 schema v2、ID 引用和数值限定字段；通过后再用 `--force` 聚合 `source_data.csv`、`broker_report_list.csv`、`diagram_manifest.csv` 与 evidence 矩阵。随后运行 `uv run python tools/diagram_assets.py <项目名>/data/diagram_manifest.csv --root <项目名> --validate-only`。券商研报来源在 meta 中使用 `source_type=broker_report`，并按券商研究所设置 `independence_group`；聚合器会先备份旧 CSV，再原子替换。不要从读者正文反向解析内部数据，也不得用结论文本充当支撑证据。
3. **图表审阅**：对每张关键分析图或比较表逐张回答三个问题：各列是否同口径可比；图中的关系有没有来源依据；读者看完能得出什么判断。答不出的图退回重做或改成表格，不得保留"看起来专业"的图。
   保留新课题的 `editorial_review`。总编辑动笔前和完成后，主笔分别运行 `uv run python tools/independent_review.py --root <项目名> --editorial`，逐题核对答案、依据与边界，按 `references/independent_review.md` 处理仍需说明的原句。
4. 派发 `report-editor` 总编辑代理。它读取组装稿、argument map、大纲和术语表，只做重组、压缩、去重和语言编辑，**不得搜索或新增事实、数字、来源、案例与引用编号**，输出 `report/research_report.md`。
   若宿主有 no-ai-style-writing，只传适用的中文写作规则，编辑代理权限不变。由主笔在编辑后按 `references/optional_skills.md` 运行可选的表达检查。对可比较的分组数据和有缺失的二分类样本，主笔在引用编号确定后按原始计数登记 `data/rate_checks.json`，用 `tools/rate_checks.py` 检查正文采用的比例。没有原始计数时写清缺口。
5. 总编辑必须保留各章草稿里已内联的图片在其支撑论断附近，不得把图片集中移到附录或报告末尾。
6. 运行：
   `uv run python tools/qc.py --root <项目名> --report <项目名>/report/research_report.md --citation-baseline <项目名>/report/_assembled_report.md --claim-ledger <项目名>/data/claim_ledger.json --skip-links --depth <档位>`
   修复残留源标签、生产过程文字、超长句段、重复结构和引用问题。
7. 诊断检查通过后，按 `references/independent_review.md` 处理评审。4.2 新课题各档先用 `--scan` 查摘录缺口。复核表中的 `support` 要逐项填写原文位置、统计口径和依据。核对 `semantic_flags`，对照实际选中的原句填写 `qualification`。逐题在 `decisions` 中注明判断与行动用到的观察，以及仍缺哪些条件。生成表时运行 `uv run python tools/independent_review.py --root <项目名> --prepare`。有独立复核条件并获授权时由 `research-reviewer` 审阅，单人执行时如实标记 self。按 `references/synthesis.md` 先核对 `originals`、`decision_checks` 和已公开的 `boundary`。逐项处理 `challenges`，给出能区分不同解释的观察及两种结果下的选择。填写后去掉 `--prepare` 核验。有异议先按题号定向补研，更新证据或披露缺口后重新组装和复核。交付时报告评审方式。

→ 完成后调用状态机 `advance`。

## 阶段六 · 交付
1. `uv run python tools/screenshot.py <项目名>/data/screenshot_manifest.csv --root <项目名> --deadline-seconds 600` 生成真实截图与 `figures.csv`。输出仅限 `images/`，PDF 采用流式限额下载与有限退避；登录、验证码、付费墙、WAF 和资源超限分别记录，禁止绕过访问控制。失败页落明确占位并披露替代来源。
2. `uv run python tools/diagram_assets.py <项目名>/data/diagram_manifest.csv --root <项目名>` 校验静态 Diagram Design 源、导出 PNG，并合并 `figures.csv`。图必须标注“根据公开资料整理”，不得冒充原始截图；无登记图时命令安全空操作。
3. `uv run python tools/render_html.py <项目名>/report/research_report.md --root <项目名>` 生成项目 HTML。需要单文件时，按 `references/report_delivery.md` 在终检后运行 `tools/export_report.py`。
4. `uv run python tools/evidence.py --root <项目名>` 汇总证据库。
5. `uv run python tools/paper_enrich.py --root <项目名> [--mail-to 邮箱]` 验证 `data/paper_list.csv` 文献存在性并回填规范元数据（Crossref/arXiv，可选 S2）。`not_found` 只是嫌疑提示——未被学术索引收录的中文文献/白皮书会落入此类，终检只作 advisory，须人工核对。
6. `uv run python tools/qc.py --root <项目名> --citation-baseline <项目名>/report/_assembled_report.md --claim-ledger <项目名>/data/claim_ledger.json --depth <档位> --strict` 做终检。**两段式交付**：核心检查（重复/未登记引用、缺图文件、漂移 errors、占位截图、严重可读性等 errors）`exit 0` 即视为核心通过。非核心的 advisory 项（死链、链接警告、来源时效、段落级数值来源、事实标签密度等）不阻断交付，自动写入 `data/qc_debt.json` 作为已跟踪技术债。严格模式下新增数字/日期/实体、确定性或因果升级、限制条件丢失、占位截图、引用元数据缺失和严重可读性问题仍会阻止交付（它们是 errors，非 advisory）。core `exit 0` 后运行 `uv run python tools/workflow_policy.py record-debt --root <项目名>` 把债务摘要记入状态机。**死链永不阻断**——失效链接记录在 debt 清单中，Wayback 仅提供历史访问线索；有无归档不能判定来源真伪或引用是否有效。
7. 写 `<项目名>/README.md`（课题、文件结构、阅读方式、数据截止、截图说明、研究限制、更新方式）；「质检状态」一节须区分「核心通过（exit 0）」与「advisory 债务摘要（来自 qc_debt.json）」。
8. 运行 `advance` 核对当前文件。退出码 5 表示严格检查缺失、失败或已过期，按 `references/report_delivery.md` 处理。通过后交付 MD、HTML、证据矩阵与图像并披露验收结果。
→ 必须得到 `workflow_status=completed` 才算完成。advisory 债务不阻塞完成，但须在汇报中如实披露。

## 始终遵守
- 不编造；无法确认就写「暂未找到可靠公开来源」。
- 每个重要事实有来源、每个数据有口径、每个人物观点有原始出处、企业方案优先官方材料、截图真实可溯源。
- 主动搜反方观点；区分事实/观点/推测/研究判断。
- 主动检索相关券商/投行研报；把评级、目标价和预测标为机构观点，回溯其底层原始数据，并按报告生产者而非转载站计算独立性。
- 引用闭环、截图、漂移审计、可读性等核心检查以 `qc.py` `exit 0` 为准；死链、链接警告、来源时效、段落级数值来源等 advisory 项写入 `data/qc_debt.json` 异步收尾，不阻断交付（详见阶段六「两段式交付」）。
