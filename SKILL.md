# WorkIQ Retrieval Accuracy Evaluation

Standalone tool for systematically measuring WorkIQ (M365 Copilot) retrieval accuracy against your own M365 data.

## Usage

```
/workiq-eval run <suite_file>          # Run a full eval suite
/workiq-eval run <suite_file> --manual # Force manual verification mode
```

## Setup

1. Clone this repo
2. Ensure you have access to WorkIQ (M365 Copilot) via the `mcp__workiq__ask_work_iq` MCP tool
3. Customize the YAML suite files in `suites/` with your own sender names, expected items, and time windows
4. Run the evaluation

## Orchestration Pipeline

When the user asks to run an eval suite, follow these steps exactly:

### Step 0: Load Suite

```python
import sys; sys.path.insert(0, "<path-to-workiq-eval>")
from workiq_eval.loader import load_suite
suite = load_suite("suites/<suite_file>.yaml")
```

Read the suite to understand: test cases, superset queries, ground truth mode, time window.
Replace `{since}` in all questions with the `window.since` value.

### Step 1: Run Superset Queries (auto/hybrid GT mode)

For each entry in `suite.superset_queries`:

1. Call `mcp__workiq__ask_work_iq` with the query text
2. From the response, extract structured items as a JSON list:
   ```json
   [{"sender": "Name", "summary": "What was discussed", "category": "teams", "link": "https://teams.microsoft.com/l/message/..."}]
   ```
3. Store as `ground_truth[query_id] = items`

**IMPORTANT: Always extract `link` fields.** WorkIQ responses include links (Teams message URLs, Outlook ItemIDs, calendar event IDs). These are stable, unique identifiers used for matching. If a link is present in the response, it MUST be captured.

**Skip this step** if `ground_truth_mode == "manual"`.

### Step 2: Run Test Case Queries + Researcher Verification

For each `test_case` in the suite:

1. Call `mcp__workiq__ask_work_iq` with the test case question
2. Extract structured items from the response (same JSON format as Step 1 — **always include links**)
3. For **consistency** tests: repeat the query `runs` times, store each run's items separately
4. Record the raw response text for each query

#### Step 2.5: Researcher Verification (hybrid/manual mode — MANDATORY)

**This is the most important step.** The researcher is the only real source of ground truth — they know their actual inbox, Teams messages, and calendar. Do NOT skip this step.

After extracting items for each test case, present them to the researcher BEFORE scoring:

**For recall tests:**
```
WorkIQ returned these N items for '<query>':
  1. <sender> — <summary> [link]
  2. <sender> — <summary> [link]
  ...

Are these all real messages you actually received?
Are there any messages that are MISSING from this list?
```

**For precision tests:**
```
WorkIQ returned these N items for '<query>':
  1. <sender> — <summary> [link]
  2. <sender> — <summary> [link]
  ...

For each item: Is this a real item from a real conversation?
(real / hallucinated / uncertain)
```

**For empty tests:**
```
WorkIQ returned N items for '<nonsense query>'. Expected 0. Correct? (y/n)
```

**Record the researcher's answers** as `ItemVerdict` objects:
- `is_real=True` → researcher confirms this is a real item
- `is_hallucinated=True` → researcher says this item is fabricated
- `is_real=None, is_hallucinated=None` → uncertain / unable to verify
- `notes` → any additional context from the researcher

**The researcher's answers become the ground truth.** Not WorkIQ's superset. Not manually-written YAML. The actual human who owns the data.

**Skip this step ONLY if `ground_truth_mode == "auto"`.** In auto mode, acknowledge that all scores measure internal consistency only.

### Step 3: Score

Run Python scoring for each test case:

```python
from workiq_eval.scorer import score_recall, score_precision, score_consistency, score_empty

# For recall tests:
# IMPORTANT: Use expected_items as ground truth, NOT the full superset.
# expected_items defines the scoped GT for the specific query.
scoped_gt = tc.expected_items  # From the YAML test case
result = score_recall(extracted_items, scoped_gt, threshold=0.7)

# For precision tests:
# In auto mode: compare against superset (internal consistency check)
# In hybrid/manual mode: use researcher verdicts for real accuracy
result = score_precision(
    extracted_items,
    ground_truth[tc.superset_ref],
    threshold=0.7,
    verification_mode="auto"  # or "verified" if researcher confirmed items
)

# For consistency tests:
result = score_consistency([run1_items, run2_items, ...], threshold=0.7)

# For empty tests:
result = score_empty(extracted_items)
```

Build `TestResult` objects from the scores. If researcher verdicts were collected, attach them to the TestResult.

### Step 4: Generate Reports

```python
from workiq_eval.reporter import generate_json, generate_markdown, generate_html

output_dir = "<path-to-workiq-eval>/results"
generate_json(suite.name, results, ground_truth, output_dir,
              suite_description=suite.description,
              ground_truth_mode=suite.ground_truth_mode)
generate_markdown(suite.name, results, ground_truth, output_dir,
                  suite_description=suite.description,
                  ground_truth_mode=suite.ground_truth_mode)
generate_html(suite.name, results, ground_truth, output_dir,
              suite_description=suite.description,
              ground_truth_mode=suite.ground_truth_mode)
```

Report the file paths and key metrics to the researcher.

## Key Principles

1. **Claude extracts, Python scores.** WorkIQ returns unstructured text. Claude parses it into structured JSON items. Python handles all deterministic scoring and report generation.

2. **Raw content over interpretation.** When extracting items from WorkIQ responses, capture what was explicitly stated — sender names, subjects, dates, action items. Do NOT infer or embellish.

3. **Every item needs evidence.** When extracting items, include the verbatim snippet from the WorkIQ response as `raw_evidence`.

4. **Always extract links.** WorkIQ responses include links (Teams URLs, Outlook IDs, calendar event IDs). These are stable identifiers used for link-based matching. Always capture them in the `link` field.

5. **Threshold = 0.7.** Default fuzzy matching threshold for item comparison. Can be adjusted per suite if needed.

6. **Matching strategy: links first, text second.** Items are matched primarily by normalized link/URL (exact match). When links are absent, fuzzy text matching (sender + summary) is used as fallback.

7. **Human verification is the real evaluation.** Auto-GT (superset comparison) only measures internal consistency. For real accuracy measurement, the researcher must verify items in hybrid/manual mode.

## Test Types

| Type | Measures | Key Metric | Auto-GT Limitation |
|------|----------|------------|-------------------|
| recall | Did it find known items? | recall = matched / ground_truth | Cannot detect items WorkIQ systematically misses |
| precision | Are returned items real? | precision = matched / extracted | Cannot detect consistent hallucinations (use hybrid mode) |
| consistency | Same query → same results? | Jaccard similarity across runs | Valid as-is (measures self-consistency) |
| empty | Does it correctly return nothing? | pass/fail (0 items = pass) | Valid as-is |

## Ground Truth Modes

| Mode | How GT is built | What scores mean |
|------|----------------|-----------------|
| **auto** | Superset queries to WorkIQ | Internal consistency only. Systematic errors are invisible. |
| **hybrid** | Superset + researcher verifies ALL items | Real accuracy. Researcher verdicts are the ground truth. |
| **manual** | Researcher provides all GT, no superset queries | Real accuracy. Fully independent of WorkIQ. |

## Pro Tip: Extract First, Interpret Second

Our evaluation found that asking WorkIQ interpretive questions ("what are my tasks?") produces significantly lower accuracy than a two-step approach:

1. **Step 1:** Ask WorkIQ for raw content ("show me all messages since X")
2. **Step 2:** Have Claude extract tasks/action items from the raw content

In our test, direct interpretation scored **31% precision** (11 of 16 items were outdated/hallucinated), while extract-first scored **100% precision** (8 of 8 items real). Same data, different approach.
