"""Tests for report generation."""

import json
from pathlib import Path

import pytest

from workiq_eval.models import ExtractedItem, ItemVerdict, TestResult
from workiq_eval.reporter import generate_html, generate_json, generate_markdown


def _sample_results() -> list[TestResult]:
    """Create sample test results for report generation."""
    item1 = ExtractedItem(sender="Alice", summary="Project update", category="teams")
    item2 = ExtractedItem(sender="Bob", summary="Code review needed", category="email")
    verdict1 = ItemVerdict(item=item1, is_real=True, matched_gt_id="gt_1")
    verdict2 = ItemVerdict(item=item2, is_hallucinated=True, notes="Not in GT")

    return [
        TestResult(
            test_case_id="recall_test",
            test_type="recall",
            raw_response="Alice sent a project update...",
            extracted_items=[item1],
            verdicts=[verdict1],
            precision=1.0,
            recall=0.5,
            timestamp="2026-03-10T120000",
            category="teams",
            question="Show me messages from Alice",
            scores_detail={"matched": 1, "missed": 1, "total_gt": 2, "total_extracted": 1},
        ),
        TestResult(
            test_case_id="precision_test",
            test_type="precision",
            raw_response="Bob needs code review...",
            extracted_items=[item2],
            verdicts=[verdict2],
            precision=0.0,
            recall=None,
            timestamp="2026-03-10T120001",
            category="email",
            question="What tasks do I have from email?",
            scores_detail={"matched": 0, "unmatched": 1, "total_extracted": 1,
                          "hallucination_rate": 1.0, "verification_mode": "auto",
                          "superset_coverage": 0.0, "unmatched_rate": 1.0},
        ),
        TestResult(
            test_case_id="consistency_test",
            test_type="consistency",
            raw_response="Meeting list...",
            extracted_items=[],
            verdicts=[],
            consistency_score=0.85,
            timestamp="2026-03-10T120002",
            category="calendar",
            question="What meetings did I have?",
            scores_detail={"consistency_score": 0.85, "run_sizes": [5, 5], "pairwise_scores": [0.85]},
        ),
        TestResult(
            test_case_id="empty_test",
            test_type="empty",
            raw_response="No results",
            extracted_items=[],
            verdicts=[],
            timestamp="2026-03-10T120003",
            category="email",
            question="Emails from fake@contoso.com",
            scores_detail={"passed": True, "item_count": 0},
        ),
    ]


def _sample_gt() -> dict:
    return {
        "sup_teams": [{"sender": "Alice", "summary": "Project update"}],
        "sup_email": [{"sender": "Charlie", "summary": "Budget report"}],
    }


class TestGenerateJson:
    def test_produces_valid_json(self, tmp_path):
        path = generate_json("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        assert path.exists()
        assert path.suffix == ".json"

        with open(path) as f:
            data = json.load(f)

        assert data["suite_name"] == "Test Suite"
        assert len(data["results"]) == 4
        assert "summary" in data
        assert data["summary"]["total_tests"] == 4

    def test_results_have_expected_fields(self, tmp_path):
        path = generate_json("Test", _sample_results(), _sample_gt(), tmp_path)
        with open(path) as f:
            data = json.load(f)

        r = data["results"][0]
        assert "test_case_id" in r
        assert "extracted_items" in r
        assert "verdicts" in r
        assert "precision" in r
        assert "recall" in r
        assert "category" in r
        assert "question" in r
        assert "scores_detail" in r

    def test_ground_truth_included(self, tmp_path):
        gt = _sample_gt()
        path = generate_json("Test", _sample_results(), gt, tmp_path)
        with open(path) as f:
            data = json.load(f)
        assert "sup_teams" in data["ground_truth"]
        assert "ground_truth_sizes" in data

    def test_includes_suite_metadata(self, tmp_path):
        path = generate_json("Test", _sample_results(), _sample_gt(), tmp_path,
                            suite_description="A test suite", ground_truth_mode="hybrid")
        with open(path) as f:
            data = json.load(f)
        assert data["suite_description"] == "A test suite"
        assert data["ground_truth_mode"] == "hybrid"

    def test_includes_limitations(self, tmp_path):
        """JSON report should include limitations text."""
        path = generate_json("Test", _sample_results(), _sample_gt(), tmp_path,
                            ground_truth_mode="auto")
        with open(path) as f:
            data = json.load(f)
        assert "limitations" in data
        assert "internal consistency" in data["limitations"]


class TestGenerateMarkdown:
    def test_produces_md_file(self, tmp_path):
        path = generate_markdown("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        assert path.exists()
        assert path.suffix == ".md"

    def test_contains_key_sections(self, tmp_path):
        path = generate_markdown("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "# WorkIQ Retrieval Evaluation: Test Suite" in content
        assert "## Executive Summary" in content
        assert "## Detailed Test Results" in content
        assert "## Methodology" in content
        assert "recall_test" in content
        assert "precision_test" in content

    def test_contains_explainer(self, tmp_path):
        path = generate_markdown("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "What This Report Measures" in content
        assert "Ground Truth" in content

    def test_contains_metrics(self, tmp_path):
        path = generate_markdown("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        # In auto mode, precision is labeled as "Superset Coverage"
        assert "Superset Coverage" in content
        assert "Mean Recall" in content
        assert "What It Means" in content

    def test_contains_item_table(self, tmp_path):
        path = generate_markdown("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "Alice" in content
        assert "Project update" in content
        # Precision section shows verdicts
        assert "Hallucinated" in content

    def test_contains_query_text(self, tmp_path):
        path = generate_markdown("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "Show me messages from Alice" in content

    def test_contains_by_data_source(self, tmp_path):
        path = generate_markdown("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "Results by Data Source" in content

    def test_contains_limitations_section_auto(self, tmp_path):
        """Auto-GT reports must include a limitations section."""
        path = generate_markdown("Test", _sample_results(), _sample_gt(), tmp_path,
                                ground_truth_mode="auto")
        content = path.read_text()
        assert "## Limitations" in content
        assert "internal consistency" in content
        assert "hybrid mode" in content.lower()

    def test_contains_limitations_section_hybrid_no_verdicts(self, tmp_path):
        """Hybrid mode without verdicts should warn about missing verification."""
        results = [
            TestResult(
                test_case_id="t1", test_type="recall",
                raw_response="", precision=1.0, recall=0.5, category="teams",
                extracted_items=[], verdicts=[],
                scores_detail={"matched": 1, "missed": 1, "total_gt": 2, "total_extracted": 1},
            ),
        ]
        path = generate_markdown("Test", results, _sample_gt(), tmp_path,
                                ground_truth_mode="hybrid")
        content = path.read_text()
        assert "## Limitations" in content
        assert "no researcher verdicts" in content.lower()

    def test_auto_mode_labels_precision_as_superset_coverage(self, tmp_path):
        """In auto mode, precision should be labeled as Superset Coverage."""
        path = generate_markdown("Test", _sample_results(), _sample_gt(), tmp_path,
                                ground_truth_mode="auto")
        content = path.read_text()
        assert "Superset Coverage" in content


class TestGenerateHtml:
    def test_produces_html_file(self, tmp_path):
        path = generate_html("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        assert path.exists()
        assert path.suffix == ".html"

    def test_contains_html_structure(self, tmp_path):
        path = generate_html("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "<!DOCTYPE html>" in content
        assert "<title>WorkIQ Eval: Test Suite</title>" in content
        assert "recall_test" in content
        assert "What This Report Measures" in content
        assert "Methodology" in content

    def test_contains_test_cards(self, tmp_path):
        path = generate_html("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "test-card" in content
        assert "Show me messages from Alice" in content

    def test_contains_ground_truth(self, tmp_path):
        path = generate_html("Test Suite", _sample_results(), _sample_gt(), tmp_path)
        content = path.read_text()
        assert "Ground Truth" in content
        assert "sup_teams" in content

    def test_empty_results(self, tmp_path):
        path = generate_html("Empty", [], {}, tmp_path)
        assert path.exists()
        content = path.read_text()
        assert "Empty" in content

    def test_contains_limitations(self, tmp_path):
        """HTML reports must include a limitations section."""
        path = generate_html("Test", _sample_results(), _sample_gt(), tmp_path,
                            ground_truth_mode="auto")
        content = path.read_text()
        assert "limitations" in content.lower()
        assert "internal consistency" in content

    def test_auto_mode_labels_precision_as_superset_coverage(self, tmp_path):
        """In auto mode, HTML should label precision as Superset Coverage."""
        path = generate_html("Test", _sample_results(), _sample_gt(), tmp_path,
                            ground_truth_mode="auto")
        content = path.read_text()
        assert "Superset Coverage" in content
