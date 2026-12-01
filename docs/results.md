# GitAssign — Ablation Results

**Repository:** `pallets/click`

| Config | Signals | Top-1 (%) | Top-3 (%) | Top-5 (%) | MRR | Eligible N | Candidate coverage (%) | Test issues |
|--------|---------|-----------|-----------|-----------|-----|------------|------------------------|-------------|
| A | Text similarity only | 40.0 | 80.0 | 80.0 | 0.6028 | 10 | 76.92 | 13 |
| B | A + component overlap | 50.0 | 80.0 | 80.0 | 0.6528 | 10 | 76.92 | 13 |
| C | B + file affinity | 50.0 | 80.0 | 80.0 | 0.6528 | 10 | 76.92 | 13 |
| D | C + recency | 60.0 | 80.0 | 100.0 | 0.75 | 10 | 76.92 | 13 |
| E | All historically evaluable signals | 50.0 | 80.0 | 100.0 | 0.6667 | 10 | 76.92 | 13 |

## Raw JSON
```json
{
  "A": {
    "top1": 40.0,
    "top3": 80.0,
    "top5": 80.0,
    "mrr": 0.6028,
    "n": 10,
    "test_issues": 13,
    "eligible_issues": 10,
    "candidate_coverage": 76.92,
    "excluded_no_candidate": 3,
    "unavailable_signals": [
      "workload",
      "historical_domain_profile"
    ],
    "repo": "pallets/click",
    "config": "A",
    "config_name": "Text similarity only"
  },
  "B": {
    "top1": 50.0,
    "top3": 80.0,
    "top5": 80.0,
    "mrr": 0.6528,
    "n": 10,
    "test_issues": 13,
    "eligible_issues": 10,
    "candidate_coverage": 76.92,
    "excluded_no_candidate": 3,
    "unavailable_signals": [
      "workload",
      "historical_domain_profile"
    ],
    "repo": "pallets/click",
    "config": "B",
    "config_name": "A + component overlap"
  },
  "C": {
    "top1": 50.0,
    "top3": 80.0,
    "top5": 80.0,
    "mrr": 0.6528,
    "n": 10,
    "test_issues": 13,
    "eligible_issues": 10,
    "candidate_coverage": 76.92,
    "excluded_no_candidate": 3,
    "unavailable_signals": [
      "workload",
      "historical_domain_profile"
    ],
    "repo": "pallets/click",
    "config": "C",
    "config_name": "B + file affinity"
  },
  "D": {
    "top1": 60.0,
    "top3": 80.0,
    "top5": 100.0,
    "mrr": 0.75,
    "n": 10,
    "test_issues": 13,
    "eligible_issues": 10,
    "candidate_coverage": 76.92,
    "excluded_no_candidate": 3,
    "unavailable_signals": [
      "workload",
      "historical_domain_profile"
    ],
    "repo": "pallets/click",
    "config": "D",
    "config_name": "C + recency"
  },
  "E": {
    "top1": 50.0,
    "top3": 80.0,
    "top5": 100.0,
    "mrr": 0.6667,
    "n": 10,
    "test_issues": 13,
    "eligible_issues": 10,
    "candidate_coverage": 76.92,
    "excluded_no_candidate": 3,
    "unavailable_signals": [
      "workload",
      "historical_domain_profile"
    ],
    "repo": "pallets/click",
    "config": "E",
    "config_name": "All historically evaluable signals"
  }
}
```