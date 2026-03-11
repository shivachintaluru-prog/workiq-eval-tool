"""Scoring functions for WorkIQ retrieval evaluation."""

from __future__ import annotations

from .models import TestResult
from .utils import find_best_match, item_similarity


def score_recall(
    extracted: list[dict],
    ground_truth: list[dict],
    threshold: float = 0.7,
) -> dict:
    """Score recall: what fraction of ground truth items were retrieved?

    Returns:
        dict with keys: recall, precision, matched, missed, total_gt, total_extracted
    """
    if not ground_truth:
        return {
            "recall": 1.0 if not extracted else None,
            "precision": 1.0 if not extracted else 0.0,
            "matched": 0,
            "missed": 0,
            "total_gt": 0,
            "total_extracted": len(extracted),
        }

    remaining_gt = list(ground_truth)
    matched = 0

    for item in extracted:
        match, score = find_best_match(item, remaining_gt, threshold)
        if match is not None:
            remaining_gt.remove(match)
            matched += 1

    recall = matched / len(ground_truth)
    precision = matched / len(extracted) if extracted else 1.0

    return {
        "recall": recall,
        "precision": precision,
        "matched": matched,
        "missed": len(ground_truth) - matched,
        "total_gt": len(ground_truth),
        "total_extracted": len(extracted),
    }


def score_precision(
    extracted: list[dict],
    ground_truth: list[dict],
    threshold: float = 0.7,
    verification_mode: str = "auto",
) -> dict:
    """Score precision: what fraction of extracted items are real?

    Args:
        extracted: Items extracted from WorkIQ response.
        ground_truth: Ground truth items to compare against.
        threshold: Fuzzy matching threshold.
        verification_mode: "auto" (superset comparison), "verified" (researcher-confirmed).

    Returns:
        dict with keys: precision/superset_coverage, hallucination_rate/unmatched_rate,
        matched, unmatched, total_extracted, verification_mode
    """
    if not extracted:
        result = {
            "matched": 0,
            "unmatched": 0,
            "total_extracted": 0,
            "verification_mode": verification_mode,
        }
        if verification_mode == "auto":
            result["superset_coverage"] = 1.0
            result["unmatched_rate"] = 0.0
        else:
            result["precision"] = 1.0
            result["hallucination_rate"] = 0.0
        return result

    remaining_gt = list(ground_truth)
    matched = 0

    for item in extracted:
        match, score = find_best_match(item, remaining_gt, threshold)
        if match is not None:
            remaining_gt.remove(match)
            matched += 1

    unmatched = len(extracted) - matched
    score_val = matched / len(extracted)
    rate_val = unmatched / len(extracted)

    result = {
        "matched": matched,
        "unmatched": unmatched,
        "total_extracted": len(extracted),
        "verification_mode": verification_mode,
    }

    if verification_mode == "auto":
        result["superset_coverage"] = score_val
        result["unmatched_rate"] = rate_val
    else:
        result["precision"] = score_val
        result["hallucination_rate"] = rate_val

    return result


def score_consistency(
    runs: list[list[dict]],
    threshold: float = 0.7,
) -> dict:
    """Score consistency: how similar are results across multiple runs?

    Uses Jaccard similarity on item sets.

    Returns:
        dict with keys: consistency_score, pairwise_scores, run_sizes
    """
    if len(runs) < 2:
        return {
            "consistency_score": None,
            "pairwise_scores": [],
            "run_sizes": [len(r) for r in runs],
        }

    pairwise_scores = []
    for i in range(len(runs)):
        for j in range(i + 1, len(runs)):
            score = _jaccard_similarity(runs[i], runs[j], threshold)
            pairwise_scores.append(score)

    avg_score = sum(pairwise_scores) / len(pairwise_scores) if pairwise_scores else 0.0

    return {
        "consistency_score": avg_score,
        "pairwise_scores": pairwise_scores,
        "run_sizes": [len(r) for r in runs],
    }


def _jaccard_similarity(
    set_a: list[dict], set_b: list[dict], threshold: float
) -> float:
    """Compute fuzzy Jaccard similarity between two item lists."""
    if not set_a and not set_b:
        return 1.0
    if not set_a or not set_b:
        return 0.0

    # Count matches from A -> B
    remaining_b = list(set_b)
    matched = 0
    for item in set_a:
        match, score = find_best_match(item, remaining_b, threshold)
        if match is not None:
            remaining_b.remove(match)
            matched += 1

    # Jaccard = intersection / union
    union = len(set_a) + len(set_b) - matched
    return matched / union if union > 0 else 1.0


def score_empty(extracted: list[dict]) -> dict:
    """Score an empty test: pass if no items extracted, fail otherwise.

    Returns:
        dict with keys: passed, item_count
    """
    return {
        "passed": len(extracted) == 0,
        "item_count": len(extracted),
    }


def aggregate(results: list[TestResult]) -> dict:
    """Aggregate scores across all test results.

    Returns:
        dict with overall metrics, per-test-type and per-category breakdowns.
    """
    precisions = []
    recalls = []
    consistency_scores = []
    empty_passed = 0
    empty_total = 0

    by_category: dict[str, dict] = {}
    by_type: dict[str, dict] = {}

    for r in results:
        cat = r.category or "unknown"
        ttype = r.test_type

        for grouping, key in [(by_category, cat), (by_type, ttype)]:
            if key not in grouping:
                grouping[key] = {"precisions": [], "recalls": [], "consistencies": [], "empty_passed": 0, "empty_total": 0, "count": 0}
            grouping[key]["count"] += 1

        if r.precision is not None:
            precisions.append(r.precision)
            by_category.setdefault(cat, {}).setdefault("precisions", []).append(r.precision)
            by_type.setdefault(ttype, {}).setdefault("precisions", []).append(r.precision)

        if r.recall is not None:
            recalls.append(r.recall)
            by_category.setdefault(cat, {}).setdefault("recalls", []).append(r.recall)
            by_type.setdefault(ttype, {}).setdefault("recalls", []).append(r.recall)

        if r.consistency_score is not None:
            consistency_scores.append(r.consistency_score)
            by_category.setdefault(cat, {}).setdefault("consistencies", []).append(r.consistency_score)
            by_type.setdefault(ttype, {}).setdefault("consistencies", []).append(r.consistency_score)

        if r.test_type == "empty":
            empty_total += 1
            sd = r.scores_detail
            if sd.get("passed"):
                empty_passed += 1

    def _summarize(group: dict) -> dict:
        return {
            key: {
                "count": info.get("count", 0),
                "mean_precision": _safe_mean(info.get("precisions", [])),
                "mean_recall": _safe_mean(info.get("recalls", [])),
                "mean_consistency": _safe_mean(info.get("consistencies", [])),
            }
            for key, info in group.items()
        }

    return {
        "mean_precision": _safe_mean(precisions),
        "mean_recall": _safe_mean(recalls),
        "mean_consistency": _safe_mean(consistency_scores),
        "empty_pass_rate": f"{empty_passed}/{empty_total}" if empty_total else "N/A",
        "total_tests": len(results),
        "by_category": _summarize(by_category),
        "by_type": _summarize(by_type),
    }


def _safe_mean(values: list[float]) -> float | None:
    """Compute mean, returning None for empty lists."""
    return sum(values) / len(values) if values else None
