"""Load and validate test suites from YAML files."""

from __future__ import annotations

from pathlib import Path

import yaml

from .models import SupersetQuery, TestCase, TestSuite

VALID_TEST_TYPES = {"recall", "precision", "consistency", "empty"}
VALID_CATEGORIES = {"teams", "email", "calendar", "transcripts", "docs"}
VALID_GT_MODES = {"auto", "manual", "hybrid"}


class SuiteValidationError(Exception):
    """Raised when a test suite has invalid structure."""


def load_suite(path: str | Path) -> TestSuite:
    """Load a test suite from a YAML file.

    Args:
        path: Path to the YAML suite file.

    Returns:
        A validated TestSuite object.

    Raises:
        SuiteValidationError: If the suite has missing or invalid fields.
        FileNotFoundError: If the file doesn't exist.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Suite file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict):
        raise SuiteValidationError("Suite file must contain a YAML mapping")

    return _parse_suite(data)


def _parse_suite(data: dict) -> TestSuite:
    """Parse and validate suite data."""
    suite_meta = data.get("suite", {})
    if not suite_meta:
        raise SuiteValidationError("Missing 'suite' section")

    name = suite_meta.get("name", "")
    if not name:
        raise SuiteValidationError("Suite must have a 'name'")

    description = suite_meta.get("description", "")
    window = suite_meta.get("window", {})

    gt_mode = data.get("ground_truth_mode", "auto")
    if gt_mode not in VALID_GT_MODES:
        raise SuiteValidationError(
            f"Invalid ground_truth_mode '{gt_mode}', must be one of {VALID_GT_MODES}"
        )

    # Parse superset queries
    superset_queries = []
    for sq_data in data.get("superset_queries", []):
        sq = _parse_superset_query(sq_data)
        superset_queries.append(sq)

    # Parse test cases
    test_cases = []
    for tc_data in data.get("test_cases", []):
        tc = _parse_test_case(tc_data)
        test_cases.append(tc)

    if not test_cases:
        raise SuiteValidationError("Suite must have at least one test_case")

    # Validate superset_ref references
    sq_ids = {sq.id for sq in superset_queries}
    for tc in test_cases:
        if tc.superset_ref and tc.superset_ref not in sq_ids:
            raise SuiteValidationError(
                f"Test case '{tc.id}' references unknown superset_ref '{tc.superset_ref}'"
            )

    return TestSuite(
        name=name,
        description=description,
        window=window,
        ground_truth_mode=gt_mode,
        superset_queries=superset_queries,
        test_cases=test_cases,
    )


def _parse_superset_query(data: dict) -> SupersetQuery:
    """Parse a superset query entry."""
    _require_fields(data, ["id", "category", "question"], "superset_query")
    _validate_category(data["category"], f"superset_query '{data['id']}'")
    return SupersetQuery(
        id=data["id"],
        category=data["category"],
        question=data["question"],
    )


def _parse_test_case(data: dict) -> TestCase:
    """Parse and validate a test case entry."""
    _require_fields(data, ["id", "type", "category", "question"], "test_case")

    tc_id = data["id"]
    tc_type = data["type"]

    if tc_type not in VALID_TEST_TYPES:
        raise SuiteValidationError(
            f"Test case '{tc_id}': invalid type '{tc_type}', must be one of {VALID_TEST_TYPES}"
        )

    _validate_category(data["category"], f"test_case '{tc_id}'")

    # Type-specific validation
    if tc_type == "recall":
        if not data.get("expected_items"):
            raise SuiteValidationError(
                f"Test case '{tc_id}': recall tests must have 'expected_items'"
            )

    if tc_type == "consistency":
        runs = data.get("runs", 1)
        if runs < 2:
            raise SuiteValidationError(
                f"Test case '{tc_id}': consistency tests must have runs >= 2"
            )

    return TestCase(
        id=tc_id,
        type=tc_type,
        category=data["category"],
        question=data["question"],
        expected_items=data.get("expected_items", []),
        superset_ref=data.get("superset_ref"),
        runs=data.get("runs", 1),
    )


def _require_fields(data: dict, fields: list[str], context: str) -> None:
    """Check that all required fields are present."""
    for field in fields:
        if field not in data:
            raise SuiteValidationError(f"{context} missing required field '{field}'")


def _validate_category(category: str, context: str) -> None:
    """Check that category is valid."""
    if category not in VALID_CATEGORIES:
        raise SuiteValidationError(
            f"{context}: invalid category '{category}', must be one of {VALID_CATEGORIES}"
        )
