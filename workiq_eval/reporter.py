"""Report generation for WorkIQ evaluation results."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .models import ExtractedItem, ItemVerdict, TestResult
from .scorer import aggregate


# ---------------------------------------------------------------------------
# Limitations text (shared across report formats)
# ---------------------------------------------------------------------------

_LIMITATIONS_AUTO = (
    "**Important:** This report uses **auto ground truth** (superset comparison). "
    "All scores measure WorkIQ's **internal consistency**, not accuracy against real data. "
    "If WorkIQ systematically halluccinates or omits items, both the superset and filtered "
    "queries will share the same errors, making them invisible to this evaluation. "
    "To measure true accuracy, re-run in **hybrid mode** with manual researcher verification."
)

_LIMITATIONS_HYBRID_NO_VERDICTS = (
    "**Important:** This suite is configured for **hybrid** ground truth mode, "
    "but no researcher verdicts were recorded. Scores are based on superset comparison only "
    "and measure internal consistency, not real accuracy. "
    "For meaningful results, the researcher must verify items during the evaluation run."
)

_LIMITATIONS_HYBRID_WITH_VERDICTS = (
    "This report includes **researcher-verified** results. "
    "Items marked as verified were confirmed by the researcher who owns the data. "
    "These scores reflect real accuracy, not just internal consistency."
)

_LIMITATIONS_MANUAL = (
    "Ground truth was provided entirely by manual researcher verification. "
    "Scores reflect real accuracy as judged by the data owner."
)


def _get_limitations_text(ground_truth_mode: str, has_verdicts: bool) -> str:
    """Return the appropriate limitations text for the given mode."""
    if ground_truth_mode == "manual":
        return _LIMITATIONS_MANUAL
    if ground_truth_mode == "hybrid":
        if has_verdicts:
            return _LIMITATIONS_HYBRID_WITH_VERDICTS
        return _LIMITATIONS_HYBRID_NO_VERDICTS
    return _LIMITATIONS_AUTO


def _has_any_verdicts(results: list[TestResult]) -> bool:
    """Check if any test result has researcher verdicts."""
    return any(
        v.is_real is not None or v.is_hallucinated is not None
        for r in results
        for v in r.verdicts
    )


# ---------------------------------------------------------------------------
# Precision label helpers
# ---------------------------------------------------------------------------

def _precision_label(verification_mode: str) -> str:
    """Return the display label for precision based on verification mode."""
    if verification_mode == "auto":
        return "Superset Coverage"
    return "Precision (Verified)"


def _precision_explanation(verification_mode: str, matched: int, total: int) -> str:
    if verification_mode == "auto":
        return f"{matched} of {total} returned items found in superset (internal consistency)"
    return f"{matched} of {total} returned items verified real by researcher"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_json(
    suite_name: str,
    results: list[TestResult],
    gt_items: dict[str, list[dict]],
    output_dir: str | Path,
    suite_description: str = "",
    ground_truth_mode: str = "auto",
) -> Path:
    """Generate a structured JSON report."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    agg = aggregate(results)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%S")
    has_verdicts = _has_any_verdicts(results)

    report = {
        "suite_name": suite_name,
        "suite_description": suite_description,
        "ground_truth_mode": ground_truth_mode,
        "timestamp": timestamp,
        "limitations": _get_limitations_text(ground_truth_mode, has_verdicts),
        "summary": agg,
        "ground_truth": {k: v for k, v in gt_items.items()},
        "ground_truth_sizes": {k: len(v) for k, v in gt_items.items()},
        "results": [_result_to_dict(r) for r in results],
    }

    filename = f"{_slugify(suite_name)}_{timestamp}.json"
    out_path = output_dir / filename

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, default=str)

    return out_path


def generate_markdown(
    suite_name: str,
    results: list[TestResult],
    gt_items: dict[str, list[dict]],
    output_dir: str | Path,
    suite_description: str = "",
    ground_truth_mode: str = "auto",
) -> Path:
    """Generate a detailed, human-readable Markdown report."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    agg = aggregate(results)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%S")
    has_verdicts = _has_any_verdicts(results)

    L = _MarkdownBuilder()

    # ── Title & overview ──
    L(f"# WorkIQ Retrieval Evaluation: {suite_name}")
    L(f"**Generated:** {timestamp}  ")
    L(f"**Ground Truth Mode:** {ground_truth_mode}  ")
    if suite_description:
        L(f"**Description:** {suite_description}  ")
    L()

    # ── Limitations (prominent, before any scores) ──
    L("## Limitations")
    L()
    L(_get_limitations_text(ground_truth_mode, has_verdicts))
    L()

    # ── What is this report? ──
    L("## What This Report Measures")
    L()
    L("This report evaluates how accurately **WorkIQ** (Microsoft 365 Copilot) "
      "retrieves information from your emails, Teams messages, calendar, and other "
      "M365 data. It tests four dimensions:")
    L()
    L("| Test Type | What It Measures | Key Question |")
    L("|-----------|-----------------|--------------|")
    L("| **Recall** | Completeness | *Did WorkIQ find all the items we know exist?* |")
    L("| **Precision** | Accuracy | *Are the items WorkIQ returned actually real?* |")
    L("| **Consistency** | Reliability | *Does the same query give the same answer twice?* |")
    L("| **Empty** | Specificity | *Does WorkIQ correctly return nothing for nonsense queries?* |")
    L()
    if ground_truth_mode == "auto":
        L("**Note on auto-GT mode:** The table above describes what these tests measure "
          "*in principle*. In auto-GT mode, precision and recall are measured against "
          "WorkIQ's own superset output, so they actually measure **internal consistency** "
          "rather than true accuracy.")
        L()

    # ── Ground truth ──
    L("## Ground Truth")
    L()
    if ground_truth_mode == "manual":
        L("Ground truth was provided by manual researcher verification (no superset queries).")
    else:
        L("Ground truth was built automatically by running broad \"show me everything\" "
          "superset queries and extracting all items WorkIQ returned. These act as the "
          "reference set that filtered/interpreted queries are compared against.")
        if ground_truth_mode == "auto":
            L()
            L("> **Caveat:** This is self-referential. If WorkIQ systematically misses items "
              "or hallucinates in both superset and filtered queries, those errors are invisible.")
        L()
        if gt_items:
            L("| Superset Query | Category | Items Found |")
            L("|---------------|----------|-------------|")
            for qid, items in gt_items.items():
                cat = _infer_category(qid)
                L(f"| `{qid}` | {cat} | **{len(items)}** |")
            L()
            total_gt = sum(len(v) for v in gt_items.values())
            L(f"**Total ground truth items:** {total_gt}")
        L()

    # ── Executive summary ──
    L("## Executive Summary")
    L()

    # Precision label depends on mode
    prec_label = "Mean Precision" if ground_truth_mode != "auto" else "Mean Superset Coverage"
    prec_explain_yes = ("Of all items returned, this fraction were verified real"
                        if ground_truth_mode != "auto"
                        else "Of all items returned, this fraction appeared in the superset (internal consistency only)")
    prec_explain_no = "No precision tests in this suite"

    L("| Metric | Value | What It Means |")
    L("|--------|-------|---------------|")
    L(f"| Total Tests | **{agg['total_tests']}** | Number of individual test cases run |")
    L(f"| {prec_label} | **{_fmt_pct(agg['mean_precision'])}** | "
      f"{prec_explain_yes if agg['mean_precision'] is not None else prec_explain_no} |")
    L(f"| Mean Recall | **{_fmt_pct(agg['mean_recall'])}** | "
      f"{'Of all items that should exist, this fraction were actually returned' if agg['mean_recall'] is not None else 'No recall tests in this suite'} |")
    L(f"| Mean Consistency | **{_fmt_pct(agg['mean_consistency'])}** | "
      f"{'How similar results are when the same query runs multiple times (1.0 = identical)' if agg['mean_consistency'] is not None else 'No consistency tests in this suite'} |")
    L(f"| Empty Tests | **{agg['empty_pass_rate']}** passed | "
      f"Queries for nonexistent data that correctly returned zero results |")
    L()

    # ── By data source ──
    if agg["by_category"]:
        L("## Results by Data Source")
        L()
        L("How well WorkIQ performs across different M365 data types:")
        L()
        L("| Data Source | Tests | Precision | Recall | Consistency |")
        L("|-----------|-------|-----------|--------|-------------|")
        for cat, info in sorted(agg["by_category"].items()):
            L(f"| **{cat}** | {info['count']} | "
              f"{_fmt_pct(info['mean_precision'])} | "
              f"{_fmt_pct(info['mean_recall'])} | "
              f"{_fmt_pct(info['mean_consistency'])} |")
        L()

    # ── By test type ──
    if agg["by_type"]:
        L("## Results by Test Type")
        L()
        L("| Test Type | Tests | Precision | Recall | Consistency |")
        L("|-----------|-------|-----------|--------|-------------|")
        for ttype, info in sorted(agg["by_type"].items()):
            L(f"| **{ttype}** | {info['count']} | "
              f"{_fmt_pct(info['mean_precision'])} | "
              f"{_fmt_pct(info['mean_recall'])} | "
              f"{_fmt_pct(info['mean_consistency'])} |")
        L()

    # ── Detailed test results ──
    L("## Detailed Test Results")
    L()

    for r in results:
        L(f"### {r.test_case_id}")
        L()
        L(f"- **Type:** {r.test_type}")
        L(f"- **Category:** {r.category or 'N/A'}")
        L(f"- **Query:** *\"{r.question}\"*" if r.question else "")
        L()

        sd = r.scores_detail

        if r.test_type == "recall":
            _md_recall_detail(L, r, sd)
        elif r.test_type == "precision":
            _md_precision_detail(L, r, sd, ground_truth_mode)
        elif r.test_type == "consistency":
            _md_consistency_detail(L, r, sd)
        elif r.test_type == "empty":
            _md_empty_detail(L, r, sd)
        L()

    # ── Methodology ──
    L("## Methodology")
    L()
    L("### How Scoring Works")
    L()
    L("**Recall** = (items matched in scoped ground truth) / (total scoped ground truth items). "
      "A recall score of 60% means WorkIQ found 60% of what we know exists. "
      "Recall is scored against **scoped ground truth** (the specific items the query "
      "should return, e.g., \"what a specific person actually sent\"), not the full superset. "
      "This ensures the score reflects whether WorkIQ found the right items, "
      "not whether a filtered query returned everything from everyone.")
    L()
    L("**Precision** = (items matched in ground truth) / (total items returned). "
      "A precision of 80% means 80% of what WorkIQ returned is real, and 20% may be "
      "hallucinated or from a different source than the ground truth covers.")
    L()
    if ground_truth_mode == "auto":
        L("**Important:** In auto-GT mode, precision is labeled as **Superset Coverage** "
          "to make clear it only measures whether filtered results appear in the superset. "
          "This is an internal consistency check, not a measure of real-world accuracy.")
        L()
    L("**Consistency** uses Jaccard similarity across repeated runs. "
      "Score of 1.0 means both runs returned identical items; 0.0 means completely different.")
    L()
    L("**Empty** tests simply check whether zero items were returned. Pass = correct behavior.")
    L()
    L("**Matching strategy:** Items are matched primarily by **link/URL** when available "
      "(exact match after normalization). When links are absent, fuzzy text matching "
      "(threshold: 0.7, normalized Levenshtein ratio on sender+summary) is used as fallback.")
    L()

    filename = f"{_slugify(suite_name)}_{timestamp}.md"
    out_path = output_dir / filename

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(L.build())

    return out_path


def generate_html(
    suite_name: str,
    results: list[TestResult],
    gt_items: dict[str, list[dict]],
    output_dir: str | Path,
    suite_description: str = "",
    ground_truth_mode: str = "auto",
) -> Path:
    """Generate a detailed, shareable HTML report."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    agg = aggregate(results)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%S")

    html = _build_html(suite_name, timestamp, agg, results, gt_items, suite_description, ground_truth_mode)

    filename = f"{_slugify(suite_name)}_{timestamp}.html"
    out_path = output_dir / filename

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)

    return out_path


# ---------------------------------------------------------------------------
# Markdown detail helpers
# ---------------------------------------------------------------------------

def _md_recall_detail(L: _MarkdownBuilder, r: TestResult, sd: dict) -> None:
    matched = sd.get("matched", 0)
    total_gt = sd.get("total_gt", 0)
    missed = sd.get("missed", 0)
    total_extracted = sd.get("total_extracted", 0)

    L("**What happened:** WorkIQ was asked a *filtered* question and we checked "
      f"how many of the {total_gt} known ground truth items it returned.")
    L()
    L(f"| Metric | Value | Explanation |")
    L(f"|--------|-------|-------------|")
    L(f"| Recall | **{_fmt_pct(r.recall)}** | {matched} of {total_gt} known items were found |")
    L(f"| Precision | **{_fmt_pct(r.precision)}** | {matched} of {total_extracted} returned items matched ground truth |")
    L(f"| Items returned | {total_extracted} | What WorkIQ gave back for this query |")
    L(f"| Ground truth size | {total_gt} | Total items from the superset query |")
    L(f"| Matched | {matched} | Items that appear in both |")
    L(f"| Missed | {missed} | Ground truth items WorkIQ did not return |")
    L()

    if r.extracted_items:
        L("**Items WorkIQ returned:**")
        L()
        has_verdicts = any(v.is_real is not None or v.is_hallucinated is not None for v in r.verdicts)
        if has_verdicts:
            L("| # | Sender | Summary | Verdict | Notes |")
            L("|---|--------|---------|---------|-------|")
            for i, item in enumerate(r.extracted_items, 1):
                v_str, notes = "Unverified", ""
                if i - 1 < len(r.verdicts):
                    v = r.verdicts[i - 1]
                    if v.is_real:
                        v_str = "Real"
                    elif v.is_hallucinated:
                        v_str = "Hallucinated"
                    notes = v.notes
                L(f"| {i} | {item.sender} | {item.summary[:60]} | {v_str} | {notes} |")
        else:
            L("| # | Sender | Summary |")
            L("|---|--------|---------|")
            for i, item in enumerate(r.extracted_items, 1):
                L(f"| {i} | {item.sender} | {item.summary[:80]} |")
        L()


def _md_precision_detail(L: _MarkdownBuilder, r: TestResult, sd: dict, gt_mode: str = "auto") -> None:
    matched = sd.get("matched", 0)
    unmatched = sd.get("unmatched", 0)
    total_extracted = sd.get("total_extracted", 0)
    verification_mode = sd.get("verification_mode", "auto")
    hallucination_rate = sd.get("hallucination_rate", sd.get("unmatched_rate", 0))
    precision_val = sd.get("precision", sd.get("superset_coverage", r.precision))

    # Choose labels based on verification mode
    if verification_mode == "auto":
        prec_label = "Superset Coverage"
        rate_label = "Unmatched Rate"
        prec_explain = f"{matched} of {total_extracted} returned items found in superset"
        rate_explain = f"{unmatched} of {total_extracted} items NOT in superset"
        verified_label = "In superset"
        suspect_label = "Not in superset"
    else:
        prec_label = "Precision (Verified)"
        rate_label = "Hallucination Rate"
        prec_explain = f"{matched} of {total_extracted} items verified real by researcher"
        rate_explain = f"{unmatched} of {total_extracted} items researcher could not verify"
        verified_label = "Verified real"
        suspect_label = "Unverified / suspect"

    L("**What happened:** WorkIQ was asked an *interpretive* question and we checked "
      "whether each item it returned actually exists in the ground truth.")
    L()
    L(f"| Metric | Value | Explanation |")
    L(f"|--------|-------|-------------|")
    L(f"| {prec_label} | **{_fmt_pct(precision_val)}** | {prec_explain} |")
    L(f"| {rate_label} | **{_fmt_pct(hallucination_rate)}** | {rate_explain} |")
    L(f"| Items returned | {total_extracted} | What WorkIQ gave back |")
    L(f"| {verified_label} | {matched} | Found in ground truth |")
    L(f"| {suspect_label} | {unmatched} | Not found in ground truth |")
    L()

    if unmatched > 0 and verification_mode == "auto":
        L("**Note:** Unmatched items are not necessarily hallucinated. They may come "
          "from data outside the superset query's scope (e.g., a different time window "
          "or data type), or the fuzzy matching threshold (0.7) may be too strict. "
          "**To know for sure, use hybrid mode with researcher verification.**")
        L()

    if r.extracted_items:
        L("**Items WorkIQ returned:**")
        L()
        has_verdicts = any(v.is_real is not None or v.is_hallucinated is not None for v in r.verdicts)
        if has_verdicts:
            L("| # | Sender | Summary | Verdict | Notes |")
            L("|---|--------|---------|---------|-------|")
            for i, item in enumerate(r.extracted_items, 1):
                v_str, notes = "", ""
                if i - 1 < len(r.verdicts):
                    v = r.verdicts[i - 1]
                    if v.is_real:
                        v_str = "Real"
                    elif v.is_hallucinated:
                        v_str = "Hallucinated"
                    else:
                        v_str = "Unverified"
                    notes = v.notes
                L(f"| {i} | {item.sender} | {item.summary[:60]} | {v_str} | {notes} |")
        else:
            L("| # | Sender | Summary |")
            L("|---|--------|---------|")
            for i, item in enumerate(r.extracted_items, 1):
                L(f"| {i} | {item.sender} | {item.summary[:80]} |")
        L()


def _md_consistency_detail(L: _MarkdownBuilder, r: TestResult, sd: dict) -> None:
    run_sizes = sd.get("run_sizes", [])
    pairwise = sd.get("pairwise_scores", [])

    L("**What happened:** The same query was run multiple times and results were "
      "compared to see if WorkIQ gives consistent answers.")
    L()
    L(f"| Metric | Value | Explanation |")
    L(f"|--------|-------|-------------|")
    L(f"| Consistency | **{_fmt_pct(r.consistency_score)}** | "
      f"Jaccard similarity across runs (1.0 = identical results) |")
    for i, size in enumerate(run_sizes, 1):
        L(f"| Run {i} items | {size} | Number of items returned in run {i} |")
    if pairwise:
        for i, score in enumerate(pairwise, 1):
            L(f"| Pairwise score {i} | {_fmt_pct(score)} | Similarity between run pair |")
    L()

    if r.consistency_score is not None and r.consistency_score >= 0.9:
        L("**Interpretation:** Excellent consistency. WorkIQ returns nearly identical "
          "results for the same query, which means you can trust repeated queries to "
          "give stable answers.")
    elif r.consistency_score is not None and r.consistency_score >= 0.6:
        L("**Interpretation:** Moderate consistency. Most items are the same across runs, "
          "but some variation exists. This could be due to WorkIQ's ranking/truncation "
          "behavior or non-deterministic response generation.")
    elif r.consistency_score is not None:
        L("**Interpretation:** Low consistency. The same query returns significantly "
          "different results each time. This is a reliability concern — downstream "
          "processes that depend on WorkIQ may get inconsistent data.")
    L()


def _md_empty_detail(L: _MarkdownBuilder, r: TestResult, sd: dict) -> None:
    passed = sd.get("passed", False)
    item_count = sd.get("item_count", 0)

    L("**What happened:** A query for data that should not exist was sent to WorkIQ. "
      "The expected behavior is zero items returned.")
    L()
    if passed:
        L(f"**Result: PASS.** WorkIQ correctly returned 0 items. It did not hallucinate "
          f"data for a nonexistent source.")
    else:
        L(f"**Result: FAIL.** WorkIQ returned **{item_count} item(s)** for a query that "
          f"should have returned nothing. This indicates a hallucination problem.")
        L()
        if r.extracted_items:
            L("**Hallucinated items:**")
            L()
            L("| # | Sender | Summary |")
            L("|---|--------|---------|")
            for i, item in enumerate(r.extracted_items, 1):
                L(f"| {i} | {item.sender} | {item.summary[:80]} |")
    L()


# ---------------------------------------------------------------------------
# HTML builder
# ---------------------------------------------------------------------------

def _build_html(
    suite_name: str,
    timestamp: str,
    agg: dict,
    results: list[TestResult],
    gt_items: dict[str, list[dict]],
    suite_description: str,
    ground_truth_mode: str,
) -> str:
    """Build detailed HTML report."""

    has_verdicts = _has_any_verdicts(results)
    limitations_text = _get_limitations_text(ground_truth_mode, has_verdicts)

    # Build GT section
    gt_rows = ""
    total_gt = 0
    for qid, items in gt_items.items():
        cat = _infer_category(qid)
        gt_rows += f"<tr><td><code>{qid}</code></td><td>{cat}</td><td><strong>{len(items)}</strong></td></tr>\n"
        total_gt += len(items)

    # Precision label for summary
    prec_label = "Mean Precision" if ground_truth_mode != "auto" else "Mean Superset Coverage"
    prec_explain = ("Of all items returned, this fraction were verified real"
                    if ground_truth_mode != "auto"
                    else "Of all items returned, this fraction appeared in the superset (internal consistency)")

    # Build summary table
    summary_rows = f"""
        <tr><td>Total Tests</td><td><strong>{agg['total_tests']}</strong></td>
            <td>Number of individual test cases run</td></tr>
        <tr><td>{prec_label}</td><td><strong>{_fmt_pct(agg['mean_precision'])}</strong></td>
            <td>{prec_explain}</td></tr>
        <tr><td>Mean Recall</td><td><strong>{_fmt_pct(agg['mean_recall'])}</strong></td>
            <td>Of all known items, this fraction were actually returned</td></tr>
        <tr><td>Mean Consistency</td><td><strong>{_fmt_pct(agg['mean_consistency'])}</strong></td>
            <td>How similar results are across repeated identical queries</td></tr>
        <tr><td>Empty Tests</td><td><strong>{agg['empty_pass_rate']}</strong> passed</td>
            <td>Nonsense queries that correctly returned nothing</td></tr>
    """

    # Build category breakdown
    cat_rows = ""
    for cat, info in sorted(agg.get("by_category", {}).items()):
        cat_rows += f"""<tr>
            <td><strong>{cat}</strong></td><td>{info['count']}</td>
            <td>{_fmt_pct(info['mean_precision'])}</td>
            <td>{_fmt_pct(info['mean_recall'])}</td>
            <td>{_fmt_pct(info['mean_consistency'])}</td>
        </tr>\n"""

    # Build detailed test sections
    test_sections = ""
    for r in results:
        test_sections += _html_test_detail(r, ground_truth_mode)

    # GT caveat for auto mode
    gt_caveat = ""
    if ground_truth_mode == "auto":
        gt_caveat = ('<div class="note">This is self-referential. If WorkIQ systematically '
                     'misses items or hallucinates in both superset and filtered queries, '
                     'those errors are invisible.</div>')

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>WorkIQ Eval: {suite_name}</title>
    <style>
        * {{ box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            max-width: 1040px;
            margin: 2rem auto;
            padding: 0 1.5rem;
            color: #1a1a1a;
            background: #f8fafc;
            line-height: 1.6;
        }}
        h1 {{ color: #1e40af; border-bottom: 3px solid #1e40af; padding-bottom: 0.5rem; margin-bottom: 0.3rem; }}
        h2 {{ color: #374151; margin-top: 2.5rem; border-bottom: 1px solid #e5e7eb; padding-bottom: 0.4rem; }}
        h3 {{ color: #1e40af; margin-top: 2rem; }}
        .meta {{ color: #6b7280; font-size: 0.9rem; margin-bottom: 2rem; }}
        .description {{ color: #4b5563; font-style: italic; margin-bottom: 1.5rem; }}

        .limitations {{
            background: #fffbeb;
            border: 2px solid #f59e0b;
            border-radius: 8px;
            padding: 1rem 1.5rem;
            margin: 1.5rem 0;
            font-size: 0.9rem;
            color: #92400e;
        }}
        .limitations.verified {{
            background: #f0fdf4;
            border-color: #22c55e;
            color: #166534;
        }}

        .metric-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
            gap: 1rem;
            margin: 1.5rem 0;
        }}
        .metric-card {{
            background: white;
            border: 1px solid #e5e7eb;
            border-radius: 10px;
            padding: 1.4rem;
            text-align: center;
            transition: box-shadow 0.2s;
        }}
        .metric-card:hover {{ box-shadow: 0 4px 12px rgba(0,0,0,0.08); }}
        .metric-card .value {{ font-size: 2.2rem; font-weight: 700; color: #1e40af; }}
        .metric-card .label {{ font-size: 0.82rem; color: #6b7280; margin-top: 0.3rem; }}
        .metric-card .explain {{ font-size: 0.75rem; color: #9ca3af; margin-top: 0.5rem; line-height: 1.3; }}

        table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 8px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.08); margin: 1rem 0; }}
        th {{ background: #f1f5f9; padding: 0.7rem 1rem; text-align: left; font-weight: 600; font-size: 0.82rem; color: #475569; text-transform: uppercase; letter-spacing: 0.03em; }}
        td {{ padding: 0.65rem 1rem; border-top: 1px solid #e5e7eb; font-size: 0.9rem; }}
        tr:hover td {{ background: #f8fafc; }}

        .test-card {{
            background: white;
            border: 1px solid #e5e7eb;
            border-radius: 10px;
            padding: 1.5rem;
            margin: 1.5rem 0;
            box-shadow: 0 1px 3px rgba(0,0,0,0.05);
        }}
        .test-card h3 {{ margin-top: 0; }}
        .test-meta {{ display: flex; gap: 1.5rem; flex-wrap: wrap; margin: 0.5rem 0 1rem; font-size: 0.85rem; color: #6b7280; }}
        .test-meta span {{ background: #f1f5f9; padding: 0.2rem 0.7rem; border-radius: 4px; }}
        .query {{ background: #eff6ff; border-left: 3px solid #3b82f6; padding: 0.6rem 1rem; margin: 0.8rem 0; font-style: italic; color: #1e40af; border-radius: 0 6px 6px 0; }}
        .interpretation {{ background: #f0fdf4; border-left: 3px solid #22c55e; padding: 0.6rem 1rem; margin: 1rem 0; color: #166534; border-radius: 0 6px 6px 0; }}
        .interpretation.warn {{ background: #fffbeb; border-left-color: #f59e0b; color: #92400e; }}
        .interpretation.error {{ background: #fef2f2; border-left-color: #ef4444; color: #991b1b; }}

        .badge {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 4px; font-size: 0.78rem; font-weight: 600; }}
        .badge-pass {{ background: #dcfce7; color: #166534; }}
        .badge-fail {{ background: #fef2f2; color: #991b1b; }}
        .badge-real {{ background: #dcfce7; color: #166534; }}
        .badge-hallucinated {{ background: #fef2f2; color: #991b1b; }}
        .badge-unverified {{ background: #fefce8; color: #854d0e; }}

        .note {{ background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 0.7rem 1rem; margin: 0.8rem 0; font-size: 0.85rem; color: #92400e; }}

        .methodology {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 1.5rem; margin-top: 2rem; }}
        .methodology h3 {{ margin-top: 0; }}
        .methodology p {{ font-size: 0.9rem; color: #475569; }}
    </style>
</head>
<body>
    <h1>WorkIQ Retrieval Evaluation</h1>
    <p class="meta"><strong>{suite_name}</strong> &mdash; Generated {timestamp} &mdash; GT Mode: {ground_truth_mode}</p>
    {"<p class='description'>" + suite_description + "</p>" if suite_description else ""}

    <!-- Limitations -->
    <div class="limitations{' verified' if ground_truth_mode != 'auto' and has_verdicts else ''}">
        <strong>{"Limitations" if ground_truth_mode == "auto" else "Verification Status"}:</strong>
        {limitations_text}
    </div>

    <!-- What this report measures -->
    <h2>What This Report Measures</h2>
    <p>This report evaluates how accurately <strong>WorkIQ</strong> (Microsoft 365 Copilot) retrieves information from your M365 data. Four dimensions are tested:</p>
    <table>
        <tr><th>Test Type</th><th>Measures</th><th>Key Question</th></tr>
        <tr><td><strong>Recall</strong></td><td>Completeness</td><td>Did WorkIQ find all the items we know exist?</td></tr>
        <tr><td><strong>Precision</strong></td><td>Accuracy</td><td>Are the items WorkIQ returned actually real?</td></tr>
        <tr><td><strong>Consistency</strong></td><td>Reliability</td><td>Does the same query give the same answer twice?</td></tr>
        <tr><td><strong>Empty</strong></td><td>Specificity</td><td>Does WorkIQ correctly return nothing for nonsense queries?</td></tr>
    </table>

    <!-- Ground Truth -->
    <h2>Ground Truth</h2>
    <p>Ground truth was built by running broad &ldquo;show me everything&rdquo; superset queries. These serve as the reference set that filtered/interpreted queries are scored against.</p>
    {gt_caveat}
    <table>
        <tr><th>Superset Query</th><th>Category</th><th>Items Found</th></tr>
        {gt_rows}
    </table>
    <p><strong>Total ground truth items: {total_gt}</strong></p>

    <!-- Executive Summary -->
    <h2>Executive Summary</h2>
    <div class="metric-grid">
        <div class="metric-card">
            <div class="value">{agg['total_tests']}</div>
            <div class="label">Total Tests</div>
            <div class="explain">Individual test cases executed</div>
        </div>
        <div class="metric-card">
            <div class="value">{_fmt_pct(agg['mean_precision'])}</div>
            <div class="label">{prec_label}</div>
            <div class="explain">{prec_explain}</div>
        </div>
        <div class="metric-card">
            <div class="value">{_fmt_pct(agg['mean_recall'])}</div>
            <div class="label">Mean Recall</div>
            <div class="explain">Fraction of known items that were actually returned</div>
        </div>
        <div class="metric-card">
            <div class="value">{_fmt_pct(agg['mean_consistency'])}</div>
            <div class="label">Mean Consistency</div>
            <div class="explain">Similarity across repeated identical queries</div>
        </div>
        <div class="metric-card">
            <div class="value">{agg['empty_pass_rate']}</div>
            <div class="label">Empty Tests Passed</div>
            <div class="explain">Nonsense queries that correctly returned nothing</div>
        </div>
    </div>

    <table>
        <tr><th>Metric</th><th>Value</th><th>What It Means</th></tr>
        {summary_rows}
    </table>

    <!-- By Data Source -->
    <h2>Results by Data Source</h2>
    <p>Performance broken down by M365 data type:</p>
    <table>
        <tr><th>Data Source</th><th>Tests</th><th>Precision</th><th>Recall</th><th>Consistency</th></tr>
        {cat_rows}
    </table>

    <!-- Detailed Results -->
    <h2>Detailed Test Results</h2>
    <p>Each test case below shows the exact query sent to WorkIQ, what it returned, how it scored, and what the scores mean.</p>
    {test_sections}

    <!-- Methodology -->
    <div class="methodology">
        <h3>Methodology</h3>
        <p><strong>Recall</strong> = matched / scoped_ground_truth. Measures completeness. Recall is scored against <em>scoped</em> ground truth (the specific items the query should return), not the full superset.</p>
        <p><strong>Precision</strong> = matched / extracted. Measures accuracy. {
            'In auto-GT mode this is labeled <strong>Superset Coverage</strong> since it only measures internal consistency, not real-world accuracy.'
            if ground_truth_mode == 'auto' else
            'Unmatched items may be hallucinated or from outside the ground truth scope.'
        }</p>
        <p><strong>Consistency</strong> = Jaccard similarity across runs. 1.0 means identical; 0.0 means completely different results.</p>
        <p><strong>Empty</strong> = pass if zero items returned for a nonsense query.</p>
        <p><strong>Matching:</strong> Items are matched primarily by <strong>link/URL</strong> when available (exact match after normalization). When links are absent, fuzzy text matching (threshold: 0.7, normalized Levenshtein on sender+summary) is used as fallback.</p>
    </div>
</body>
</html>"""


def _html_test_detail(r: TestResult, ground_truth_mode: str = "auto") -> str:
    """Build HTML for a single test case detail card."""
    sd = r.scores_detail

    query_html = f'<div class="query">{r.question}</div>' if r.question else ""

    # Build metrics table based on type
    metrics = ""
    interpretation = ""

    if r.test_type == "recall":
        matched = sd.get("matched", 0)
        total_gt = sd.get("total_gt", 0)
        missed = sd.get("missed", 0)
        total_ext = sd.get("total_extracted", 0)
        metrics = f"""
        <table>
            <tr><th>Metric</th><th>Value</th><th>Explanation</th></tr>
            <tr><td>Recall</td><td><strong>{_fmt_pct(r.recall)}</strong></td><td>{matched} of {total_gt} known items were found</td></tr>
            <tr><td>Precision</td><td><strong>{_fmt_pct(r.precision)}</strong></td><td>{matched} of {total_ext} returned items matched ground truth</td></tr>
            <tr><td>Items returned</td><td>{total_ext}</td><td>What WorkIQ gave back for this query</td></tr>
            <tr><td>Ground truth size</td><td>{total_gt}</td><td>Total items from the superset query</td></tr>
            <tr><td>Matched</td><td>{matched}</td><td>Items found in both</td></tr>
            <tr><td>Missed</td><td>{missed}</td><td>Known items WorkIQ did not return</td></tr>
        </table>"""

    elif r.test_type == "precision":
        matched = sd.get("matched", 0)
        unmatched = sd.get("unmatched", 0)
        total_ext = sd.get("total_extracted", 0)
        verification_mode = sd.get("verification_mode", "auto")
        hall_rate = sd.get("hallucination_rate", sd.get("unmatched_rate", 0))
        precision_val = sd.get("precision", sd.get("superset_coverage", r.precision))

        if verification_mode == "auto":
            prec_lbl = "Superset Coverage"
            rate_lbl = "Unmatched Rate"
        else:
            prec_lbl = "Precision (Verified)"
            rate_lbl = "Hallucination Rate"

        metrics = f"""
        <table>
            <tr><th>Metric</th><th>Value</th><th>Explanation</th></tr>
            <tr><td>{prec_lbl}</td><td><strong>{_fmt_pct(precision_val)}</strong></td><td>{matched} of {total_ext} items {'found in superset' if verification_mode == 'auto' else 'verified real'}</td></tr>
            <tr><td>{rate_lbl}</td><td><strong>{_fmt_pct(hall_rate)}</strong></td><td>{unmatched} of {total_ext} items {'not in superset' if verification_mode == 'auto' else 'not verified'}</td></tr>
            <tr><td>Items returned</td><td>{total_ext}</td><td>What WorkIQ gave back</td></tr>
            <tr><td>{'In superset' if verification_mode == 'auto' else 'Verified real'}</td><td>{matched}</td><td>Found in ground truth</td></tr>
            <tr><td>{'Not in superset' if verification_mode == 'auto' else 'Unverified'}</td><td>{unmatched}</td><td>Not found in ground truth</td></tr>
        </table>"""
        if unmatched > 0 and verification_mode == "auto":
            interpretation = ('<div class="note">Unmatched items are not necessarily hallucinated. '
                            'They may come from data outside the superset query\'s scope, or the '
                            'fuzzy matching threshold (0.7) may be too strict. '
                            '<strong>Use hybrid mode with researcher verification to confirm.</strong></div>')

    elif r.test_type == "consistency":
        run_sizes = sd.get("run_sizes", [])
        pairwise = sd.get("pairwise_scores", [])
        run_rows = "".join(f"<tr><td>Run {i+1} items</td><td>{s}</td><td>Items returned in run {i+1}</td></tr>"
                          for i, s in enumerate(run_sizes))
        pw_rows = "".join(f"<tr><td>Pair {i+1}</td><td>{_fmt_pct(s)}</td><td>Similarity between runs</td></tr>"
                         for i, s in enumerate(pairwise))
        metrics = f"""
        <table>
            <tr><th>Metric</th><th>Value</th><th>Explanation</th></tr>
            <tr><td>Consistency</td><td><strong>{_fmt_pct(r.consistency_score)}</strong></td><td>Jaccard similarity (1.0 = identical)</td></tr>
            {run_rows}{pw_rows}
        </table>"""
        if r.consistency_score is not None:
            if r.consistency_score >= 0.9:
                interpretation = '<div class="interpretation">Excellent consistency — WorkIQ returns nearly identical results for repeated queries.</div>'
            elif r.consistency_score >= 0.6:
                interpretation = '<div class="interpretation warn">Moderate consistency — most items match but some variation exists across runs.</div>'
            else:
                interpretation = '<div class="interpretation error">Low consistency — the same query returns significantly different results each time.</div>'

    elif r.test_type == "empty":
        passed = sd.get("passed", False)
        item_count = sd.get("item_count", 0)
        badge = '<span class="badge badge-pass">PASS</span>' if passed else '<span class="badge badge-fail">FAIL</span>'
        metrics = f"""
        <table>
            <tr><th>Metric</th><th>Value</th><th>Explanation</th></tr>
            <tr><td>Result</td><td>{badge}</td><td>{"Correctly returned 0 items" if passed else f"Returned {item_count} items (expected 0)"}</td></tr>
            <tr><td>Items returned</td><td>{item_count}</td><td>{"No hallucination detected" if passed else "These items are hallucinated"}</td></tr>
        </table>"""

    # Build items table
    items_html = ""
    if r.extracted_items:
        has_verdicts = any(v.is_real is not None or v.is_hallucinated is not None for v in r.verdicts)
        item_rows = ""
        for i, item in enumerate(r.extracted_items):
            verdict_html = ""
            notes = ""
            if has_verdicts and i < len(r.verdicts):
                v = r.verdicts[i]
                if v.is_real:
                    verdict_html = '<span class="badge badge-real">Real</span>'
                elif v.is_hallucinated:
                    verdict_html = '<span class="badge badge-hallucinated">Hallucinated</span>'
                else:
                    verdict_html = '<span class="badge badge-unverified">Unverified</span>'
                notes = v.notes
            link_html = f' <a href="{item.link}" target="_blank">[link]</a>' if item.link else ""
            cols = f"<td>{i+1}</td><td>{item.sender}</td><td>{item.summary[:80]}{link_html}</td>"
            if has_verdicts:
                cols += f"<td>{verdict_html}</td><td>{notes}</td>"
            item_rows += f"<tr>{cols}</tr>\n"

        headers = "<th>#</th><th>Sender</th><th>Summary</th>"
        if has_verdicts:
            headers += "<th>Verdict</th><th>Notes</th>"
        items_html = f"""
        <h4>Items Returned</h4>
        <table><tr>{headers}</tr>{item_rows}</table>"""

    return f"""
    <div class="test-card">
        <h3>{r.test_case_id}</h3>
        <div class="test-meta">
            <span>Type: <strong>{r.test_type}</strong></span>
            <span>Category: <strong>{r.category or 'N/A'}</strong></span>
        </div>
        {query_html}
        {metrics}
        {interpretation}
        {items_html}
    </div>"""


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

class _MarkdownBuilder:
    """Simple line-by-line Markdown builder."""
    def __init__(self):
        self._lines: list[str] = []

    def __call__(self, line: str = ""):
        self._lines.append(line)

    def build(self) -> str:
        return "\n".join(self._lines)


def _result_to_dict(r: TestResult) -> dict:
    """Convert a TestResult to a serializable dict."""
    return {
        "test_case_id": r.test_case_id,
        "test_type": r.test_type,
        "category": r.category,
        "question": r.question,
        "raw_response": r.raw_response,
        "extracted_items": [
            {
                "sender": item.sender,
                "summary": item.summary,
                "category": item.category,
                "link": item.link,
                "raw_evidence": item.raw_evidence,
            }
            for item in r.extracted_items
        ],
        "verdicts": [
            {
                "is_real": v.is_real,
                "is_hallucinated": v.is_hallucinated,
                "matched_gt_id": v.matched_gt_id,
                "notes": v.notes,
            }
            for v in r.verdicts
        ],
        "scores_detail": r.scores_detail,
        "precision": r.precision,
        "recall": r.recall,
        "consistency_score": r.consistency_score,
        "timestamp": r.timestamp,
    }


def _fmt_pct(value: float | None) -> str:
    """Format a float as percentage string."""
    if value is None:
        return "N/A"
    return f"{value:.0%}"


def _slugify(text: str) -> str:
    """Convert text to a filename-safe slug."""
    slug = text.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "_", slug)
    return slug


def _infer_category(query_id: str) -> str:
    """Infer category from a superset query ID like 'sup_teams_all'."""
    for cat in ("teams", "email", "calendar", "transcripts", "docs"):
        if cat in query_id.lower():
            return cat
    return "unknown"
