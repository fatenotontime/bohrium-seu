---
name: citation-reconcile
description: Verify manuscript citations against source evidence, make traceable edits, and check the delivered references. Use for citation placement, source attribution, bibliography reconciliation, and evidence-limited revisions.
---

# 研究来源核验与引文一致性

## 定范围

先读任务、稿件结构和文献清单。Harbor 先读 `/input/case.json` 与题面，按原 `output_contract` 完成指定动作。工作文件放在 `/app/work`，成品和含原 `case_id` 的 `result.json` 放在 `/app/output`。有 Office 预览要求时用可用渲染工具生成并查看实际预览。只做审计的任务交发现和建议。保留原件。

## 定位和判断

1. **优先用现有工具对账。** 用编号、DOI 或原有引用字段关联正文和书目。按同一实际出版物集中处理疑点，保留已核实的条目和引用位置。使用任务提供的 Word、引文、PDF 或文本工具。只在允许联网时查出版方或数据库。题录可核实文献身份。
2. **按问题取证。** 优先看任务指定改动、被复用的结论、精确数值、因果、比较和缺引。先搜对象与指标，再读命中附近的条件、对照或定义。表格带表头、行名、单位和脚注，图看图注与对应面板。多栏、扫描或公式提取不清时，按页查看。对于文本快照，可先用 `rg -n -m 4 -C 2 -F -- "检索词" 来源文件`。找不到再换检索词或扩大到相关节。

**原始 PDF。** 先读案例提供的 `environment/resources.yaml`（如可见）并使用其中声明的 PDF 工具。按文献合并检索词，只把命中页的短上下文交给模型。可用 `python -B "$SKILL/scripts/pdf_evidence.py" paper.pdf "指标" "数值"`，它使用已安装的 pdftotext 或 PyMuPDF，每个词最多返回两处带 PDF 页码的定位窗口。未命中时换术语或查看相关页；扫描、双栏错序或表头与数据分离时，用提供的渲染工具查看命中页，按需 OCR。核对数值属于哪行、哪列及其单位和条件，仍不清楚就标待核。证据记录实际文件和 PDF 页码，表图再记编号或行列。
3. **证据就绪后直接改稿。** 一句多引按子论断各挂实际出处。核对对象、指标、数值、单位、时间和适用条件。倍数先用计算器区分总比值和相对增幅。上下限或归一化估值先核对分母、比较方向和参照对象。证据只给数值和计算假设时，只保留这两项。原样保留的数值句和表格也按此检查。二手材料写清是谁转述并引用实际读到的出版物。可支持多少就写多少，缺证则收窄、删掉未经证实的精确内容或标待核。保留已核实书目。对改动和待核记录原稿位置、来源页或节、处理结果和理由。已用证据可复用，正文和表格中复述的断言仍需检查。

## 对实际成品验收

用对应格式的工具回读最终稿，检查正文、表图注和书目。在可编辑最终稿采用方括号数字制 Markdown 时，可用以下 Python 3.8+ 标准库脚本。可选的 `--original` 提醒旧 DOI 被移除或调号，`--receipt` 生成与此次成品字节绑定的 JSON。只需对账时省去可选参数。其他格式用原生编辑工具提取或核对实际引文字段。

```sh
python -B "$SKILL/scripts/check.py" manuscript.md --original draft.md --receipt verification.json
python -B "$SKILL/scripts/check.py" manuscript.md --verify-receipt verification.json
```

`SKILL` 为实际加载目录。脚本默认返回简短 JSON，退出码 0 表示已检结构无错误，1 表示有结构问题或回执不一致，2 表示输入结构不可识别。提示项可按任务允许的重排、归并和未引用书目解释。脚本检查映射和字节，语义结论由证据裁定。发生改动后检查新成品。时间不足时先保存已完成的可用稿及可追溯的待核范围。

**最小示例（虚构）**。稿件含“报告记录了这一观察 [1]”、独立的 `## 参考文献` 标题和 `[1] 示例研究。`。运行第一条命令仅需提供 `manuscript.md`，输出包含 `"status":"pass"` 和 `"markers":1`。若引文写成 [2]，输出 `missing_reference` 并给出行号。
