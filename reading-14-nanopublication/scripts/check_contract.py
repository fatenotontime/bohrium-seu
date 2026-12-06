"""Check a case's declared result contract and optionally publish the verified JSON."""

import argparse
import json
import math
import os
from pathlib import Path
import tempfile


JSON_TYPES = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "boolean": (bool,),
    "integer": (int,),
    "number": (int, float),
    "null": (type(None),),
}


def unique_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"Duplicate JSON key: {key}")
        value[key] = item
    return value


def finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"Non-finite JSON number: {text}")
    return value


def parse(data):
    return json.loads(
        data.decode("utf-8-sig"), object_pairs_hook=unique_keys,
        parse_float=finite_float, parse_constant=finite_float,
    )


def field_schema(declaration):
    if declaration is None:
        return {}
    if isinstance(declaration, str):
        if declaration in JSON_TYPES:
            return {"type": declaration}
        return {"description": declaration}
    if isinstance(declaration, (dict, bool)):
        return declaration
    raise ValueError("Expected a field declaration, JSON Schema, or description")


def schema_for(contract):
    if isinstance(contract, dict) and (
        "$schema" in contract
        or ("properties" in contract and (contract.get("type") == "object" or "required" in contract))
    ):
        return contract

    if isinstance(contract, dict) and set(contract) <= {"fields", "description"} and "fields" in contract:
        contract = contract["fields"]

    if isinstance(contract, list):
        declarations = {}
        for entry in contract:
            if isinstance(entry, str):
                name, spec = entry, None
            elif isinstance(entry, dict):
                name = entry.get("name", entry.get("field"))
                spec = {key: item for key, item in entry.items() if key not in {"name", "field"}}
            else:
                raise ValueError("Expected a field name or named field declaration")
            if not isinstance(name, str) or not name.strip() or name in declarations:
                raise ValueError(f"Invalid or repeated contract field: {name!r}")
            declarations[name] = spec
        contract = declarations

    if not isinstance(contract, dict) or not contract or any(not key.strip() for key in contract):
        raise ValueError("Expected output_contract as a field map, field list, or JSON Schema")
    return {
        "type": "object",
        "properties": {key: field_schema(spec) for key, spec in contract.items()},
        "required": list(contract),
    }


def same_value(left, right):
    if type(left) is bool or type(right) is bool:
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same_value(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(same_value(a, b) for a, b in zip(left, right))
    return left == right


def basic_check(value, schema, path, errors, unchecked):
    if schema is False:
        errors.append(f"{path}: rejected by case schema")
        return
    if schema is True:
        return
    if not isinstance(schema, dict):
        raise ValueError(f"{path}: invalid schema")
    known = {"$schema", "$id", "title", "description", "default", "examples", "type",
             "enum", "const", "properties", "required", "items", "additionalProperties"}
    unchecked.extend(f"{path}: {key}" for key in sorted(schema.keys() - known))
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if not isinstance(kinds, list) or not kinds or any(k not in JSON_TYPES for k in kinds):
            raise ValueError(f"{path}: unknown JSON type declaration")
        value_types = tuple(kind for k in kinds for kind in JSON_TYPES[k])
        if type(value) not in value_types and not (
            "integer" in kinds and type(value) is float and value.is_integer()
        ):
            errors.append(f"{path}: expected {' or '.join(kinds)}")
            return
    if "enum" in schema and not any(same_value(value, option) for option in schema["enum"]):
        errors.append(f"{path}: value not in declared enum")
    if "const" in schema and not same_value(value, schema["const"]):
        errors.append(f"{path}: value differs from declared constant")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                errors.append(f"{path}.{name}: required field missing")
        for name, item in value.items():
            spec = properties.get(name, schema.get("additionalProperties", True))
            basic_check(item, spec, f"{path}.{name}", errors, unchecked)
    if isinstance(value, list) and "items" in schema:
        items = schema["items"]
        if isinstance(items, list):
            unchecked.append(f"{path}: tuple items")
        else:
            for index, item in enumerate(value):
                basic_check(item, items, f"{path}[{index}]", errors, unchecked)


def validate(case, result):
    if not isinstance(case, dict) or "case_id" not in case:
        raise ValueError("The case must be an object with case_id")
    if not isinstance(result, dict):
        raise ValueError("The result must be a JSON object")
    schema = schema_for(case.get("output_contract"))
    errors, unchecked = [], []
    if "case_id" not in result or not same_value(result["case_id"], case["case_id"]):
        errors.append("$.case_id: must match the original case_id")

    try:
        from jsonschema import validators
        from referencing import Registry
        from referencing.exceptions import Unresolvable
    except ImportError:
        basic_check(result, schema, "$", errors, unchecked)
        return errors, sorted(set(unchecked)), "standard_library"

    validator_class = (
        validators.validator_for(schema, default=None) if "$schema" in schema
        else validators.validator_for(schema)
    )
    if validator_class is None:
        basic_check(result, schema, "$", errors, unchecked)
        unchecked.append("$: unrecognized JSON Schema dialect")
        return errors, sorted(set(unchecked)), "standard_library"
    validator_class.check_schema(schema)
    try:
        validator = validator_class(schema, registry=Registry())
        errors.extend(
            f"{error.json_path}: {error.message}" for error in validator.iter_errors(result)
        )
    except Unresolvable as error:
        unchecked.append(f"$: schema reference unavailable locally ({error})")
    return errors, unchecked, "jsonschema"


def publish(data, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            os.replace(temp, destination)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--publish", type=Path)
    parser.add_argument("--reviewed-evidence", type=Path,
                        help="Local source review notes for this exact candidate")
    args = parser.parse_args()
    evidence = None
    published = False
    try:
        data = args.result.read_bytes()
        if args.publish and args.publish.resolve() in {args.case.resolve(), args.result.resolve()}:
            raise ValueError("Publish path must differ from the case and candidate paths")
        case, result = parse(args.case.read_bytes()), parse(data)
        errors, unchecked, engine = validate(case, result)
        if not errors and not unchecked and (args.publish or args.reviewed_evidence):
            from check_evidence import audit

            evidence = audit(case, result, data, args.case.parent, args.reviewed_evidence)
        blocked = evidence is not None and evidence["status"] == "review_required"
        if args.publish and not errors and not unchecked and not blocked:
            publish(data, args.publish)
            published = True
    except (OSError, ValueError, TypeError, AttributeError) as error:
        parser.exit(2, f"{error}\n")
    except Exception as error:
        # Schema libraries can raise their own declaration errors.
        parser.exit(2, f"Cannot validate the declared contract: {error}\n")

    print(json.dumps({
        "check": "declared_case_contract",
        "engine": engine,
        "status": "invalid" if errors else "review_required" if unchecked or blocked else "passed",
        "errors": errors,
        "unchecked": unchecked,
        "evidence": evidence,
        "published": str(args.publish) if published else None,
    }, ensure_ascii=True))
    return 1 if errors or unchecked or blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
