import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPT_DIR))
import validate_dataset  # noqa: E402


def contract_value(**overrides):
    contract = {
        "contract_version": "1.0",
        "source_id": "synthetic-source",
        "example_only": False,
        "record_rules": {
            "id_path": "id",
            "fields": {
                "name": {"type": "string", "required": True, "nullable": True},
                "beds": {"type": "integer", "required": True, "minimum": 0},
                "active": {"type": "boolean", "required": False, "nullable": True},
            },
        },
        "quality_rules": {
            "min_records": 1,
            "max_invalid_rate": 0.25,
            "max_duplicate_rate": 0.0,
        },
    }
    contract.update(overrides)
    return contract


class ValidateDatasetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / "records.jsonl"
        self.contract = self.root / "contract.json"
        self.report = self.root / "report.json"

    def tearDown(self):
        self.temp.cleanup()

    def write_contract(self, value=None):
        self.contract.write_text(json.dumps(value or contract_value(), ensure_ascii=False), encoding="utf-8")

    def invoke(self, *extra):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = validate_dataset.main([
                "--data", str(self.data), "--contract", str(self.contract), "--report", str(self.report), *extra
            ])
        return code, stdout.getvalue(), stderr.getvalue()

    def load_report(self):
        return json.loads(self.report.read_text(encoding="utf-8"))

    def test_valid_zero_null_and_chinese_are_preserved(self):
        self.write_contract()
        self.data.write_text(
            '{"id":"甲-1","name":"中文机构","beds":0,"active":null}\n'
            '{"id":"甲-2","name":null,"beds":3}\n',
            encoding="utf-8",
        )
        code, _, _ = self.invoke()
        report = self.load_report()
        self.assertEqual(code, 0)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["counts"]["accepted_records"], 2)
        self.assertEqual(report["fields"]["beds"]["missing_count"], 0)
        self.assertEqual(report["fields"]["name"]["null_count"], 1)

    def test_bad_json_duplicate_keys_nan_and_blank_lines_are_counted(self):
        self.write_contract()
        self.data.write_text(
            '{"id":"a","name":"ok","beds":0}\n'
            '{"id":"b","id":"c","name":"dup","beds":1}\n'
            '{"id":"c","name":"nan","beds":NaN}\n'
            '\n',
            encoding="utf-8",
        )
        code, _, _ = self.invoke()
        report = self.load_report()
        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "quarantined")
        self.assertEqual(report["counts"]["records_seen"], 4)
        rules = [item["rules"][0] for item in report["record_issues"]]
        self.assertIn("duplicate_json_key", rules)
        self.assertIn("non_finite_number", rules)
        self.assertIn("blank_line", rules)
        self.assertTrue(all("line" in item and "rules" in item for item in report["record_issues"]))

    def test_empty_file_is_blocked_and_reported(self):
        self.write_contract()
        self.data.write_bytes(b"")
        code, _, stderr = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("no records", stderr)
        self.assertEqual(self.load_report()["status"], "blocked")
        self.assertEqual(self.load_report()["errors"][0]["code"], "empty_batch")

    def test_missing_data_file_is_blocked_and_reported(self):
        self.write_contract()
        code, _, stderr = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("Cannot read data", stderr)
        self.assertEqual(self.load_report()["errors"][0]["code"], "io_error")

    def test_duplicate_id_and_bool_is_not_integer(self):
        self.write_contract()
        self.data.write_text(
            '{"id":"same","name":"one","beds":0}\n'
            '{"id":"same","name":"two","beds":true}\n',
            encoding="utf-8",
        )
        code, _, _ = self.invoke()
        report = self.load_report()
        self.assertEqual(code, 1)
        self.assertEqual(report["counts"]["duplicate_excess"], 1)
        self.assertIn("duplicate_id", report["record_issues"][0]["rules"])
        self.assertIn("type_mismatch:beds", report["record_issues"][0]["rules"])

    def test_invalid_utf8_is_a_line_issue(self):
        self.write_contract()
        self.data.write_bytes(b'{"id":"a","name":"ok","beds":0}\n\xff\n')
        code, _, _ = self.invoke()
        report = self.load_report()
        self.assertEqual(code, 1)
        self.assertEqual(report["record_issues"][0], {"line": 2, "rules": ["invalid_utf8"]})

    def test_missing_field_drift_differs_from_null(self):
        value = contract_value()
        value["quality_rules"]["max_missing_rates"] = {"name": 0.0}
        self.write_contract(value)
        self.data.write_text(
            '{"id":"a","name":null,"beds":0}\n'
            '{"id":"b","beds":1}\n',
            encoding="utf-8",
        )
        code, _, _ = self.invoke()
        report = self.load_report()
        self.assertEqual(code, 1)
        self.assertEqual(report["fields"]["name"]["missing_count"], 1)
        self.assertEqual(report["fields"]["name"]["null_count"], 1)
        self.assertEqual(report["checks"]["max_missing_rates"]["fields"]["name"]["denominator"], 2)

    def test_null_and_blank_strings_have_separate_quality_gates(self):
        value = contract_value()
        value["quality_rules"]["max_null_rates"] = {"name": 0.25}
        value["quality_rules"]["max_empty_string_rates"] = {"name": 0.0}
        self.write_contract(value)
        self.data.write_text(
            '{"id":"a","name":null,"beds":0}\n'
            '{"id":"b","name":"   ","beds":1}\n',
            encoding="utf-8",
        )
        code, _, _ = self.invoke()
        report = self.load_report()
        self.assertEqual(code, 1)
        self.assertEqual(report["fields"]["name"]["null_count"], 1)
        self.assertEqual(report["fields"]["name"]["empty_string_count"], 1)
        self.assertEqual(report["checks"]["max_null_rates"]["fields"]["name"]["actual"], 0.5)
        self.assertEqual(report["checks"]["max_empty_string_rates"]["fields"]["name"]["actual"], 0.5)

    def test_critical_field_requires_three_explicit_empty_value_limits(self):
        value = contract_value()
        value["quality_rules"]["critical_fields"] = ["name"]
        value["quality_rules"]["max_missing_rates"] = {"name": 0.0}
        value["quality_rules"]["max_null_rates"] = {"name": 0.0}
        self.write_contract(value)
        self.data.write_text('{"id":"a","name":"ok","beds":0}\n', encoding="utf-8")
        code, _, _ = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(self.load_report()["errors"][0]["code"], "invalid_config")

    def test_configured_field_drift_requires_matching_baseline(self):
        value = contract_value()
        value["quality_rules"]["max_null_rate_increases"] = {"name": 0.1}
        self.write_contract(value)
        self.data.write_text('{"id":"a","name":null,"beds":0}\n', encoding="utf-8")
        code, _, _ = self.invoke()
        self.assertEqual(code, 1)
        self.assertEqual(self.load_report()["checks"]["max_null_rate_increases"]["status"], "not_evaluated")

        baseline = self.root / "baseline.json"
        baseline.write_text(json.dumps({
            "report_version": "1.0",
            "source_id": "synthetic-source",
            "contract_version": "1.0",
            "counts": {"records_seen": 2},
            "fields": {"name": {"null_rate": 0.0}},
        }), encoding="utf-8")
        code, _, _ = self.invoke("--baseline", str(baseline))
        report = self.load_report()
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"]["max_null_rate_increases"]["status"], "failed")
        self.assertEqual(report["checks"]["max_null_rate_increases"]["fields"]["name"]["increase"], 1.0)

    def test_count_drop_is_not_evaluated_without_baseline(self):
        value = contract_value()
        value["quality_rules"]["max_count_drop_rate"] = 0.2
        self.write_contract(value)
        self.data.write_text('{"id":"a","name":"ok","beds":0}\n', encoding="utf-8")
        code, _, _ = self.invoke()
        report = self.load_report()
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"]["max_count_drop_rate"]["status"], "not_evaluated")

    def test_baseline_source_mismatch_is_blocked(self):
        self.write_contract()
        self.data.write_text('{"id":"a","name":"ok","beds":0}\n', encoding="utf-8")
        baseline = self.root / "baseline.json"
        baseline.write_text(json.dumps({
            "report_version": "1.0", "source_id": "another-source", "contract_version": "1.0", "counts": {"records_seen": 10}
        }), encoding="utf-8")
        code, _, stderr = self.invoke("--baseline", str(baseline))
        self.assertEqual(code, 2)
        self.assertIn("baseline_mismatch", self.load_report()["errors"][0]["code"])
        self.assertIn("must match", stderr)

    def test_report_path_cannot_overwrite_input(self):
        self.write_contract()
        original = '{"id":"a","name":"ok","beds":0}\n'
        self.data.write_text(original, encoding="utf-8")
        self.report = self.data
        code, _, stderr = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn("must not refer", stderr)
        self.assertEqual(self.data.read_text(encoding="utf-8"), original)

    def test_report_path_cannot_overwrite_hard_link(self):
        self.write_contract()
        self.data.write_text('{"id":"a","name":"ok","beds":0}\n', encoding="utf-8")
        alias = self.root / "alias.jsonl"
        try:
            os.link(self.data, alias)
        except (OSError, NotImplementedError):
            self.skipTest("hard links are not available in this environment")
        self.report = alias
        code, _, _ = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(self.data.read_text(encoding="utf-8"), '{"id":"a","name":"ok","beds":0}\n')

    def test_unknown_configuration_is_blocked(self):
        value = contract_value()
        value["quality_rules"]["mystery"] = 5
        self.write_contract(value)
        self.data.write_text('{"id":"a","name":"ok","beds":0}\n', encoding="utf-8")
        code, _, _ = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(self.load_report()["errors"][0]["code"], "unknown_config")

    def test_example_contract_requires_explicit_opt_in(self):
        value = contract_value()
        value["example_only"] = True
        self.write_contract(value)
        self.data.write_text('{"id":"a","name":"ok","beds":0}\n', encoding="utf-8")
        code, _, _ = self.invoke()
        self.assertEqual(code, 2)
        self.assertEqual(self.load_report()["errors"][0]["code"], "example_contract_refused")
        code, _, _ = self.invoke("--allow-example")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
