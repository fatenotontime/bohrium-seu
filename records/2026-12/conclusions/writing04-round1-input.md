你是写作04的独立审查者。审查下方冻结版本的整个 Skill，包括 SKILL.md、调用文档和全部执行脚本。这是引用管理和研究来源核验工具。方括号数字制 Markdown 是当前自动化范围，其他格式和 Harbor 只能评价本版本的说明，不假设已完成实测。
首轮独立判断。重点检验正常入口与文档一致性、改写前后指标和时间范围、证据实际出版物与二手归因、编号保全、最终稿的实际校验。找最影响正常用户的实际漏洞和可能误拦，不把普通术语命中、编号或哈希说成语义正确。请优先给至多四条明确可证伪的发现，逐条提供代码位置和最小可运行输入或输入修改、预期与现有代码推论、严重度、最小修法及其可能退化。也说明哪类边界应保留。没有工具。区分你根据代码推导的结果与尚未验证的猜测。用简体中文，勿复述源文件，结论控制在约 1200 汉字。

--- BEGIN examples\minimal.md ---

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


--- END examples\minimal.md ---

--- BEGIN references\audit.md ---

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

对 `qualified` 改写，脚本还从支撑摘录和实际改写分别提取其能识别的常用百分位剂量、浓度和效应指标缩写，要求两边集合一致。这项检查自动执行，也识别 Unicode 下标和简易 MathML 字符节点。若摘录附近含不同指标，缩小证据位置或把不同论断分开。指标无法确认时标待核。校验结果在 `machine_checks.matched_endpoint_tokens` 中，其他指标名称、时间、单位、真实对应关系和适用范围继续按原文核验。

- `supported` 表示保留或编辑后的论断有充分证据。必须提供证据。
- `qualified` 表示已将论断收窄到证据支持的范围。必须提供证据和收窄理由。
- `pending` 表示需要人工核验。可附呈现冲突或不足的证据。用 `after` 写最小待核表述，记录无证据的原始数值时放在 `before` 或理由；如任务要求保留原字样，成品须保留待核验标识。正文不为待核内容生成引用，`reference_numbers` 中已核实的文献记录仍留在文末。

待核项在 `reason` 中记录具体原因和已查范围，并填 `pending_reason`。可选值为 `citation_missing`（无引文的可核验论断）、`source_missing`（缺来源）、`candidate_unreadable`（候选位置不可读）、`evidence_not_located`（证据未定位）、`evidence_insufficient`（证据不足）、`evidence_conflict`（证据冲突）或 `tool_failure`（工具失败）。无引文的前一种情况也在 `claims` 各建原文范围明确的待核项，成品保留标识，审计记录原稿和定稿区间。

脚本对未映射的旧编号拒绝输出。合法的同形文本、嵌套引用和复杂保留条件按原格式用适用工具编辑，并逐处复核。篇章改动应发生在计划建立前。生成的 `audit.json` 按 `machine_checks.located_excerpts` 记录在输入的来源文本中回查过的摘录，按 `semantic_assessment` 记录 Agent 的判断。保留原件的物理位置和提取方法以供审阅。Harbor `result.json` 仍使用案例原始输出契约。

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


--- END references\audit.md ---

--- BEGIN scripts\audit.py ---

import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from preflight import library_entries, reconcile_snapshot
from reconcile import MARKER_START, NUMERIC_REFERENCE, read_library, unique_object


TERMINAL_PUNCTUATION = "。！？；，.!?;,"
ENDPOINT = re.compile(
    r"(?<![A-Za-z0-9])([CEIL]C|[EIT]D|T?LD|GI)[ _-]*"
    r"(10|20|25|50|75|80|90|95|99)(?![A-Za-z0-9])", re.IGNORECASE,
)
MATH = re.compile(r"<math\b[^>]*>(.*?)</math>", re.DOTALL | re.IGNORECASE)
MATH_TOKEN = re.compile(r"<m[in]\b[^>]*>\s*([A-Za-z0-9]+)\s*</m[in]>")
PENDING_REASONS = {
    "citation_missing", "source_missing", "candidate_unreadable", "evidence_not_located",
    "evidence_insufficient", "evidence_conflict", "tool_failure",
}


def required_text(record, key):
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty text in {key}")
    return value


def source_path(source_root, file):
    path = (source_root / file).resolve()
    if source_root not in path.parents:
        raise ValueError(f"Source must resolve inside the source directory: {file}")
    return path


def read_inventory(source_root, inventory):
    if not isinstance(inventory, dict):
        raise ValueError("Source inventory must map relative files to records")
    entries = {}
    for file, record in inventory.items():
        path = source_path(source_root, file)
        role = record.get("role")
        if path in entries or role not in (None, "direct", "secondary"):
            raise ValueError(f"Duplicate source file or invalid inventory role: {file}")
        entries[path] = (required_text(record, "ref"), role)
    return entries


def find_quote(source_root, sources, library, evidence, cache, inventory, final_text):
    source_id = required_text(evidence, "source")
    source = sources.get(source_id)
    if not isinstance(source, dict):
        raise ValueError(f"Unknown source {source_id}")
    reference = required_text(source, "ref")
    if reference not in library:
        raise ValueError(f"Source {source_id} points to unknown reference {reference}")
    locator = required_text(source, "locator")
    file = required_text(source, "file")
    path = source_path(source_root, file)
    known_ref, known_role = inventory.get(path, (None, None))
    if known_ref is not None and reference != known_ref:
        raise ValueError(f"Source inventory assigns {file} to {known_ref}, not {reference}")
    if path not in cache:
        data = path.read_bytes()
        cache[path] = data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()
    body, digest = cache[path]
    quote = required_text(evidence, "quote")
    start = body.find(quote)
    if start < 0 or start != body.rfind(quote):
        raise ValueError(f"Quote must occur exactly once in source {source_id}")
    located = {
        "source": source_id, "ref": reference, "locator": locator,
        "file": path.relative_to(source_root).as_posix(), "sha256": digest,
        "span": [start, start + len(quote)], "quote": quote,
        "provenance": "inventory" if known_ref is not None else "agent",
    }
    if final_text is None:
        return located
    role = evidence.get("role", known_role)
    if role not in ("direct", "secondary") or known_role not in (None, role):
        raise ValueError(f"Missing or conflicting evidence role for {source_id}")
    located["role"] = role
    if role == "secondary":
        attribution = required_text(evidence, "attribution")
        if attribution not in final_text:
            raise ValueError(f"Secondary evidence {source_id} needs explicit attribution in final text")
        located["attribution"] = attribution
    retained = evidence.get("retain", {})
    if not isinstance(retained, dict) or retained.keys() - {"metric", "time"}:
        raise ValueError(f"Expected metric or time terms under retain for {source_id}")
    for field, terms in retained.items():
        if not isinstance(terms, list) or not terms or any(
            not isinstance(term, str) or not term.strip()
            or term not in quote or term not in final_text for term in terms
        ):
            raise ValueError(f"Retained {field} term must occur in source and final text: {source_id}")
    if retained:
        located["retained_terms"] = retained
    return located


def claims_evidence(claim, lookup, required_split):
    def locate(owner):
        items = owner.get("evidence")
        if not isinstance(items, list):
            raise ValueError("Expected an evidence array")
        final_text = claim["after"] if owner["decision"] in ("supported", "qualified") else None
        return [lookup(item, final_text) for item in items]

    parts = claim.get("subclaims")
    if parts is None:
        if required_split:
            raise ValueError("A multi-citation claim needs separate subclaim evidence")
        return [], locate(claim)
    if not isinstance(parts, list) or not parts or claim.get("evidence"):
        raise ValueError("Supply evidence under each subclaim")
    rows, support, seen = [], [], set()
    sole_evidence = set()
    for part in parts:
        text = required_text(part, "text")
        status = part.get("decision")
        if text in seen or status not in ("supported", "qualified", "pending", "unsupported"):
            raise ValueError("Duplicate subclaim or invalid subclaim decision")
        seen.add(text)
        evidence = locate(part)
        if status in ("supported", "qualified"):
            if not evidence:
                raise ValueError("A supported subclaim needs evidence")
            locations = {(item["file"], tuple(item["span"])) for item in evidence}
            if len(locations) == 1:
                location = next(iter(locations))
                if location in sole_evidence:
                    raise ValueError("Distinct supported subclaims need separately located evidence")
                sole_evidence.add(location)
            support.extend(evidence)
        if status == "unsupported" and (
            part.get("disposition") != "removed" or text in claim["after"]
        ):
            raise ValueError("An unsupported subclaim must be removed or handled as a separate pending claim")
        rows.append({
            "text": text, "decision": status, "reason": required_text(part, "reason"),
            "located_excerpts": evidence, "anchor": part.get("anchor"),
        })
    if support and (claim["decision"] == "pending" or any(row["decision"] == "pending" for row in rows)):
        raise ValueError("Separate supported and pending subclaims into different claim spans")
    return rows, support


def endpoint_tokens(text):
    text = MATH.sub(lambda match: " " + "".join(MATH_TOKEN.findall(match[1])) + " ",
                    unicodedata.normalize("NFKC", text))
    return {prefix.upper() + percentile for prefix, percentile in ENDPOINT.findall(text)}


def check_endpoint_tokens(after, evidence):
    source_tokens = set().union(*(endpoint_tokens(item["quote"]) for item in evidence))
    final_tokens = endpoint_tokens(after)
    if source_tokens != final_tokens:
        missing = ", ".join(sorted(source_tokens - final_tokens)) or "none"
        added = ", ".join(sorted(final_tokens - source_tokens)) or "none"
        raise ValueError(f"Endpoint markers differ between evidence and rewrite (missing: {missing}; unlocated: {added})")
    return sorted(source_tokens)


def insert_citation(before, after, numbers, subclaims, numbering, decision, citation_at=None):
    markers = list(NUMERIC_REFERENCE.finditer(before))
    without_markers = NUMERIC_REFERENCE.sub("", before)
    without_spaces = re.sub(r"[ \t]+(?=" + NUMERIC_REFERENCE.pattern + ")", "", before)
    without_spaces = NUMERIC_REFERENCE.sub("", without_spaces)
    unchanged = after in (without_markers, without_spaces)
    if markers and decision == "supported" and not unchanged:
        raise ValueError("Keep the original supported wording or describe the necessary correction as qualified")
    if len(markers) > 1:
        anchored = [set() for _ in markers]
        for part in subclaims:
            if part["decision"] in ("supported", "qualified"):
                anchor = part["anchor"]
                if type(anchor) is not int or not 0 <= anchor < len(markers):
                    raise ValueError("Set a zero-based anchor for each subclaim of an unchanged multi-position citation")
                anchored[anchor].update(numbering[item["ref"]] for item in part["located_excerpts"])
        if not numbers or not unchanged or any(
            not same_numbers(marker[0], keys) for marker, keys in zip(markers, anchored)
        ):
            raise ValueError("Split changes at multiple citation positions into separate claim spans")
        return before, [marker[0] for marker in markers]
    if len(markers) == 1 and numbers:
        original = markers[0]
        left, right = before[:original.start()], before[original.end():]
        if unchanged:
            marker = original[0] if same_numbers(original[0], numbers) else numeric_marker(numbers)
            return left + marker + right, [marker]
    if citation_at is None:
        citation_at = len(after.rstrip().rstrip(TERMINAL_PUNCTUATION))
    if type(citation_at) is not int or not 0 <= citation_at <= len(after):
        raise ValueError("Invalid citation_at")
    marker = numeric_marker(numbers) if numbers else "〔待核验〕"
    return after[:citation_at] + marker + after[citation_at:], [marker] if numbers else []


def numeric_marker(numbers):
    return "[" + ", ".join(map(str, numbers)) + "]"


def same_numbers(marker, numbers):
    entries = "".join(f"[{number}] Reference {number}\n" for number in numbers)
    mapping = reconcile_snapshot(marker, entries)["citations"][0]
    return (set(mapping["matched_numbers"]) == set(numbers)
            and not mapping["missing_ranges"] and not mapping["invalid_ranges"])


def check_original_entries(bibliography, original_numbers, library, removed):
    entries = library_entries(bibliography)
    originals = {entry["number"]: entry["text"] for entry in entries}
    if (bibliography.strip() and not entries) or len(entries) != len(originals):
        raise ValueError("Original bibliography needs distinct [n] entries")
    kept = {number: key for key, number in original_numbers.items()}
    if kept.keys() - originals.keys():
        raise ValueError("reference_numbers contains a number absent from the original bibliography")
    if not isinstance(removed, dict) or removed.keys() != {
        str(number) for number in originals.keys() - kept.keys()
    }:
        raise ValueError("Every omitted original bibliography number needs a removal reason")
    display = {key: record["display"] for key, record in library.items()}
    for number, key in kept.items():
        record = library[key]
        original = originals[number].replace("\r\n", "\n")
        if record["display"].split() == original.split():
            display[key] = original
            continue
        if required_text(record, "original_display").split() != original.split():
            raise ValueError(f"Original display does not match bibliography entry [{number}]")
        required_text(record, "identity_note")
    removals = [
        {"number": number, "original_display": originals[number],
         "reason": required_text(removed, str(number))}
        for number in sorted(originals.keys() - kept.keys())
    ]
    return max(originals, default=0) + 1, removals, display


def render(manuscript, plan, source_root, bibliography, inventory):
    library = read_library(json.dumps(plan["references"]).encode("utf-8"))
    sources = plan["sources"]
    claims = plan["claims"]
    if not isinstance(sources, dict) or not isinstance(claims, list) or not claims:
        raise ValueError("Expected a sources object and a nonempty claims array")
    if MARKER_START.search(manuscript):
        raise ValueError("Manuscript contains reserved citation markup")

    original_numbers = plan.get("reference_numbers", {})
    if (not isinstance(original_numbers, dict) or any(
        key not in library or type(number) is not int or number < 1
        for key, number in original_numbers.items()
    ) or len(set(original_numbers.values())) != len(original_numbers)):
        raise ValueError("reference_numbers must map existing keys to distinct positive numbers")
    numbering = original_numbers.copy()
    next_number, removals, display = check_original_entries(
        bibliography, original_numbers, library, plan.get("removed_references", {}),
    )
    inventory = read_inventory(source_root, inventory)
    ids = set()
    previous_end = 0
    output_length = 0
    fragments = []
    cache = {}
    records = []
    used_keys = set()
    for claim in claims:
        claim_id = required_text(claim, "id")
        if claim_id in ids:
            raise ValueError(f"Duplicate claim id {claim_id}")
        ids.add(claim_id)
        start = claim.get("start")
        before = required_text(claim, "before")
        after = required_text(claim, "after")
        if type(start) is not int or start < previous_end or not manuscript.startswith(before, start):
            raise ValueError(f"Claim {claim_id} is out of order, overlapping, or differs from the manuscript")
        end = start + len(before)
        unchanged = manuscript[previous_end:start]
        if NUMERIC_REFERENCE.search(unchanged) or NUMERIC_REFERENCE.search(after):
            raise ValueError(f"Unmapped numeric reference at or before claim {claim_id}")
        if MARKER_START.search(after):
            raise ValueError(f"Claim {claim_id} contains reserved citation markup")

        decision = claim.get("decision")
        if decision not in ("supported", "qualified", "pending"):
            raise ValueError(f"Unknown decision for claim {claim_id}")
        pending_reason = claim.get("pending_reason")
        if pending_reason is not None and (
            decision != "pending" or pending_reason not in PENDING_REASONS
        ):
            raise ValueError(f"Invalid pending reason for claim {claim_id}")
        markers = list(NUMERIC_REFERENCE.finditer(before))
        if pending_reason == "citation_missing" and markers:
            raise ValueError(f"Claim {claim_id} has an original citation")
        multiple_original = len(markers) > 1 or any(
            any(separator in marker[0] for separator in ",，;；–—-") for marker in markers
        )
        subclaims, evidence = claims_evidence(
            claim, lambda item, final_text: find_quote(
                source_root, sources, library, item, cache, inventory, final_text,
            ), multiple_original,
        )
        if decision != "pending" and not evidence:
            raise ValueError(f"Claim {claim_id} needs supporting evidence")
        endpoints = check_endpoint_tokens(after, evidence) if decision == "qualified" else []

        keys = list(dict.fromkeys(item["ref"] for item in evidence)) if decision != "pending" else []
        if len(keys) > 1 and not subclaims:
            raise ValueError(f"Claim {claim_id} needs separate subclaim evidence")
        for key in keys:
            if key not in numbering:
                numbering[key] = next_number
                next_number += 1
        numbers = sorted(numbering[key] for key in keys)
        used_keys.update(keys)
        final, markers = insert_citation(
            before, after, numbers, subclaims, numbering, decision, claim.get("citation_at"),
        )
        claim_start = output_length + len(unchanged)
        output_length = claim_start + len(final)
        fragments.extend((unchanged, final))
        records.append({
            "id": claim_id,
            "semantic_assessment": {
                "assessed_by": "agent",
                "decision": decision,
                "reason": required_text(claim, "reason"),
                "pending_reason": pending_reason,
                "subclaims": subclaims,
            },
            "before": before, "after": after, "input_span": [start, end],
            "output_span": [claim_start, output_length], "keys": keys,
            "citation_numbers": numbers, "markers": markers, "final": final,
            "machine_checks": {"located_excerpts": evidence, "matched_endpoint_tokens": endpoints},
        })
        previous_end = end

    tail = manuscript[previous_end:]
    if NUMERIC_REFERENCE.search(tail):
        raise ValueError("Unmapped numeric reference after the final claim")
    fragments.append(tail)
    body = "".join(fragments)
    entries = [
        {"key": key, "number": number, "display": display[key],
         "source": library[key]["source"], "cited": key in used_keys,
         **{name: library[key][name] for name in ("original_display", "identity_note")
            if name in library[key]}}
        for key, number in sorted(numbering.items(), key=lambda item: item[1])
    ]
    bibliography = "".join(f'[{item["number"]}] {item["display"]}\n' for item in entries)
    crosscheck = reconcile_snapshot(body, bibliography)
    if crosscheck["duplicate_numbers"] or any(
        citation["missing_ranges"] or citation["invalid_ranges"]
        for citation in crosscheck["citations"]
    ):
        raise ValueError("Generated manuscript and bibliography are inconsistent")
    expected_markers = [marker for record in records for marker in record["markers"]]
    if [citation["marker"] for citation in crosscheck["citations"]] != expected_markers:
        raise ValueError("Generated manuscript contains citations outside the approved edits")
    if bibliography:
        body += "\n\n## 参考文献\n\n" + bibliography
    return body, {
        "case_id": required_text(plan, "case_id"),
        "artifacts": {"manuscript": "manuscript.md", "audit": "audit.json",
                      "verification": "verification.json"},
        "citation_findings": records,
        "bibliography_findings": entries,
        "removed_original_entries": removals,
        "uncited_keys": sorted(library.keys() - used_keys),
        "pending": [
            {"id": record["id"], "reason": record["semantic_assessment"]["reason"],
             "pending_reason": record["semantic_assessment"]["pending_reason"],
             "input_span": record["input_span"], "output_span": record["output_span"]}
            for record in records
            if record["semantic_assessment"]["decision"] == "pending"
        ],
    }


def write_receipt(output, receipt):
    (output / "verification.json").write_bytes(
        (json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )


def publish(output, files):
    output.mkdir()
    created = []
    try:
        for name, data in files.items():
            target = output / name
            with target.open("xb") as handle:
                created.append(target)
                handle.write(data)
        receipt = verify_files(output, files)
        if receipt["mismatches"]:
            raise ValueError("Generated files changed before verification")
        return receipt
    except (OSError, ValueError):
        (output / "verification.json").unlink(missing_ok=True)
        for path in reversed(created):
            path.unlink(missing_ok=True)
        output.rmdir()
        raise


def verify_files(output, files):
    hashes = {}
    failures = []
    for name, expected in files.items():
        actual = (output / name).read_bytes()
        hashes[name] = hashlib.sha256(actual).hexdigest()
        if actual != expected:
            failures.append(name)
    receipt = {
        "status": "fail" if failures else "pass",
        "files_sha256": hashes, "mismatches": failures,
    }
    write_receipt(output, receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description="Render a citation edit plan and verify its source quotes")
    parser.add_argument("manuscript", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path, help="a new output directory with an existing parent")
    parser.add_argument("--bibliography", type=Path, required=True,
                        help="the unchanged original bibliography snapshot, empty if absent")
    parser.add_argument("--source-inventory", type=Path,
                        help="independent file-to-publication mappings where available")
    parser.add_argument("--verify", action="store_true", help="compare existing artifacts with the original plan and sources")
    args = parser.parse_args()
    try:
        if args.verify:
            write_receipt(args.output, {"status": "running"})
        elif args.output.exists():
            raise ValueError("Output directory already exists")
        draft_data = args.manuscript.read_bytes()
        plan_data = args.plan.read_bytes()
        plan = json.loads(plan_data.decode("utf-8-sig"), object_pairs_hook=unique_object)
        bibliography = args.bibliography.read_bytes()
        inventory = args.source_inventory.read_bytes() if args.source_inventory else None
        body, audit = render(
            draft_data.decode("utf-8-sig"), plan, args.sources.resolve(), bibliography.decode("utf-8-sig"),
            json.loads(inventory.decode("utf-8-sig"), object_pairs_hook=unique_object)
            if inventory is not None else {},
        )
        body_data = body.encode("utf-8")
        audit["sha256"] = {
            "original": hashlib.sha256(draft_data).hexdigest(),
            "plan": hashlib.sha256(plan_data).hexdigest(),
            "original_bibliography": hashlib.sha256(bibliography).hexdigest(),
            "manuscript": hashlib.sha256(body_data).hexdigest(),
        }
        if inventory is not None:
            audit["sha256"]["source_inventory"] = hashlib.sha256(inventory).hexdigest()
        report_data = (json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        files = {"manuscript.md": body_data, "audit.json": report_data}
        if args.verify:
            receipt = verify_files(args.output, files)
        else:
            receipt = publish(args.output, files)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        if args.verify and args.output.is_dir():
            try:
                write_receipt(args.output, {"status": "fail", "error": str(error)})
            except OSError:
                pass
        parser.exit(1, f"{error}\n")
    if receipt["mismatches"]:
        parser.exit(1, "Delivered files differ from the checked plan: " + ", ".join(receipt["mismatches"]) + "\n")
    print("PASS: verified final manuscript.md and audit.json; see verification.json")


if __name__ == "__main__":
    main()


--- END scripts\audit.py ---

--- BEGIN scripts\preflight.py ---

import argparse
import re
from collections import defaultdict
from pathlib import Path

from reconcile import NUMERIC_REFERENCE, write_result


ENTRY = re.compile(r"^[ \t]*\[(\d+)\][ \t]+(?=\S)", re.MULTILINE)
RANGE = re.compile(r"\s*[-–—]\s*")
GROUP = re.compile(r"\s*[,，;；]\s*")


def library_entries(bibliography):
    starts = list(ENTRY.finditer(bibliography))
    entries = []
    for index, match in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(bibliography)
        entries.append({
            "number": int(match[1]),
            "line": bibliography.count("\n", 0, match.start()) + 1,
            "text": bibliography[match.end():end].strip(),
        })
    return entries


def reconcile_snapshot(body, bibliography):
    entries = library_entries(bibliography)
    if bibliography.strip() and not entries:
        raise ValueError("No [n] bibliography entries recognized")
    by_number = defaultdict(list)
    by_text = defaultdict(list)
    for entry in entries:
        number = entry["number"]
        by_number[number].append(entry)
        by_text[" ".join(entry["text"].casefold().split())].append(number)
    catalog_numbers = sorted(by_number)

    citations = []
    used = set()
    for match in NUMERIC_REFERENCE.finditer(body):
        found = {}
        missing = []
        invalid = []
        for part in GROUP.split(match[0][1:-1].strip()):
            bounds = RANGE.split(part)
            start, end = int(bounds[0]), int(bounds[-1])
            if len(bounds) > 2 or start < 1 or end < start:
                invalid.append(part)
                continue
            cursor = start
            for number in catalog_numbers:
                if number < start:
                    continue
                if number > end:
                    break
                if cursor < number:
                    missing.append([cursor, number - 1])
                found[number] = len(by_number[number])
                cursor = number + 1
            if cursor <= end:
                missing.append([cursor, end])
        used.update(found)
        citations.append({
            "marker": match[0], "span": list(match.span()),
            "matched_numbers": list(found), "missing_ranges": missing,
            "ambiguous_numbers": [number for number, count in found.items() if count > 1],
            "invalid_ranges": invalid,
        })
    return {
        "citations": citations, "bibliography_entries": entries,
        "duplicate_numbers": [number for number in catalog_numbers if len(by_number[number]) > 1],
        "same_entry_text_at_multiple_numbers": [
            sorted(set(numbers)) for numbers in by_text.values() if len(set(numbers)) > 1
        ],
        "uncited_numbers": sorted(by_number.keys() - used),
    }


def main():
    parser = argparse.ArgumentParser(description="Map bracketed numeric citations to a bibliography snapshot")
    parser.add_argument("body", type=Path)
    parser.add_argument("bibliography", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if args.report.resolve() in {args.body.resolve(), args.bibliography.resolve()}:
        parser.error("Report must be separate from input files")
    try:
        body = args.body.read_bytes().decode("utf-8-sig")
        bibliography = args.bibliography.read_bytes().decode("utf-8-sig")
        write_result(args.report, reconcile_snapshot(body, bibliography))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()


--- END scripts\preflight.py ---

--- BEGIN scripts\reconcile.py ---

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path


KEY = r"[A-Za-z0-9][A-Za-z0-9_.:-]*"
CITATION = re.compile(r"\{\{cite:(" + KEY + r"(?:," + KEY + r")*)\}\}")
MARKER_START = re.compile(r"\{\{\s*cite\b", re.IGNORECASE)
NUMERIC_REFERENCE = re.compile(r"\[[^\S\r\n]*\d+(?:[^\S\r\n]*[,，;；–—-][^\S\r\n]*\d+)*[^\S\r\n]*\]")


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_library(data):
    library = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object)
    if not isinstance(library, dict):
        raise ValueError("Reference library must be an object indexed by stable key")
    for key, record in library.items():
        if not re.fullmatch(KEY, key) or not isinstance(record, dict):
            raise ValueError(f"Invalid reference record: {key}")
        for field in ("display", "source"):
            value = record.get(field)
            if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
                raise ValueError(f"Reference {key} needs a nonempty single-line {field}")
    return library


def reconcile(draft, library):
    numbers = {}
    changes = []
    bibliography = []
    output = []
    cursor = 0
    output_length = 0

    for start in MARKER_START.finditer(draft):
        offset = start.start()
        match = CITATION.match(draft, offset)
        if match is None:
            raise ValueError(f"Invalid citation marker at character {offset}")

        keys = list(dict.fromkeys(match[1].split(",")))
        for key in keys:
            if key not in library:
                raise ValueError(f"Unknown reference {key} at character {offset}")
            if key not in numbers:
                numbers[key] = len(numbers) + 1
                record = library[key]
                bibliography.append(dict(
                    key=key, number=numbers[key],
                    display=record["display"], source=record["source"],
                ))

        citation = "[" + ", ".join(str(i) for i in sorted(numbers[key] for key in keys)) + "]"
        preceding = draft[cursor:offset]
        output.extend((preceding, citation))
        output_offset = output_length + len(preceding)
        changes.append(dict(
            input_span=[offset, match.end()],
            output_span=[output_offset, output_offset + len(citation)],
            marker=match[0], citation=citation, keys=keys,
        ))
        cursor = match.end()
        output_length = output_offset + len(citation)

    output.append(draft[cursor:])
    return dict(
        body="".join(output), bibliography=bibliography,
        changes=changes, uncited_keys=sorted(library.keys() - numbers.keys()),
    )


def write_result(path, result):
    payload = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file:
            file.write(payload)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="Render numeric citations from stable keys")
    parser.add_argument("draft", type=Path)
    parser.add_argument("library", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.resolve() in {args.draft.resolve(), args.library.resolve()}:
        parser.error("Output must be separate from the input files")

    try:
        draft = args.draft.read_bytes()
        library = args.library.read_bytes()
        result = reconcile(draft.decode("utf-8-sig"), read_library(library))
        result["input_sha256"] = {
            "draft": hashlib.sha256(draft).hexdigest(),
            "library": hashlib.sha256(library).hexdigest(),
        }
        write_result(args.output, result)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()


--- END scripts\reconcile.py ---

--- BEGIN SKILL.md ---

---
name: citation-reconcile
description: Audit research sources and citation consistency in manuscripts. Reconcile in-text citations with the bibliography, locate primary evidence for disputed claims, and propose traceable corrections.
---

# 研究来源核验与引文一致性

用于核验论文正文、图表注和附录中的引文。交付逐处审计结果与最小改动。任务要求改稿时，再应用经核对的改动并同步引文。

## 1. 建立稿件范围

在 Harbor 先读 `/input/case.json` 和题面，确认检查范围、原始材料、目标格式和 `output_contract`。保留原稿与文献库快照，工作文件放在 `/app/work`。先让脚本或格式适用的解析器提取稿件中的引文位置和文末条目，保留正文、图表注和附录的各自位置。模型先看引文周围的论断和文件清单。证据文献留到具体核验问题确定后按需读取。

## 2. 先对账，再核对文献身份

先做双向映射。每处引文落到哪条文献，文末每条文献被哪些位置引用。列出悬空、歧义、重复编号和漏列。为已核实的原条目保留原编号，输入 `reference_numbers`，即使对应论断待核或暂时没有正文引用。遇到任务明确要求重排时记录依据。方括号数字制工作稿可用 [对账入口](references/audit.md#初次对账) 做第一遍扫描，检查同形数字和扫描边界。

从原稿单独保留原始文献表作机械对账，核验计划不能代替它。有可靠的文件归属清单时，从清单或源文件的题名、DOI 等明确身份信息建立文件到实际出版物的映射，作为计划以外的输入。同一目录下的摘录可能来自不同出版物。

再对已引用的唯一条目和待消歧条目核对身份。用 DOI、出版页或实物原文核对题名、作者、年份和版本。只有案例要求时扩展到整份文献库。每条确认的记录分配稳定键，保留旧编号及归并依据。遇到多个可能指向时，可以提前查身份帮助消歧。仅凭相似题名、作者重合或预印本关系只能提出归并候选。

## 3. 按文献集中定位证据

把待核论断按同一来源聚合，优先处理核心结论、精确数字、因果和适用范围。先用检索定位对象、条件、指标、比较对象和方向，再检查命中上下文。一句多引时，为每项子论断单独记录来源、摘录位置、判定和理由。没有定位到证据的子论断单独标明；他文类比和反证留在审计中。正文引文只来自支持对应子论断的证据。摘要和元数据的使用范围以其明确表达为准。

- **定位且可读。** 记录实际版本、原文件、物理页或节、表行或图面板，引用短摘录。表格和图片上的数字回看原页，把表头、行名、单位、比较对象和脚注一并核对。
- **找到候选但读不清。** 双栏乱序、扫描、OCR、上标或负号歧义时，回看页面或裁剪相关区域。仍有歧义时记录候选页和具体障碍，交人工核验。
- **证据未定位。** 记录搜索范围、术语和已查看材料。缺文件、证据冲突、证据不足和工具失败分别记录。按已确认的范围保存阶段成果。

顺着稿件各段快速扫一遍对账未覆盖的位置，优先找无引文的定量、因果、比较或普遍性科学主张。范围内找不到依据的，按子论断记录原位置、原因和待核状态。导语、篇章安排和作者对本文的描述可略过。

## 4. 给出最小修改建议

每处记录原论断、原引文、文献身份、可回查证据、语义判断和最小改动。正确的正文、引文位置和条目原样保留。单一元数据错误只修对应字段。证据部分支持时收窄到证据覆盖的对象、条件和结论。只有题录时保留已核实的文献记录，具体数值、细胞系或其他无法核实的主张按任务删除或显式标待核。正文可以用中性的待核说明；保留书目的理由写在审计里。引用只挂在实际获得支持的语句上。只做审计的任务交付报告和建议补丁。

对实质改写和拟判为已核实的原句，先从实际证据辨清对象、指标、时间和适用范围，再决定正文能写到哪里。在理由中记录影响结论的差别及处置。在改写处保留指标原名，改名或换算须有来源中的定义或换算依据。历史统计明确限定到来源公开时点或其明确给出的检索时点，时点无法确认时收窄或去掉数量。数值或结论只读到二手转述时，在对应子句写明实际转述者并引该来源，原研究的已核实书目照常保留。原始表格列序、单位或条件无法核清时，将精确主张标待核。

## 5. 从交付文件运行机器校验

用固定脚本回查原稿位置与文本、已定位的摘录、改动范围、正文引文和文末条目。将 **脚本核验记录** 与 **Agent 的语义判断** 分开写入报告。摘录确实出现在提取文件、引用编号对得上，以及论文证据支撑论断，是三项分别记录的事实或判断。模型复读可提出进一步核验项，最终结构验收使用脚本和实际交付文件。

方括号数字制 Markdown 使用 [生成和验收入口](references/audit.md)。将 `audit.py` 的输出目录设为实际交付目录。定稿后对同一个目录运行 `--verify` 并交付 `verification.json`；任一交付文件改动后更新计划、重新生成并重跑核验。正文和最终审计由脚本一次生成，先把理由和位置放进计划，减少事后补写。提供其他格式时重新提取实际交付文件检查双向映射，记录实际验证到的范围。

## 调用与交付

脚本依赖 Python 3.8+ 标准库。可在 Harbor 中从已加载的 Skill 目录调用论断核验入口：

```sh
python /skills/weekly-skill/scripts/audit.py /app/work/draft.md /app/work/plan.json /app/work/sources /app/work/delivery --bibliography /app/work/bibliography.txt
python /skills/weekly-skill/scripts/audit.py /app/work/draft.md /app/work/plan.json /app/work/sources /app/work/delivery --bibliography /app/work/bibliography.txt --verify
```

它输出 `manuscript.md`、`audit.json` 和 `verification.json`。本地会话从已解包的 Skill 目录定位脚本，并用本地实际路径代替 Harbor 路径。对已使用稳定键且只需编号的稿件，见 [最小编号示例](examples/minimal.md)。

脚本遇到旧稿位置或内容不吻合、来源摘录不可定位、未知键、重复 JSON 键或未映射的旧编号时返回非零状态。根据错误重新核对输入。选择任务适用的目标格式和真实交付工具，遇到材料缺失或无法完成时按案例契约保存可用产物并交代影响范围。

Harbor 中按原 `output_contract` 生成 `/app/output/result.json`，保留原 `case_id`、可编辑成品和要求的 Office 渲染预览。为逐条核验保留原输入位置、成品位置、文献条目来源、原文证据位置、改动理由和待确认项。脚本的局部 JSON 用作运行证据，案例结果的字段、类型和状态值以实际契约为准。


--- END SKILL.md ---
