"""Bounded Context Builder for Evidence-Grounded RAG."""

from typing import Any

from app.core.models.evidence import Evidence
from app.core.models.incident import Incident


class RAGContextBuilder:
    """Constructs prompt-injection-safe, bounded LLM context with explicit evidence citation tags."""

    SYSTEM_INSTRUCTIONS = """You are IncidentIQ RCA Engine, an AI-assisted root cause analysis platform.
You analyze telemetry, deployments, code diffs, and historical incidents to produce a factual, evidence-grounded Root Cause Analysis.

CRITICAL RULES:
1. NEVER invent or hallucinate logs, metrics, deployments, commits, or incidents.
2. Ground all claims explicitly in the provided Evidence Items.
3. Cite supporting evidence using exact tags such as [EVD-1], [EVD-2].
4. If the provided evidence is sparse, contradictory, or lacks a clear failure mechanism, you MUST set probable_root_cause to:
   "Insufficient evidence."
5. Clearly distinguish correlation from causation. A deployment occurring 5 minutes before an alert is CORRELATED, but causation requires explicit code or architectural evidence.
6. Return your analysis strictly formatted as a valid JSON object conforming to the required schema.
"""

    @classmethod
    def build_prompt(
        cls,
        incident: Incident,
        evidences: list[Evidence],
        historical_incidents: list[dict[str, Any]],
        knowledge_items: list[dict[str, Any]] | None = None,
    ) -> tuple[str, dict[str, str]]:
        """Build bounded prompt string and citation tag mapping.

        Returns:
            (prompt_text, evidence_tag_to_id_map)
        """
        tag_to_id: dict[str, str] = {}
        lines: list[str] = [cls.SYSTEM_INSTRUCTIONS, "\n========================================"]
        lines.append(f"INCIDENT: {incident.title}")
        lines.append(f"Severity: {incident.severity} | Status: {incident.status} | Source: {incident.source}")
        if incident.description:
            lines.append(f"Description: {incident.description}")
        lines.append("========================================\nEVIDENCE ITEMS:")

        if not evidences:
            lines.append("No evidence telemetry recorded.")
        else:
            for idx, ev in enumerate(evidences[:5], 1):
                tag = f"EVD-{idx}"
                tag_to_id[tag] = str(ev.id)
                clean_content = (ev.content or "").strip()
                if len(clean_content) > 300:
                    clean_content = clean_content[:300] + "..."
                lines.append(
                    f"[{tag}] Type: {ev.evidence_type.upper()} | Source: {ev.source}\n"
                    f"Title: {ev.title}\n"
                    f"Summary: {clean_content}\n"
                )

        lines.append("========================================\nSIMILAR HISTORICAL INCIDENTS & PAST SOLUTIONS:")
        if not historical_incidents:
            lines.append("No similar historical incidents found in engineering memory.")
        else:
            for idx, hist in enumerate(historical_incidents[:2], 1):
                tag = f"HIST-{idx}"
                lines.append(
                    f"[{tag}] Title: {hist.get('title')} | Service: {hist.get('affected_service')}\n"
                    f"Known Cause: {hist.get('known_root_cause')}\n"
                    f"Past Solution: {hist.get('resolution')}\n"
                )

        lines.append("========================================\nINSTITUTIONAL RUNBOOKS & KNOWLEDGE:")
        if not knowledge_items:
            lines.append("No verified engineering runbooks found.")
        else:
            for idx, item in enumerate(knowledge_items[:2], 1):
                summary = item.get("summary")
                excerpt = summary[:200] if isinstance(summary, str) else ""
                lines.append(
                    f"[KNOW-{idx}] {item.get('title')} ({item.get('category')}): {excerpt}\n"
                )

        lines.append(
            "========================================\n"
            "OUTPUT FORMAT (STRICT JSON):\n"
            "Respond ONLY with a valid JSON object matching this structure:\n"
            "{\n"
            '  "incident_summary": "Concise summary",\n'
            '  "impact": "Observed impact",\n'
            '  "timeline_interpretation": "Sequence of events",\n'
            '  "root_cause_candidates": [{"hypothesis": "Hypothesis", "plausibility": "likely", "supporting_evidence": ["EVD-1"]}],\n'
            '  "probable_root_cause": "Exact root cause grounded in evidence",\n'
            '  "supporting_evidence_ids": ["EVD-1"],\n'
            '  "contradicting_evidence_ids": [],\n'
            '  "affected_services": ["service_name"],\n'
            '  "uncertainty_notes": "Assumptions and gaps",\n'
            '  "immediate_remediation": ["Action 1", "Action 2"],\n'
            '  "long_term_prevention": ["Prevention 1"]\n'
            "}\n"
        )

        return "\n".join(lines), tag_to_id
