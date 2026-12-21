#!/usr/bin/env python3
"""Offline, standard-library JSONL quality checks for source datasets.

This is a lightweight contract checker, not a JSON Schema implementation. It
never imports or executes code from a dataset or contract and never accesses
the network.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


REPORT_VERSION = "1.0"
SUPPORTED_CONTRACT_VERSION = "1.0"
MISSING = object()
FIELD_TYPES = {"string", "integer", "number", "boolean", "object", "array"}
TOP_LEVEL_KEYS = {"contract_version", "source_id", "example_only", "record_rules", "quality_rules"}
RECORD_RULE_KEYS = {"id_path", "fields"}
FIELD_RULE_KEYS = {"type", "required", "nullable", "nonempty", "minimum", "maximum", "enum"}
QUALITY_RULE_KEYS = {
    "min_records",
    "max_invalid_rate",
    "max_duplicate_rate",
    "max_missing_rates",
    "max_null_rates",
    "max_empty_string_rates",
    "max_missing_rate_increases",
    "max_null_rate_increases",
    "max_empty_string_rate_increases",
    "critical_fields",
    "max_count_drop_rate",
}


class ValidationError(Exception):
    """A safe-to-report configuration or input error."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _strict_object(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("duplicate_json_key", "JSON contains a duplicate object key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ValidationError("non_finite_number", "JSON contains NaN or Infinity")


def strict_json_loads(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_strict_object, parse_constant=_reject_constant)
    except ValidationError:
        raise
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValidationError("invalid_json", "Input is not valid strict JSON") from exc


def read_json_file(path: Path, label: str) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValidationError("io_error", "Cannot read " + label + " file") from exc
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValidationError("invalid_utf8", label + " file is not UTF-8") from exc
    return strict_json_loads(text)


def _is_finite_number(value: Any) -> bool:
    return type(value) in (int, float) and (type(value) is int or math.isfinite(value))


def _check_keys(value: Any, allowed: set, required: set, where: str) -> Dict[str, Any]:
    if type(value) is not dict:
        raise ValidationError("invalid_config", where + " must be an object")
    unknown = set(value) - allowed
    missing = required - set(value)
    if unknown:
        raise ValidationError("unknown_config", where + " contains an unknown key")
    if missing:
        raise ValidationError("invalid_config", where + " is missing a required key")
    return value


def _valid_path(path: Any) -> bool:
    return type(path) is str and bool(path) and all(segment != "" for segment in path.split("."))


def _path_value(record: Any, path: str) -> Any:
    current = record
    for part in path.split("."):
        if type(current) is not dict or part not in current:
            return MISSING
        current = current[part]
    return current


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "string":
        return type(value) is str
    if expected == "integer":
        return type(value) is int
    if expected == "number":
        return _is_finite_number(value)
    if expected == "boolean":
        return type(value) is bool
    if expected == "object":
        return type(value) is dict
    if expected == "array":
        return type(value) is list
    return False


def _strict_json_equal(left: Any, right: Any) -> bool:
    """JSON equality that does not conflate booleans with numbers."""
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return left.keys() == right.keys() and all(_strict_json_equal(left[k], right[k]) for k in left)
    if type(left) is list:
        return len(left) == len(right) and all(_strict_json_equal(a, b) for a, b in zip(left, right))
    return left == right


def _validate_field_rule(path: str, rule: Any) -> Dict[str, Any]:
    rule = _check_keys(rule, FIELD_RULE_KEYS, {"type"}, "record_rules.fields entry")
    expected = rule["type"]
    if type(expected) is not str or expected not in FIELD_TYPES:
        raise ValidationError("invalid_config", "Field type must be a supported JSON type")
    for flag in ("required", "nullable", "nonempty"):
        if flag in rule and type(rule[flag]) is not bool:
            raise ValidationError("invalid_config", "Field flags must be booleans")
    if "nonempty" in rule and rule["nonempty"] and expected not in {"string", "object", "array"}:
        raise ValidationError("invalid_config", "nonempty is supported only for string, object, or array fields")
    for bound in ("minimum", "maximum"):
        if bound in rule and (expected not in {"integer", "number"} or not _is_finite_number(rule[bound])):
            raise ValidationError("invalid_config", "minimum and maximum require a finite numeric field")
    if "minimum" in rule and "maximum" in rule and rule["minimum"] > rule["maximum"]:
        raise ValidationError("invalid_config", "Field minimum cannot exceed maximum")
    if "enum" in rule:
        enum = rule["enum"]
        if type(enum) is not list or not enum:
            raise ValidationError("invalid_config", "enum must be a non-empty array")
        for item in enum:
            if item is None:
                if not rule.get("nullable", False):
                    raise ValidationError("invalid_config", "Null enum values require nullable=true")
            elif not _matches_type(item, expected):
                raise ValidationError("invalid_config", "Every enum value must match the declared field type")
        for index, item in enumerate(enum):
            if any(_strict_json_equal(item, previous) for previous in enum[:index]):
                raise ValidationError("invalid_config", "enum values must be unique")
    return rule


def validate_contract(contract: Any) -> Dict[str, Any]:
    contract = _check_keys(contract, TOP_LEVEL_KEYS, TOP_LEVEL_KEYS, "contract")
    if contract["contract_version"] != SUPPORTED_CONTRACT_VERSION:
        raise ValidationError("unsupported_contract_version", "Only contract_version 1.0 is supported")
    if type(contract["source_id"]) is not str or not contract["source_id"].strip():
        raise ValidationError("invalid_config", "source_id must be a non-empty string")
    if type(contract["example_only"]) is not bool:
        raise ValidationError("invalid_config", "example_only must be an explicit boolean")

    record_rules = _check_keys(contract["record_rules"], RECORD_RULE_KEYS, RECORD_RULE_KEYS, "record_rules")
    if not _valid_path(record_rules["id_path"]):
        raise ValidationError("invalid_config", "record_rules.id_path must be a non-empty dot path")
    fields = record_rules["fields"]
    if type(fields) is not dict or not fields:
        raise ValidationError("invalid_config", "record_rules.fields must be a non-empty object")
    checked_fields: Dict[str, Dict[str, Any]] = {}
    for path, rule in fields.items():
        if not _valid_path(path):
            raise ValidationError("invalid_config", "Field names must be non-empty dot paths")
        checked_fields[path] = _validate_field_rule(path, rule)

    quality = _check_keys(
        contract["quality_rules"],
        QUALITY_RULE_KEYS,
        {"min_records", "max_invalid_rate", "max_duplicate_rate"},
        "quality_rules",
    )
    if type(quality["min_records"]) is not int or quality["min_records"] < 0:
        raise ValidationError("invalid_config", "min_records must be a non-negative integer")
    for key in ("max_invalid_rate", "max_duplicate_rate", "max_count_drop_rate"):
        if key in quality:
            value = quality[key]
            if not _is_finite_number(value) or not 0 <= value <= 1:
                raise ValidationError("invalid_config", key + " must be a finite rate from 0 to 1")
    rate_maps = {
        name: quality.get(name, {})
        for name in (
            "max_missing_rates",
            "max_null_rates",
            "max_empty_string_rates",
            "max_missing_rate_increases",
            "max_null_rate_increases",
            "max_empty_string_rate_increases",
        )
    }
    for name, rate_map in rate_maps.items():
        if type(rate_map) is not dict:
            raise ValidationError("invalid_config", name + " must be an object")
        for path, limit in rate_map.items():
            if path not in checked_fields:
                raise ValidationError("invalid_config", name + " may reference only declared fields")
            if not _is_finite_number(limit) or not 0 <= limit <= 1:
                raise ValidationError("invalid_config", "Each field-rate limit must be from 0 to 1")
    critical_fields = quality.get("critical_fields", [])
    if type(critical_fields) is not list or any(type(path) is not str for path in critical_fields):
        raise ValidationError("invalid_config", "critical_fields must be an array of declared field paths")
    if len(set(critical_fields)) != len(critical_fields):
        raise ValidationError("invalid_config", "critical_fields entries must be unique")
    for path in critical_fields:
        if path not in checked_fields:
            raise ValidationError("invalid_config", "critical_fields may reference only declared fields")
        for name in ("max_missing_rates", "max_null_rates", "max_empty_string_rates"):
            if path not in rate_maps[name]:
                raise ValidationError("invalid_config", "Every critical field requires explicit missing, null, and empty-string rate limits")

    return {
        "contract_version": contract["contract_version"],
        "source_id": contract["source_id"],
        "example_only": contract["example_only"],
        "id_path": record_rules["id_path"],
        "fields": checked_fields,
        "quality": quality,
    }


def _row_issues(record: Any, config: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    if type(record) is not dict:
        return ["record_not_object"]

    identifier = _path_value(record, config["id_path"])
    if identifier is MISSING:
        issues.append("id_missing")
    elif identifier is None:
        issues.append("id_null")
    elif type(identifier) is not str:
        issues.append("id_type")
    elif not identifier.strip():
        issues.append("id_empty")

    for path, rule in config["fields"].items():
        value = _path_value(record, path)
        if value is MISSING:
            if rule.get("required", True):
                issues.append("required_missing:" + path)
            continue
        if value is None:
            if not rule.get("nullable", False):
                issues.append("null_not_allowed:" + path)
            continue
        expected = rule["type"]
        if not _matches_type(value, expected):
            issues.append("type_mismatch:" + path)
            continue
        if rule.get("nonempty", False):
            if (type(value) is str and not value) or (type(value) in (dict, list) and not value):
                issues.append("empty_value:" + path)
        if expected in {"integer", "number"}:
            if "minimum" in rule and value < rule["minimum"]:
                issues.append("below_minimum:" + path)
            if "maximum" in rule and value > rule["maximum"]:
                issues.append("above_maximum:" + path)
        if "enum" in rule and not any(_strict_json_equal(value, item) for item in rule["enum"]):
            issues.append("enum_mismatch:" + path)
    return issues


def _open_jsonl(path: Path) -> Iterable[Tuple[int, Optional[Any], Optional[str]]]:
    try:
        stream = path.open("rb")
    except OSError as exc:
        raise ValidationError("io_error", "Cannot read data file") from exc
    with stream:
        line_number = 0
        while True:
            try:
                raw_line = stream.readline()
            except OSError as exc:
                raise ValidationError("io_error", "Error while reading data file") from exc
            if raw_line == b"":
                break
            line_number += 1
            try:
                text = raw_line.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                yield line_number, None, "invalid_utf8"
                continue
            if not text.strip():
                yield line_number, None, "blank_line"
                continue
            try:
                yield line_number, strict_json_loads(text), None
            except ValidationError as exc:
                yield line_number, None, exc.code
        if line_number == 0:
            raise ValidationError("empty_batch", "JSONL data file contains no records")


def _rate(numerator: int, denominator: int) -> Optional[float]:
    return (numerator / denominator) if denominator else None


def validate_data(data_path: Path, config: Dict[str, Any], baseline: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    records_seen = 0
    parsed_objects = 0
    structurally_valid = 0
    accepted_records = 0
    duplicate_excess = 0
    row_issues: List[Dict[str, Any]] = []
    seen_ids = set()
    field_counts: Dict[str, Dict[str, int]] = {
        path: {"missing_count": 0, "null_count": 0, "empty_string_count": 0}
        for path in config["fields"]
    }

    for line_number, record, parse_error in _open_jsonl(data_path):
        records_seen += 1
        if parse_error is not None:
            row_issues.append({"line": line_number, "rules": [parse_error]})
            continue
        if type(record) is dict:
            parsed_objects += 1
            for path, counts in field_counts.items():
                value = _path_value(record, path)
                if value is MISSING:
                    counts["missing_count"] += 1
                elif value is None:
                    counts["null_count"] += 1
                elif type(value) is str and not value.strip():
                    counts["empty_string_count"] += 1
        issues = _row_issues(record, config)
        if type(record) is dict and not issues:
            structurally_valid += 1
        if type(record) is dict:
            identifier = _path_value(record, config["id_path"])
            if type(identifier) is str and identifier.strip():
                if identifier in seen_ids:
                    duplicate_excess += 1
                    issues.append("duplicate_id")
                else:
                    seen_ids.add(identifier)
        if not issues:
            accepted_records += 1
        else:
            row_issues.append({"line": line_number, "rules": issues})

    invalid_records = records_seen - accepted_records
    invalid_rate = _rate(invalid_records, records_seen)
    duplicate_rate = _rate(duplicate_excess, records_seen)
    fields_report: Dict[str, Any] = {}
    for path, counts in field_counts.items():
        fields_report[path] = {
            **counts,
            "denominator": parsed_objects,
            "missing_rate": _rate(counts["missing_count"], parsed_objects),
            "null_rate": _rate(counts["null_count"], parsed_objects),
            "empty_string_rate": _rate(counts["empty_string_count"], parsed_objects),
        }

    checks: Dict[str, Any] = {}
    quality = config["quality"]
    checks["min_records"] = {
        "status": "passed" if accepted_records >= quality["min_records"] else "failed",
        "actual": accepted_records,
        "limit": quality["min_records"],
        "denominator": "accepted_records",
    }
    for name, actual, denominator in (
        ("max_invalid_rate", invalid_rate, records_seen),
        ("max_duplicate_rate", duplicate_rate, records_seen),
    ):
        limit = quality[name]
        checks[name] = {
            "status": "not_evaluated" if actual is None else ("passed" if actual <= limit else "failed"),
            "actual": actual,
            "limit": limit,
            "denominator": denominator,
        }

    for rule_name, observed_name in (
        ("max_missing_rates", "missing_rate"),
        ("max_null_rates", "null_rate"),
        ("max_empty_string_rates", "empty_string_rate"),
    ):
        configured = quality.get(rule_name, {})
        if not configured:
            checks[rule_name] = {"status": "not_configured"}
            continue
        field_checks: Dict[str, Any] = {}
        for path, limit in configured.items():
            actual = fields_report[path][observed_name]
            field_checks[path] = {
                "status": "not_evaluated" if actual is None else ("passed" if actual <= limit else "failed"),
                "actual": actual,
                "limit": limit,
                "denominator": parsed_objects,
            }
        statuses = {item["status"] for item in field_checks.values()}
        summary_status = "failed" if "failed" in statuses else (
            "not_evaluated" if "not_evaluated" in statuses else "passed"
        )
        checks[rule_name] = {"status": summary_status, "fields": field_checks, "denominator": parsed_objects}

    for rule_name, observed_name in (
        ("max_missing_rate_increases", "missing_rate"),
        ("max_null_rate_increases", "null_rate"),
        ("max_empty_string_rate_increases", "empty_string_rate"),
    ):
        configured = quality.get(rule_name, {})
        if not configured:
            checks[rule_name] = {"status": "not_configured"}
            continue
        if baseline is None:
            checks[rule_name] = {
                "status": "not_evaluated",
                "reason": "baseline_required",
                "fields": {path: {"status": "not_evaluated", "limit": limit} for path, limit in configured.items()},
            }
            continue
        baseline_fields = baseline.get("fields")
        if type(baseline_fields) is not dict:
            raise ValidationError("invalid_baseline", "Baseline report has no valid fields section")
        field_checks = {}
        for path, limit in configured.items():
            previous = baseline_fields.get(path)
            previous_value = previous.get(observed_name) if type(previous) is dict else None
            current_value = fields_report[path][observed_name]
            if not _is_finite_number(previous_value) or current_value is None:
                status = "not_evaluated"
                increase = None
            else:
                increase = max(0.0, current_value - previous_value)
                status = "passed" if increase <= limit else "failed"
            field_checks[path] = {
                "status": status,
                "baseline_rate": previous_value,
                "current_rate": current_value,
                "increase": increase,
                "limit": limit,
                "denominator": parsed_objects,
            }
        statuses = {item["status"] for item in field_checks.values()}
        summary_status = "failed" if "failed" in statuses else (
            "not_evaluated" if "not_evaluated" in statuses else "passed"
        )
        checks[rule_name] = {"status": summary_status, "fields": field_checks}

    if "max_count_drop_rate" not in quality:
        checks["max_count_drop_rate"] = {"status": "not_configured"}
    elif baseline is None:
        checks["max_count_drop_rate"] = {
            "status": "not_evaluated",
            "actual": None,
            "limit": quality["max_count_drop_rate"],
            "denominator": "baseline.records_seen",
        }
    else:
        previous_count = baseline["counts"]["records_seen"]
        if previous_count == 0:
            checks["max_count_drop_rate"] = {
                "status": "not_evaluated",
                "actual": None,
                "limit": quality["max_count_drop_rate"],
                "denominator": "baseline.records_seen",
            }
        else:
            drop_rate = max(0.0, (previous_count - records_seen) / previous_count)
            checks["max_count_drop_rate"] = {
                "status": "passed" if drop_rate <= quality["max_count_drop_rate"] else "failed",
                "actual": drop_rate,
                "limit": quality["max_count_drop_rate"],
                "denominator": previous_count,
                "baseline_records_seen": previous_count,
            }

    failures = []
    for key, result in checks.items():
        if isinstance(result, dict):
            if result.get("status") == "failed":
                failures.append(key)
            elif key == "max_missing_rates":
                failures.extend(
                    key + ":" + path
                    for path, item in result.get("fields", {}).items()
                    if item.get("status") == "failed"
                )
    unevaluated_checks = [
        key for key, result in checks.items()
        if isinstance(result, dict) and result.get("status") == "not_evaluated"
    ]
    status = "quarantined" if row_issues or failures or unevaluated_checks else "passed"
    return {
        "report_version": REPORT_VERSION,
        "contract_version": config["contract_version"],
        "source_id": config["source_id"],
        "status": status,
        "counts": {
            "records_seen": records_seen,
            "parsed_objects": parsed_objects,
            "structurally_valid_records": structurally_valid,
            "accepted_records": accepted_records,
            "invalid_records": invalid_records,
            "duplicate_excess": duplicate_excess,
        },
        "rates": {
            "invalid_rate": {"value": invalid_rate, "numerator": invalid_records, "denominator": records_seen},
            "duplicate_rate": {"value": duplicate_rate, "numerator": duplicate_excess, "denominator": records_seen},
        },
        "fields": fields_report,
        "checks": checks,
        "record_issues": row_issues,
        "failed_checks": failures,
        "not_evaluated_checks": unevaluated_checks,
        "limitations": ["Offline structural and configured quality checks do not establish factual accuracy, provenance, permission, or completeness."],
    }


def _same_file_or_path(report_path: Path, input_path: Path) -> bool:
    try:
        if report_path.resolve(strict=False) == input_path.resolve(strict=False):
            return True
    except OSError:
        return False
    try:
        return report_path.exists() and input_path.exists() and os.path.samefile(report_path, input_path)
    except OSError:
        return False


def _atomic_write_json(path: Path, value: Any) -> None:
    if not path.parent.is_dir():
        raise ValidationError("io_error", "Report directory does not exist")
    temp_name: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=str(path.parent),
            prefix="." + path.name + ".", suffix=".tmp", delete=False,
        ) as stream:
            temp_name = stream.name
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
        temp_name = None
    except (OSError, TypeError, ValueError) as exc:
        raise ValidationError("report_write_error", "Cannot atomically write report") from exc
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def _blocked_report(code: str, message: str) -> Dict[str, Any]:
    return {
        "report_version": REPORT_VERSION,
        "status": "blocked",
        "errors": [{"code": code, "message": message}],
        "limitations": ["No dataset quality conclusion was produced."],
    }


def _load_baseline(path: Path, config: Dict[str, Any]) -> Dict[str, Any]:
    baseline = read_json_file(path, "baseline report")
    if type(baseline) is not dict:
        raise ValidationError("invalid_baseline", "Baseline report must be a JSON object")
    if baseline.get("report_version") != REPORT_VERSION:
        raise ValidationError("invalid_baseline", "Baseline report_version is unsupported")
    if baseline.get("source_id") != config["source_id"] or baseline.get("contract_version") != config["contract_version"]:
        raise ValidationError("baseline_mismatch", "Baseline source_id and contract_version must match the current contract")
    counts = baseline.get("counts")
    if type(counts) is not dict or type(counts.get("records_seen")) is not int or counts["records_seen"] < 0:
        raise ValidationError("invalid_baseline", "Baseline report has no valid counts.records_seen")
    return baseline


def run(args: argparse.Namespace) -> int:
    data_path = Path(args.data)
    contract_path = Path(args.contract)
    report_path = Path(args.report)
    baseline_path = Path(args.baseline) if args.baseline else None

    inputs = [("data", data_path), ("contract", contract_path)]
    if baseline_path is not None:
        inputs.append(("baseline", baseline_path))
    for label, input_path in inputs:
        if _same_file_or_path(report_path, input_path):
            print("blocked: report path must not refer to the " + label + " input (including hard links)", file=sys.stderr)
            return 2

    report: Dict[str, Any]
    try:
        raw_contract = read_json_file(contract_path, "contract")
        config = validate_contract(raw_contract)
        if config["example_only"] and not args.allow_example:
            raise ValidationError("example_contract_refused", "example_only contract requires --allow-example")
        baseline = _load_baseline(baseline_path, config) if baseline_path else None
        report = validate_data(data_path, config, baseline)
    except ValidationError as exc:
        report = _blocked_report(exc.code, exc.message)
        try:
            _atomic_write_json(report_path, report)
        except ValidationError as write_exc:
            print("blocked: " + write_exc.message, file=sys.stderr)
            return 2
        print("blocked: " + exc.message + " (report: " + str(report_path) + ")", file=sys.stderr)
        return 2

    try:
        _atomic_write_json(report_path, report)
    except ValidationError as exc:
        print("blocked: " + exc.message, file=sys.stderr)
        return 2
    print(
        "{}: seen={}, accepted={}, invalid={}, duplicate_excess={} (report: {})".format(
            report["status"],
            report["counts"]["records_seen"],
            report["counts"]["accepted_records"],
            report["counts"]["invalid_records"],
            report["counts"]["duplicate_excess"],
            report_path,
        )
    )
    return 0 if report["status"] == "passed" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline JSONL contract and quality checks (Python standard library only).")
    parser.add_argument("--data", required=True, help="UTF-8 JSONL input file")
    parser.add_argument("--contract", required=True, help="Strict JSON contract file")
    parser.add_argument("--report", required=True, help="Output JSON report path")
    parser.add_argument("--baseline", help="Optional previous report from the same source and contract version")
    parser.add_argument("--allow-example", action="store_true", help="Explicitly permit a contract marked example_only=true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
