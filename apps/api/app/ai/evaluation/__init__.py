"""IncidentIQ Evaluation Module.

Provides information retrieval, RAG latency, and memory benchmarking for IncidentIQ.
"""

from app.ai.evaluation.evaluator import IncidentIQEvaluator
from app.ai.evaluation.ground_truth import GroundTruthManager
from app.ai.evaluation.metrics import (
    compute_statistics,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from app.ai.evaluation.vector_index import FAISSIncidentIndex

__all__ = [
    "IncidentIQEvaluator",
    "GroundTruthManager",
    "FAISSIncidentIndex",
    "precision_at_k",
    "recall_at_k",
    "reciprocal_rank",
    "compute_statistics",
]
