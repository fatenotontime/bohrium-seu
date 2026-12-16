# 最小调用示例

以下为虚构条目，仅用于展示接口。

`draft.md`

```md
示例甲和乙{{cite:b,a}}。后文再次引用乙{{cite:a}}。
```

`references.json`

```json
{
  "a": {"display": "示例条目乙", "source": "exports.ris#record-1"},
  "b": {"display": "示例条目甲", "source": "exports.ris#record-2"}
}
```

从 Skill 根目录运行 `python scripts/reconcile.py draft.md references.json reconciled.json`。

示意正文为「示例甲和乙[1, 2]。后文再次引用乙[2]。」文献表第一条为 `b`，第二条为 `a`。每个条目带原始记录位置。`changes` 中的 `input_span` 与 `output_span` 按解码后的 Unicode 字符计数，从 0 开始，包含起点并排除终点。
