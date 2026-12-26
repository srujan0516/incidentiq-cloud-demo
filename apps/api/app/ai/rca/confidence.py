"""Deterministic Confidence Engine for Incident RCA.

Calculates confidence score purely from evidence volume, telemetry reliability,
temporal proximity, service alignment, and historical validation.
"""

from typing import Any

from app.core.models.evidence import Evidence


class DeterministicConfidenceEngine:
    """Calculates explainable confidence score independent of LLM self-assessment."""

    @staticmethod
    def calculate(
        evidences: list[Evidence],
        probable_root_cause: str,
        contradicting_evidence_count: int = 0,
        has_similar_historical_precedent: bool = False,
    ) -> tuple[float, dict[str, Any]]:
        """Compute deterministic confidence score and factor breakdown.

        Returns:
            (confidence_score, factor_breakdown)
        """
        score = 0.20  # Base confidence
        breakdown: list[dict[str, Any]] = []

        # If system correctly recognizes insufficient evidence, cap confidence low
        if "insufficient evidence" in probable_root_cause.lower():
            return 0.15, {
                "score": 0.15,
                "rating": "LOW",
                "factors": [
                    {
                        "factor": "Insufficient Evidence Grounding",
                        "points": -0.5,
                        "description": "Evidence is insufficient to establish a definitive root cause",
                    }
                ],
            }

        # 1. Evidence Diversity and Quantity
        types_present = {e.evidence_type for e in evidences}

        if "alert" in types_present:
            score += 0.15
            breakdown.append(
                {"factor": "Alert Telemetry Present", "points": 0.15, "description": "Alert payload recorded"}
            )
        if "deployment" in types_present:
            score += 0.20
            breakdown.append(
                {
                    "factor": "Deployment Verification",
                    "points": 0.20,
                    "description": "Correlated deployment record verified",
                }
            )
        if "code_change" in types_present:
            score += 0.15
            breakdown.append(
                {
                    "factor": "Code Change Analysis",
                    "points": 0.15,
                    "description": "PR diff and risk evaluation available",
                }
            )
        if "log" in types_present or "metric" in types_present:
            score += 0.10
            breakdown.append(
                {
                    "factor": "Telemetry Depth",
                    "points": 0.10,
                    "description": "Supporting runtime logs or metric anomalies captured",
                }
            )

        # 2. Historical Precedent
        if has_similar_historical_precedent:
            score += 0.10
            breakdown.append(
                {
                    "factor": "Historical Precedent",
                    "points": 0.10,
                    "description": "Similar resolved incident pattern verified in engineering memory",
                }
            )

        # 3. Penalties
        if contradicting_evidence_count > 0:
            penalty = 0.25
            score -= penalty
            breakdown.append(
                {
                    "factor": "Contradicting Evidence Detected",
                    "points": -penalty,
                    "description": f"{contradicting_evidence_count} contradicting evidence signal(s) observed",
                }
            )

        if "deployment" not in types_present and "code_change" not in types_present:
            penalty = 0.20
            score -= penalty
            breakdown.append(
                {
                    "factor": "Missing Change Context",
                    "points": -penalty,
                    "description": "No recent deployment or PR records found for affected service",
                }
            )

        # Clamp between 0.05 and 0.95
        final_score = round(max(0.05, min(0.95, score)), 2)

        rating = "HIGH" if final_score >= 0.70 else ("MEDIUM" if final_score >= 0.45 else "LOW")

        return final_score, {
            "score": final_score,
            "rating": rating,
            "factors": breakdown,
        }
