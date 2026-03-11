"""Tests for suite loading and validation."""

import tempfile
from pathlib import Path

import pytest
import yaml

from workiq_eval.loader import SuiteValidationError, load_suite


def _write_suite(tmp_path: Path, data: dict) -> Path:
    """Write a YAML suite to a temp file and return the path."""
    path = tmp_path / "test_suite.yaml"
    with open(path, "w") as f:
        yaml.dump(data, f)
    return path


MINIMAL_SUITE = {
    "suite": {"name": "Test Suite", "description": "A test"},
    "ground_truth_mode": "auto",
    "test_cases": [
        {
            "id": "tc1",
            "type": "empty",
            "category": "email",
            "question": "Show me emails from nobody",
        }
    ],
}


class TestLoadSuite:
    def test_load_minimal_suite(self, tmp_path):
        path = _write_suite(tmp_path, MINIMAL_SUITE)
        suite = load_suite(path)
        assert suite.name == "Test Suite"
        assert len(suite.test_cases) == 1
        assert suite.test_cases[0].id == "tc1"

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            load_suite("/nonexistent/path.yaml")

    def test_missing_suite_section(self, tmp_path):
        path = _write_suite(tmp_path, {"test_cases": [{"id": "x", "type": "empty", "category": "email", "question": "q"}]})
        with pytest.raises(SuiteValidationError, match="Missing 'suite' section"):
            load_suite(path)

    def test_missing_suite_name(self, tmp_path):
        data = {**MINIMAL_SUITE, "suite": {"description": "no name"}}
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="must have a 'name'"):
            load_suite(path)

    def test_no_test_cases(self, tmp_path):
        data = {"suite": {"name": "Empty"}, "test_cases": []}
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="at least one test_case"):
            load_suite(path)

    def test_invalid_test_type(self, tmp_path):
        data = {
            **MINIMAL_SUITE,
            "test_cases": [{"id": "tc1", "type": "bogus", "category": "email", "question": "q"}],
        }
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="invalid type"):
            load_suite(path)

    def test_invalid_category(self, tmp_path):
        data = {
            **MINIMAL_SUITE,
            "test_cases": [{"id": "tc1", "type": "empty", "category": "slack", "question": "q"}],
        }
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="invalid category"):
            load_suite(path)

    def test_invalid_gt_mode(self, tmp_path):
        data = {**MINIMAL_SUITE, "ground_truth_mode": "banana"}
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="Invalid ground_truth_mode"):
            load_suite(path)

    def test_recall_requires_expected_items(self, tmp_path):
        data = {
            **MINIMAL_SUITE,
            "test_cases": [{"id": "tc1", "type": "recall", "category": "email", "question": "q"}],
        }
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="expected_items"):
            load_suite(path)

    def test_consistency_requires_runs_gte_2(self, tmp_path):
        data = {
            **MINIMAL_SUITE,
            "test_cases": [{"id": "tc1", "type": "consistency", "category": "email", "question": "q", "runs": 1}],
        }
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="runs >= 2"):
            load_suite(path)

    def test_invalid_superset_ref(self, tmp_path):
        data = {
            **MINIMAL_SUITE,
            "test_cases": [
                {
                    "id": "tc1",
                    "type": "precision",
                    "category": "email",
                    "question": "q",
                    "superset_ref": "nonexistent_sup",
                }
            ],
        }
        path = _write_suite(tmp_path, data)
        with pytest.raises(SuiteValidationError, match="unknown superset_ref"):
            load_suite(path)

    def test_valid_superset_ref(self, tmp_path):
        data = {
            **MINIMAL_SUITE,
            "superset_queries": [{"id": "sup1", "category": "email", "question": "all emails"}],
            "test_cases": [
                {
                    "id": "tc1",
                    "type": "precision",
                    "category": "email",
                    "question": "q",
                    "superset_ref": "sup1",
                }
            ],
        }
        path = _write_suite(tmp_path, data)
        suite = load_suite(path)
        assert suite.test_cases[0].superset_ref == "sup1"
        assert len(suite.superset_queries) == 1

    def test_window_parsed(self, tmp_path):
        data = {
            **MINIMAL_SUITE,
            "suite": {"name": "Windowed", "description": "test", "window": {"since": "March 09, 2026"}},
        }
        path = _write_suite(tmp_path, data)
        suite = load_suite(path)
        assert suite.window["since"] == "March 09, 2026"

    def test_all_four_test_types(self, tmp_path):
        data = {
            "suite": {"name": "All Types"},
            "superset_queries": [{"id": "sup1", "category": "teams", "question": "all"}],
            "test_cases": [
                {"id": "t1", "type": "recall", "category": "teams", "question": "q",
                 "expected_items": [{"sender": "A"}], "superset_ref": "sup1"},
                {"id": "t2", "type": "precision", "category": "email", "question": "q"},
                {"id": "t3", "type": "consistency", "category": "calendar", "question": "q", "runs": 3},
                {"id": "t4", "type": "empty", "category": "docs", "question": "q"},
            ],
        }
        path = _write_suite(tmp_path, data)
        suite = load_suite(path)
        assert len(suite.test_cases) == 4
        assert suite.test_cases[2].runs == 3
