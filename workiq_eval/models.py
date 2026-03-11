"""Data models for WorkIQ evaluation."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TestCase:
    """A single test case in an evaluation suite."""

    id: str
    type: str  # "recall" | "precision" | "consistency" | "empty"
    category: str  # "teams" | "email" | "calendar" | "transcripts" | "docs"
    question: str
    expected_items: list[dict] = field(default_factory=list)
    superset_ref: str | None = None
    runs: int = 1


@dataclass
class ExtractedItem:
    """An item extracted from a WorkIQ response."""

    sender: str
    summary: str
    category: str = ""
    link: str = ""
    raw_evidence: str = ""


@dataclass
class ItemVerdict:
    """Verification verdict for a single extracted item."""

    item: ExtractedItem
    is_real: bool | None = None  # True/False/None(unverified)
    is_hallucinated: bool | None = None
    matched_gt_id: str = ""
    notes: str = ""


@dataclass
class SupersetQuery:
    """A broad query used to build ground truth automatically."""

    id: str
    category: str
    question: str


@dataclass
class TestSuite:
    """A complete evaluation suite."""

    name: str
    description: str
    window: dict = field(default_factory=dict)
    ground_truth_mode: str = "auto"  # "auto" | "manual" | "hybrid"
    superset_queries: list[SupersetQuery] = field(default_factory=list)
    test_cases: list[TestCase] = field(default_factory=list)


@dataclass
class TestResult:
    """Result from running a single test case."""

    test_case_id: str
    test_type: str
    raw_response: str
    extracted_items: list[ExtractedItem] = field(default_factory=list)
    verdicts: list[ItemVerdict] = field(default_factory=list)
    precision: float | None = None
    recall: float | None = None
    consistency_score: float | None = None
    timestamp: str = ""
    category: str = ""
    question: str = ""
    scores_detail: dict = field(default_factory=dict)  # Raw scorer output
