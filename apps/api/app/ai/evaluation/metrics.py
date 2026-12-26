"""Information Retrieval and Performance Metric Calculations.

Implements exact mathematical definitions for:
- Precision@K
- Recall@K
- Reciprocal Rank (RR) / Mean Reciprocal Rank (MRR)
- Descriptive statistical aggregations (mean, median, min, max, stdev)
"""

import statistics
from collections.abc import Sequence


def precision_at_k(retrieved_ids: Sequence[str], relevant_ids: set[str], k: int) -> float:
    """Calculate Precision@K.

    Precision@K = (Number of relevant items in top-K) / K
    """
    if k <= 0:
        return 0.0
    top_k = retrieved_ids[:k]
    if not top_k:
        return 0.0
    relevant_hits = sum(1 for item_id in top_k if item_id in relevant_ids)
    return relevant_hits / float(k)


def recall_at_k(retrieved_ids: Sequence[str], relevant_ids: set[str], k: int) -> float:
    """Calculate Recall@K.

    Recall@K = (Number of relevant items in top-K) / (Total number of relevant items)
    """
    if not relevant_ids or k <= 0:
        return 0.0
    top_k = retrieved_ids[:k]
    relevant_hits = sum(1 for item_id in top_k if item_id in relevant_ids)
    return relevant_hits / float(len(relevant_ids))


def reciprocal_rank(retrieved_ids: Sequence[str], relevant_ids: set[str]) -> float:
    """Calculate Reciprocal Rank (RR).

    RR = 1 / rank of first relevant item in retrieved list.
    Returns 0.0 if no relevant items are retrieved.
    """
    if not relevant_ids:
        return 0.0
    for rank_idx, item_id in enumerate(retrieved_ids, start=1):
        if item_id in relevant_ids:
            return 1.0 / float(rank_idx)
    return 0.0


def compute_statistics(values: list[float]) -> dict[str, float]:
    """Calculate descriptive statistics over a collection of measured values."""
    if not values:
        return {"mean": 0.0, "median": 0.0, "min": 0.0, "max": 0.0, "stdev": 0.0, "count": 0}

    mean_val = float(statistics.mean(values))
    median_val = float(statistics.median(values))
    min_val = float(min(values))
    max_val = float(max(values))
    stdev_val = float(statistics.stdev(values)) if len(values) > 1 else 0.0

    return {
        "mean": round(mean_val, 4),
        "median": round(median_val, 4),
        "min": round(min_val, 4),
        "max": round(max_val, 4),
        "stdev": round(stdev_val, 4),
        "count": len(values),
    }
