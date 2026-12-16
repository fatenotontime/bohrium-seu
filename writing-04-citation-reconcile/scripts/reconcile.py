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
