# workiq-eval

Evaluate how accurately **WorkIQ** (Microsoft 365 Copilot) retrieves information from your M365 data — emails, Teams messages, calendar, and transcripts.

## Why This Exists

WorkIQ is great at retrieving raw content but struggles with interpretation. When asked "what are my action items?", it can return outdated or hallucinated items alongside real ones. In our testing:

- **Direct interpretation:** 31% accuracy (11 of 16 items were outdated)
- **Extract-first (raw retrieval + Claude extraction):** 100% accuracy (8 of 8 real)

This tool helps you measure that for your own data, with human-in-the-loop verification to catch errors that automated scoring misses.

## How It Works

```
┌─────────────┐     ┌──────────────┐     ┌────────────────────┐     ┌───────────┐     ┌────────┐
│ WorkIQ query │ ──▶ │ Extract items │ ──▶ │ Researcher verifies │ ──▶ │ Score     │ ──▶ │ Report │
└─────────────┘     └──────────────┘     └────────────────────┘     └───────────┘     └────────┘
```

1. **Define test suites** in YAML — what queries to run, what items you expect
2. **Run queries** against WorkIQ via the MCP tool
3. **Verify results** — the researcher confirms which items are real (human-in-the-loop)
4. **Score** — Python computes precision, recall, consistency
5. **Report** — generates JSON, Markdown, and HTML reports

## Quick Start

### 1. Customize a suite

Edit `suites/example_suite.yaml` — replace placeholder sender names and expected items with people and topics from your actual M365 data:

```yaml
test_cases:
  - id: recall_specific_sender
    type: recall
    category: teams
    question: "Show me messages from <YOUR_COLLEAGUE> since {since}"
    expected_items:
      - sender: "<Their Full Name>"
        summary_contains: "<keyword from a message you know they sent>"
```

### 2. Run the evaluation

With Claude Code and the WorkIQ MCP tool configured:

```
Run the workiq-eval suite: suites/example_suite.yaml
```

Claude will orchestrate the full pipeline — querying WorkIQ, extracting items, asking you to verify, scoring, and generating reports.

### 3. Review reports

Reports are generated in `results/` as JSON, Markdown, and HTML.

## Test Types

| Type | What It Measures | Key Question |
|------|-----------------|--------------|
| **Recall** | Completeness | Did WorkIQ find all the items we know exist? |
| **Precision** | Accuracy | Are the items WorkIQ returned actually real? |
| **Consistency** | Reliability | Does the same query give the same answer twice? |
| **Empty** | Specificity | Does WorkIQ correctly return nothing for nonsense queries? |

## Ground Truth Modes

| Mode | Description |
|------|-------------|
| **auto** | Scores against WorkIQ's own superset output. Measures internal consistency only — systematic errors are invisible. |
| **hybrid** | Superset + researcher verifies every item. This is the recommended mode for real accuracy measurement. |
| **manual** | No superset queries. Researcher provides all ground truth independently. |

## Key Finding: Extract First, Interpret Second

The most important result from our evaluation: **don't ask WorkIQ to interpret your data — ask it for raw content, then extract insights yourself.**

| Approach | Accuracy | Items Found | Hallucinated |
|----------|----------|-------------|-------------|
| Ask WorkIQ "what are my tasks?" | 31% | 5 real / 16 total | 11 |
| Get raw messages → Claude extracts tasks | 100% | 8 real / 8 total | 0 |

WorkIQ is reliable for raw retrieval (89-100% consistency) but unreliable for interpretation (pulls in outdated context, generates plausible but wrong summaries).

## Project Structure

```
workiq-eval/
├── SKILL.md                    # Orchestration pipeline for Claude
├── suites/                     # Test suite definitions (YAML)
│   ├── example_suite.yaml      # Minimal starter suite
│   └── retrieval_baseline.yaml # Comprehensive baseline template
├── workiq_eval/                # Python scoring & reporting
│   ├── loader.py               # YAML suite parser & validator
│   ├── models.py               # Data models (TestCase, TestResult, etc.)
│   ├── scorer.py               # Scoring functions (recall, precision, etc.)
│   ├── reporter.py             # Report generation (JSON, MD, HTML)
│   └── utils.py                # Fuzzy matching & link-based matching
├── tests/                      # Unit tests (pytest)
└── results/                    # Generated reports (gitignored)
```

## Running Tests

```bash
pytest tests/ -v
```

## Requirements

- Python 3.10+
- PyYAML (`pip install pyyaml`)
- Claude Code with WorkIQ MCP tool access
- pytest (for running unit tests)
