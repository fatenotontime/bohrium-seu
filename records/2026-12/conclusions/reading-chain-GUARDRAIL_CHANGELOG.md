# 护栏实施记录（2026-12-09）

依据 `analysis/REPORT.md` §4。落点：**原地改发布版**；范围：**全做（含 §4.3）**。
改动前原包备份：`pre-guardrail-backup/`（三个包完整副本，可回退）。

## 改了什么（逐文件）

### Reading 01 · v0.1.1
| 文件 | 改动 |
|---|---|
| `scripts/r01_layout.py` | 纯空白文本块改判 `excluded_nontext`（signal `whitespace_only_text`），不再算 `included` |
| `scripts/r01_validate.py` | `included_text_not_empty` 由硬失败降为**警告**；字符对账恒等仍是主丢失门 |
| `scripts/self_check.py` | 门失败打印 stderr 时防 GBK 崩溃 |
| `SKILL.md` | 记录空白块/对账护栏 |

**效果**：B03 PDF 由 `fail`（1 个空格块）→ `pass`；`text_not_silently_lost` 仍 `source=53465=included 52231+excluded 1233, unaccounted=0`。

### Reading 10 · v0.1.2
| 文件 | 改动 |
|---|---|
| `scripts/r10_common.py` | `normalize_text` 前置 `_repair_font_glyphs`（`Ĳ→(`、Symbol 私用区 U+F020..F07E→ASCII）；新增 `FONT_GLYPH_REPAIRS` |
| `scripts/r10_gate.py` | schema 检查缺 `jsonschema`/找不到 schema 时记 **warn**（结论 `partial`），不再 `info` 后通过 |
| `scripts/self_check.py` | GBK 崩溃修复 |
| `references/glyph-repair.md` | 新增：字形损坏说明与映射 |
| `tests/test_glyph_guardrail.py` | 新增：**接受正确修复 + 拒绝编造** 回归 |
| `SKILL.md` | 记录字形修复/禁止静默降级/保留正确拦截 |

**效果**：`g(r)=2.0…` 类正确引文现在能逐字匹配（之前被判编造）；编造数字/措辞仍被拒；缺 jsonschema 时降 `partial` 而非假通过。

### Reading 15 · v0.1.1
| 文件 | 改动 |
|---|---|
| `scripts/r15_common.py` | 同 R10 的字形修复前置 |
| `scripts/r15_handoff.py` | **新增**：10→15 handoff 入包（默认脚本目录改为包内 `scripts/`） |
| `scripts/self_check.py` | GBK 崩溃修复 |
| `references/glyph-repair.md` | 新增 |
| `tests/test_glyph_guardrail.py` | 新增 |
| `SKILL.md` | 记录 handoff 入包/字形修复 |

**效果**：10→15 包内可串（handoff 106/106 locators 覆盖 → chained init 消费 98 建议）；R15 全链 `check PASS 105/0`。

## 回归结果（guardrailed 包）
- R01 run+validate：`success / pass`，166 块全覆盖，对账 0 未解释。
- R10 assemble+gate：`success`，106 证据定位、30 claim、9 KI。
- R15 handoff→chained init→build→query→check：`PASS`，105 检查 0 失败。
- 字形回归测试：R10/R15 均 `PASS`；编造仍拒。
- 三个 `self_check.py`（无输入）导入全通过。
- manifest 逐文件 hash/bytes 与磁盘一致；zip 解包后回归测试、self_check、R01 端到端均通过。

## 没做 / 受限
- §4.3 里"合并/收敛 info:skipped"未大改结构——保留 `info` 仅用于真正的说明性项（如 source.sha256 记录），降级类已改 warn。
- R10"一步到位 vs 强制 scaffold"未改流程（那是能力/用法问题，非确定性护栏）；未误删 scaffold 路径。
- 未在多种 PDF 字体/版式上大规模回归（仅 B03/B04 两个真实 PDF + 合成用例）。建议后续扩样。
- `self_check.py` 向子进程传非 ASCII 路径时，GBK 控制台下路径可能被 `?` 化（独立于本次崩溃修复的既有 Windows 问题）；已避免在本轮报告混入，但未改其路径编码逻辑。
