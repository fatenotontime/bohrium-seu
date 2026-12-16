# OCR capability routing (candidate v0.1)

## Rule

Do not guess external OCR tool names, parameters, response fields, or success
states. The only authority is the current runtime's actual `tool_calling`
schema and `environment/resources.yaml`.

## States

| State | Meaning |
|---|---|
| `not_needed` | Every page has a usable native text layer at the diagnostic threshold. |
| `unconfirmed` | OCR may be needed, but no verified platform schema/adapter exists. No call was made. |
| `available` | A verified capability and adapter exist, but OCR was not invoked in this run. |
| `used` | An actual OCR tool was invoked and its actual response was mapped into evidence. |
| `unavailable` | OCR is needed but the environment exposes no OCR capability. |
| `failed` | An actual OCR call failed; no substitute text is invented. |
| `partial` | Only some regions were actually recognized; unreadable regions remain explicit. |

## What this Skill does

- Searches for a real resource manifest and records what it found.
- Records a local `tesseract` binary only as a local observation with
  `is_platform_tool_contract = false`.
- Writes `ocr-plan.json` as a **neutral internal description**, explicitly
  marked `not_a_platform_tool_schema`.
- Keeps unreadable pages/regions in `unreadable_regions` with
  `ocr_needed = true` and no text.
- Refuses to mark `status = success` when OCR is needed but not performed.

## What this Skill does not do

- It does not call `tesseract` just because the binary exists.
- It does not treat an image of text as extracted text.
- It does not copy conceptual OCR fields from an earlier design document.
- It does not claim a successful OCR result from a failed or unconfirmed tool.

## If a real platform OCR tool is added later

1. Read the actual tool schema and resource entry.
2. Implement a reviewed adapter that maps the actual response into new blocks.
3. Record the actual tool name/version/schema identifier and request provenance.
4. Re-run `r01_validate.py`; `ocr.status = used` requires actual evidence.
