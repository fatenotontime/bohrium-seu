---
name: nanopub-assertion-extractor
description: >
  从真实科研 PDF/文本中生成可复核的 Nanopublication 风格知识单元：把结论拆成单一可判断真假的原子断言，
  逐字绑定页级证据与字符偏移，记录来源文件 SHA-256、论文/作者/年份/版本标识，并导出契约驱动的 result.json、
  逐条 JSONL 或 RDF TriG。用于断言拆解、科研问答留证、证据定位、来源追溯、断言核验和结构化导出。
  不用于脱离原文的泛化总结、无材料观点写作或只需自由翻译的任务。
---

# Nanopublication：原子断言、证据与来源

## 目标与优先级

从**实际材料**生成若干条可独立判断真假的断言；每条均含主体、关系、客体或值、限定条件、最小充分原文证据、页级定位、来源版本和置信度依据。不得把整段摘要塞进一个断言，不得把推测写成事实，不得补造缺失字段。

优先级固定为：`/input/task.md` 的显式要求 > `/input/case.json` 的 `output_contract` > 本 Skill 默认规范。契约只改变最终序列化，不降低证据与真实性要求。

## 运行约束

- Skill 安装目录通常为 `/skills/weekly-skill`；下列命令以该目录为例。
- 读取 `/input/case.json`、`/input/task.md` 和实际材料；在 `/app/work` 工作，把最终结果放 `/app/output`。
- 预算：64 次模型请求、900 秒、单次响应 16384 token。按章节/页分批，每批立即保存；先完成契约必需的完整部分，再扩展可选导出。
- 脚本仅需 Python 3.8+ 标准库；PDF 文本层提取调用运行时已有的 `pdftotext`。OCR 使用题面提供的工具，不要求联网或安装包。

## 调用步骤

### 1. 盘点真实输入，先写可恢复的部分结果

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/inspect_case.py --input /input --work /app/work
```

阅读 `/app/work/case-plan.json`，确认 `case_id`、材料实际路径/哈希、所有嵌套 `output_contract` 出现位置。再读 `task.md`，记录问题、章节范围、目标字段与排除范围。不要依据文件名或领域标签猜论文内容。

立即创建 `/app/work/extraction.json`：`schema_version="2.0"`、真实 `case_id`、`status="partial"`、`paper` 来源字段、空 `assertions`、实际 `uncertainty` 和非空 `change_log`。同时按契约创建 `/app/output/result.json` 的可恢复骨架。发现缺字段、文本未提取或预算不足时，该文件就是诚实交付，而不是弃用输出。

### 2. 建立可回原文的分页文本

```bash
python3 /skills/weekly-skill/scripts/extract_pages.py \
  --source /input/ACTUAL_PAPER.pdf --work /app/work
```

产物为 `paper.txt`、逐页 `pages.jsonl` 和含真实源文件 SHA-256 的 `extraction-manifest.json`。检查 `warnings` 与非空页数；不要仅凭命令退出码认定内容完整。

- 返回 3 或文本页为空：使用提供的 OCR/渲染工具处理对应页，保留原始 PDF 哈希，并在 `paper.text_quality`、`uncertainty` 中记录 OCR 限制。
- 只需要指定章节时仍保留页码；读取目标页及必要前后文，不把参考文献列表当成结论证据。
- 多份材料按 `task.md` 选择主文档；若要求多文档，分别提取到 `/app/work/<source-id>/`，逐来源校验后再按契约合并，不让相同页码跨文档混淆。

### 3. 先完成任务，再组织断言

若案例是问答、核验或限定范围提取，先列出要求逐项回答的问题/字段，再为每个答案关联 `assertion_ids`。不要为了凑断言数量抽取无关背景，也不要用规范 schema 替代案例要求的答案字段。

逐条执行 `references/assertion-evidence-rules.md`：

1. 一条断言只保留一个可独立判断的关系实例；单个因果关系本身不可再拆，因果链才拆成边。
2. 并列结果、不同条件或不同对象分别成条；数值与误差、比较基准、否定、限定、推测语气不得丢弃。
3. `quote` 是连续原文，不是翻译、改写或拼接。最小充分指既短又覆盖主体、关系及必要限定；脚本只能验证匹配，语义充分性仍须人工/Agent 判断。
4. 直接陈述为 `direct`，跨句/图表推断为 `indirect`，定义范围或方法为 `context`。相关不得改写为因果。
5. 无支撑、未报告、无法判断和冲突进入 `uncertainty`；不要为通过校验而伪造证据。未知位置填 `null`，不得填 0。

每批断言追加到 `extraction.json` 并更新 `change_log`。需要字段语义时查 `references/field-dictionary.md`；异常时查 `references/quality-and-failures.md`。

### 4. 绑定并独立复核证据

```bash
python3 /skills/weekly-skill/scripts/bind_evidence.py \
  --result /app/work/extraction.json --pages /app/work/pages.jsonl \
  --output /app/work/extraction.bound.json --audit /app/work/evidence-audit.json
python3 /skills/weekly-skill/scripts/validate_result.py \
  --result /app/work/extraction.bound.json --pages /app/work/pages.jsonl \
  --report /app/work/validation.txt
```

- `exact`：原文精确匹配；`normalized`：仅修复 Unicode 兼容字符、断行连字符和空白。
- `not_found`、`page_mismatch`、`ambiguous` 或缺失唯一偏移必须修正，或将断言转为不确定项。规范化匹配要保留 `offset_basis=normalized_page_text`，不能冒称逐字符原文匹配。
- 校验器再次检查页码、匹配记录、受控词表、重复/复合断言、来源哈希和答案回链。退出非零时不得宣告完成。

### 5. 按真实 output_contract 输出

无 `output_contract` 时，将通过校验的规范结果写为 `/app/output/result.json`。有契约时：

1. 逐字保留契约要求的字段名、层级和类型，且顶层必须有真实 `case_id`。
2. 将规范结果映射到契约的主结果/答案/证据/状态字段；仅在契约允许且不过度重复时附加完整 `nanopublication` 对象。
3. 保留所有必需字段的诚实空值与原因，不因字段缺失而编造内容。详细映射见 `references/runtime-and-contract.md`。

```bash
python3 /skills/weekly-skill/scripts/check_contract.py \
  --case /input/case.json --result /app/output/result.json
```

退出 2 表示契约形式未被脚本识别，必须人工逐字段复核，不能当作预检通过。

### 6. 可选但推荐：导出可复用知识单元

```bash
python3 /skills/weekly-skill/scripts/export_nanopub.py \
  --result /app/work/extraction.bound.json --out-dir /app/output
```

生成 `nanopubs.jsonl`（每行一条完整断言）和 `nanopubs.trig`（Nanopublication Head/Assertion/Provenance/PublicationInfo 四图）。URI 由源哈希、`case_id` 和断言 ID 确定；没有外部实体标识时保留标签，不伪造全局 URI。映射与边界见 `references/nanopub-export.md`。

## 状态与异常

`status` 仅取 `success`、`partial`、`unable`、`refused`。`success` 表示约定范围已完成且校验通过，不表示论文结论为真。`partial` 必须在 `status_reason` 写明未完成范围、已完成文件与人工接管位置；材料缺失/无法读取为 `unable`；任务越界或要求编造时才用 `refused`。扫描件、跨图表证据、冲突、缺字段等处理矩阵见 `references/quality-and-failures.md`。

## 最小示例（合成，非正式案例）

`assets/example-paper.txt` 是两页合成文本；`assets/example-output.json` 展示 3 条原子断言、答案回链、真实文件哈希和逐字页级绑定。可复现：

```bash
python3 scripts/extract_pages.py --source assets/example-paper.txt --work /tmp/nanopub-demo
python3 scripts/validate_result.py --result assets/example-output.json --pages /tmp/nanopub-demo/pages.jsonl
python3 scripts/export_nanopub.py --result assets/example-output.json --out-dir /tmp/nanopub-demo/export
```

`assets/example-corpus.json` 含 20 条合成断言，覆盖全部关系类型、条件/否定/推测、图表与冲突证据；配套文本为 `assets/example-corpus-paper.txt`。它们仅用于接口演示与脚本测试，不是平台正式案例答案。

## 依赖、测试与限制

- 必需：运行时 Python 3.8+；PDF 原生文本提取需 `pdftotext`。其余脚本只用标准库。
- 自测：`python3 tests/run_tests.py`。测试全部使用合成夹具，覆盖正常流程及非逐字证据、错页、复合断言、契约缺字段等失败路径。
- 脚本不能自动判断断言是否真正原子、证据是否语义充分或科学结论是否正确；这些必须由 Agent 对照原文完成。
- 未渲染图/表时不能声称读取了图中数值；OCR 文本不能冒称原生文本；规范 JSON 不自动等价于经可信时间戳/签名发布的正式 Nanopublication。
