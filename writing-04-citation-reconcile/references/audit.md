# 核验计划与 Markdown 成品

本入口面向 UTF-8 Markdown 的方括号顺序编码稿。工作稿应包含要保留的正文结构和需处理的旧引用。将原始文献表原样另存，生成和复验都用 `--bibliography` 传入同一文件。原稿确无文献表时用空文件。复杂格式由 Agent 使用相应编辑工具处理，可使用相同的证据记录结构。

## 初次对账

```sh
python scripts/preflight.py draft.md bibliography.txt preflight.json
```

将原稿正文、图表注和附录放入稿件工作快照。将文末列表单独保存，每条以行首 `[n] ` 开始，保留续行。脚本识别 `[1]`、`[1, 4]`、`[1–3]` 等数字标记，输出原位置、匹配、缺失区间、歧义编号、重复编号、相同条目文本和未引用条目。相同文本用于排查，合并决定须有身份依据。工作稿中的同形数字、代码块、链接标签或其他样式由 Agent 对照原文件确认。全程先使用稿件及文献表，按报告确定需要核对的原文。

## 计划字段

| 字段 | 含义 |
| --- | --- |
| `case_id` | 原案例标识 |
| `references` | 稳定文献键到 `display` 和 `source` 的映射。保留正确条目的原显示文本，`source` 记录可回查的书目依据。发生条目修改时附 `original_display` 和 `identity_note`，两者会写入最终审计 |
| `reference_numbers` | 保留的原文献键到原编号，包括待核论断涉及的文献。映射的条目在文末保留，`cited` 记录实际是否被正文引用。纠正条目显示内容时 `original_display` 应回指原条目，`identity_note` 说明依据 |
| `removed_references` | 任务允许且有依据的原条目处置，键为原编号字符串，值为具体理由。原编号必须全部在保留或移除中有记录。新增条目从原最大编号之后分配 |
| `sources` | 来源片段 ID 到 `ref`、`file`、`locator` 的映射。每个 `file` 位于来源目录内，内容应来自实际原文或受控提取。定位应包含原文件名和物理页或节、表行标签等 |
| `claims` | 按工作稿出现顺序排列的论断及匹配决定。每项包含 `id`、`start`、`before`、`after`、`decision`、`reason` 和 `evidence` |

一句多引使用 `subclaims` 代替外层 `evidence`。每项写 `text`、`decision`、`reason`、`evidence`。为已支持的子论断分别定位摘录，即使用同一篇论文。两个不同子论断共用同一处摘录作为各自的唯一证据会被脚本拒绝。待核内容单独成项，证据可为空，并写明查过的范围。若报告原稿中已删除的无支持子论断，可用 `unsupported` 并填 `disposition: "removed"`。原错引条目的排除理由写在外层 `reason`。脚本只用支持证据生成引文。

要把引文挂在具体子句，可用 `citation_at` 指定 `after` 的插入偏移。在受支持的旧编号和正文均相同的情况下，脚本保留原位置和格式。一条改动覆盖多个原引文位置时，原样保留的子论断各填 `anchor`，按原引文位置从 0 编号，并各填依据。多个原位置需要调整时，拆成互不重叠的子句改动。若正文确有必要改写，使用 `qualified` 说明实质原因并附证据。

每条 `before` 必须原样含入该处的旧引用。计划内的 `after` 写成不含编号的成品句。证据项含 `source` 与 `quote`，前者对应 `sources` 的键，后者必须在对应提取文件中只出现一次。歧义时换用更长摘录或更精确的片段。不同来源确实共同支撑同一句时可以分别列出。所有字符位置按解码后的 Unicode 字符计数，从零开始，区间包含起点并排除终点。提取文件内的区间与原件的物理定位一起留存。

可用 `--source-inventory sources.json` 传入从独立清单或源文件明确身份记录提取的映射。键是相对于来源目录的文件路径，值如 `{"ref":"publication-key"}`。文件全篇角色已知时可加 `role`。映射的是文件实际所属出版物，文件内转述的原研究可在理由中说明。归属无法确定时记录障碍并交由人工核验，审计会标示哪些摘录有清单核对。

支撑正文的每条证据填写 `role`，已由清单给出时可沿用。实际结果或发布者自身的分析用 `direct`，转述他人成果用 `secondary`。二手证据需填写 `attribution`，应是对应成品子句中明示转述来源的字样。对于改写保留的指标原名和时间限定，把可同时在摘录和成品中找到的短术语填进 `retain.metric`、`retain.time` 数组。分离排版的指标可同时定位原始公式和能看到指标原名的片段。先核对作用范围，逐条评估术语是否直接支持主张、是否附在对应语义分句上。

对准备用证据和引文支持的论断，脚本比较去掉引文后的原句和成品文字来识别改写。改写使用的可识别百分位指标缩写均须出现于支撑摘录，可以只采用支持其中一项的结果。若摘录含可识别指标而成品完全省略这些指标，先选更聚焦的证据、拆分论断，或标待核。指标检查也识别 Unicode 下标和简易 MathML 字符节点，结果写入 `machine_checks.matched_endpoint_tokens`。时间、指标和数值的配对、单位与适用范围继续按原文核验。待核稿保留显式标识及原因，可以保留指标名，去掉无法确认的精确值。

- `supported` 表示保留或编辑后的论断有充分证据。必须提供证据。
- `qualified` 表示已将论断收窄到证据支持的范围。必须提供证据和收窄理由。
- `pending` 表示需要人工核验。可附呈现冲突或不足的证据。用 `after` 写最小待核表述，记录无证据的原始数值时放在 `before` 或理由；如任务要求保留原字样，成品须保留待核验标识。正文不为待核内容生成引用，`reference_numbers` 中已核实的文献记录仍留在文末。

待核项在 `reason` 中记录具体原因和已查范围，并填 `pending_reason`。可选值为 `citation_missing`（无引文的可核验论断）、`source_missing`（缺来源）、`candidate_unreadable`（候选位置不可读）、`evidence_not_located`（证据未定位）、`evidence_insufficient`（证据不足）、`evidence_conflict`（证据冲突）或 `tool_failure`（工具失败）。无引文的前一种情况也在 `claims` 各建原文范围明确的待核项，成品保留标识，审计记录原稿和定稿区间。

脚本对未映射的旧编号拒绝输出。普通行内代码或链接中也可能出现同形数字，当前数字制入口可能保守拒绝，需按原格式用适用工具编辑并逐处复核。篇章改动应发生在计划建立前。生成的 `audit.json` 按 `machine_checks.located_excerpts` 记录在输入的来源文本中回查过的摘录，按 `semantic_assessment` 记录 Agent 的判断。保留原件的物理位置和提取方法以供审阅。Harbor `result.json` 仍使用案例原始输出契约。

## 最小示例

以下材料为虚构示例。把「试验有益[7]。」存为 `draft.md`，把「第二组在 20 分钟后用时较短。」存为 `sources/group.txt`，把「[7] 示例试验记录。」存为 `bibliography.txt`。

```json
{
  "case_id": "example",
  "references": {
    "A": {"display": "示例试验记录。", "source": "catalog.json#A"}
  },
  "reference_numbers": {"A": 7},
  "sources": {
    "A-p1": {"ref": "A", "file": "group.txt", "locator": "示例试验记录，第 1 页"}
  },
  "claims": [{
    "id": "c1", "start": 0, "before": "试验有益[7]。",
    "after": "第二组在 20 分钟后用时较短。",
    "decision": "qualified", "reason": "原文只报告第二组指定时间点的比较",
    "evidence": [{"source": "A-p1", "quote": "第二组在 20 分钟后用时较短。",
                  "role": "direct", "retain": {"time": ["20 分钟后"]}}]
  }]
}
```

把计划存为 `plan.json`。在 Skill 目录运行 `python scripts/audit.py draft.md plan.json sources checked --bibliography bibliography.txt`，其中 `checked` 应为尚未创建的目录。示意正文为「第二组在 20 分钟后用时较短[7]。」，文末只有「[7] 示例试验记录。」。报告由 `c1` 回查原句、改写理由、摘录及其原文位置。

将 `checked` 换成最终交付目录。用同一命令加 `--verify` 读取交付文件并按原计划及来源复算成品。交付 `verification.json`，内含两份实际文件的哈希和匹配状态。修改计划时生成到另一个新目录，复验该目录后再把它作为交付目录。格式转换造成字节变化时，针对转换后的成品运行对应格式的独立对账。
