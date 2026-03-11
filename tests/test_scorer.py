"""Tests for scoring functions."""

import pytest

from workiq_eval.models import TestResult
from workiq_eval.scorer import (
    aggregate,
    score_consistency,
    score_empty,
    score_precision,
    score_recall,
)


class TestScoreRecall:
    def test_perfect_recall(self):
        gt = [
            {"sender": "Alice", "summary": "project update"},
            {"sender": "Bob", "summary": "code review"},
        ]
        extracted = [
            {"sender": "Alice", "summary": "project update"},
            {"sender": "Bob", "summary": "code review"},
        ]
        result = score_recall(extracted, gt)
        assert result["recall"] == 1.0
        assert result["matched"] == 2
        assert result["missed"] == 0

    def test_partial_recall(self):
        gt = [
            {"sender": "Alice", "summary": "project update"},
            {"sender": "Bob", "summary": "code review"},
            {"sender": "Carol", "summary": "design doc"},
        ]
        extracted = [
            {"sender": "Alice", "summary": "project update"},
        ]
        result = score_recall(extracted, gt)
        assert abs(result["recall"] - 1 / 3) < 0.01
        assert result["matched"] == 1
        assert result["missed"] == 2

    def test_zero_recall(self):
        gt = [{"sender": "Alice", "summary": "hello"}]
        extracted = [{"sender": "Zzz", "summary": "completely different"}]
        result = score_recall(extracted, gt)
        assert result["recall"] == 0.0

    def test_empty_gt(self):
        result = score_recall([{"sender": "A", "summary": "x"}], [])
        assert result["recall"] is None
        assert result["total_gt"] == 0

    def test_empty_extracted(self):
        gt = [{"sender": "Alice", "summary": "hello"}]
        result = score_recall([], gt)
        assert result["recall"] == 0.0
        assert result["precision"] == 1.0

    def test_both_empty(self):
        result = score_recall([], [])
        assert result["recall"] == 1.0

    def test_fuzzy_matching(self):
        gt = [{"sender": "Alice Johnson", "summary": "project status update meeting"}]
        extracted = [{"sender": "Alice Johnson", "summary": "project status update"}]
        result = score_recall(extracted, gt)
        assert result["recall"] == 1.0  # Close enough to match

    def test_link_based_matching(self):
        """Items with matching links should match regardless of text differences."""
        gt = [{"sender": "Alice", "summary": "completely different text",
               "link": "https://teams.microsoft.com/l/message/abc123"}]
        extracted = [{"sender": "Alice J.", "summary": "some other summary entirely",
                      "link": "https://teams.microsoft.com/l/message/abc123"}]
        result = score_recall(extracted, gt)
        assert result["recall"] == 1.0
        assert result["matched"] == 1

    def test_link_match_ignores_query_params(self):
        """Links should match even if query params differ."""
        gt = [{"sender": "Bob", "summary": "update",
               "link": "https://teams.microsoft.com/l/message/abc123?context=foo"}]
        extracted = [{"sender": "Bob", "summary": "update",
                      "link": "https://teams.microsoft.com/l/message/abc123?context=bar&tenantId=xyz"}]
        result = score_recall(extracted, gt)
        assert result["recall"] == 1.0

    def test_link_fallback_to_text(self):
        """When one item has no link, fall back to text matching."""
        gt = [{"sender": "Alice", "summary": "project update", "link": ""}]
        extracted = [{"sender": "Alice", "summary": "project update"}]
        result = score_recall(extracted, gt)
        assert result["recall"] == 1.0


class TestScorePrecision:
    def test_perfect_precision_auto(self):
        gt = [
            {"sender": "Alice", "summary": "hello"},
            {"sender": "Bob", "summary": "world"},
        ]
        extracted = [
            {"sender": "Alice", "summary": "hello"},
            {"sender": "Bob", "summary": "world"},
        ]
        result = score_precision(extracted, gt, verification_mode="auto")
        assert result["superset_coverage"] == 1.0
        assert result["unmatched_rate"] == 0.0
        assert result["verification_mode"] == "auto"

    def test_perfect_precision_verified(self):
        gt = [
            {"sender": "Alice", "summary": "hello"},
            {"sender": "Bob", "summary": "world"},
        ]
        extracted = [
            {"sender": "Alice", "summary": "hello"},
            {"sender": "Bob", "summary": "world"},
        ]
        result = score_precision(extracted, gt, verification_mode="verified")
        assert result["precision"] == 1.0
        assert result["hallucination_rate"] == 0.0
        assert result["verification_mode"] == "verified"

    def test_half_hallucinated(self):
        gt = [{"sender": "Alice", "summary": "real item"}]
        extracted = [
            {"sender": "Alice", "summary": "real item"},
            {"sender": "FakePerson", "summary": "totally made up"},
        ]
        result = score_precision(extracted, gt)
        assert result["superset_coverage"] == 0.5
        assert result["unmatched_rate"] == 0.5
        assert result["unmatched"] == 1

    def test_all_hallucinated(self):
        gt = [{"sender": "Alice", "summary": "real"}]
        extracted = [
            {"sender": "Fake1", "summary": "made up 1"},
            {"sender": "Fake2", "summary": "made up 2"},
        ]
        result = score_precision(extracted, gt)
        assert result["superset_coverage"] == 0.0
        assert result["unmatched_rate"] == 1.0

    def test_empty_extracted(self):
        result = score_precision([], [{"sender": "A", "summary": "x"}])
        assert result["superset_coverage"] == 1.0
        assert result["total_extracted"] == 0

    def test_link_based_matching(self):
        """Precision matching should use links when available."""
        gt = [{"sender": "Alice", "summary": "original wording",
               "link": "https://teams.microsoft.com/l/message/msg123"}]
        extracted = [{"sender": "Alice", "summary": "different paraphrase",
                      "link": "https://teams.microsoft.com/l/message/msg123"}]
        result = score_precision(extracted, gt)
        assert result["superset_coverage"] == 1.0
        assert result["matched"] == 1


class TestScoreConsistency:
    def test_identical_runs(self):
        run1 = [{"sender": "Alice", "summary": "hello"}]
        run2 = [{"sender": "Alice", "summary": "hello"}]
        result = score_consistency([run1, run2])
        assert result["consistency_score"] == 1.0

    def test_completely_different_runs(self):
        run1 = [{"sender": "Alice", "summary": "hello world"}]
        run2 = [{"sender": "Zzzz", "summary": "completely unrelated text"}]
        result = score_consistency([run1, run2])
        assert result["consistency_score"] == 0.0

    def test_partial_overlap(self):
        run1 = [
            {"sender": "Alice", "summary": "hello"},
            {"sender": "Bob", "summary": "world"},
        ]
        run2 = [
            {"sender": "Alice", "summary": "hello"},
            {"sender": "Carol", "summary": "different thing entirely"},
        ]
        result = score_consistency([run1, run2])
        # 1 match, union = 2+2-1 = 3, Jaccard = 1/3
        assert abs(result["consistency_score"] - 1 / 3) < 0.01

    def test_single_run(self):
        result = score_consistency([[{"sender": "A", "summary": "x"}]])
        assert result["consistency_score"] is None

    def test_both_empty(self):
        result = score_consistency([[], []])
        assert result["consistency_score"] == 1.0

    def test_three_runs(self):
        items = [{"sender": "Alice", "summary": "hello"}]
        result = score_consistency([items, items, items])
        assert result["consistency_score"] == 1.0
        assert len(result["pairwise_scores"]) == 3  # C(3,2) = 3 pairs


class TestScoreEmpty:
    def test_pass_no_items(self):
        result = score_empty([])
        assert result["passed"] is True
        assert result["item_count"] == 0

    def test_fail_with_items(self):
        result = score_empty([{"sender": "Ghost", "summary": "phantom"}])
        assert result["passed"] is False
        assert result["item_count"] == 1


class TestAggregate:
    def test_aggregate_mixed_results(self):
        results = [
            TestResult(
                test_case_id="t1", test_type="recall",
                raw_response="", precision=0.8, recall=0.6, category="teams",
            ),
            TestResult(
                test_case_id="t2", test_type="precision",
                raw_response="", precision=1.0, recall=None, category="email",
            ),
            TestResult(
                test_case_id="t3", test_type="consistency",
                raw_response="", consistency_score=0.9, category="calendar",
            ),
        ]
        agg = aggregate(results)
        assert agg["total_tests"] == 3
        assert abs(agg["mean_precision"] - 0.9) < 0.01  # (0.8 + 1.0) / 2
        assert agg["mean_recall"] == 0.6
        assert agg["mean_consistency"] == 0.9
        assert "by_category" in agg
        assert "by_type" in agg
        assert "teams" in agg["by_category"]
        assert "recall" in agg["by_type"]

    def test_aggregate_empty(self):
        agg = aggregate([])
        assert agg["total_tests"] == 0
        assert agg["mean_precision"] is None
        assert agg["mean_recall"] is None
        assert agg["empty_pass_rate"] == "N/A"
