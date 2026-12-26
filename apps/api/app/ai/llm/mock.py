"""Deterministic Mock LLM Provider for Reproducible Evaluation and Tests."""

import re
from typing import TypeVar

from pydantic import BaseModel

from app.ai.llm.base import LLMProvider
from app.core.config import settings

T = TypeVar("T", bound=BaseModel)


class MockLLMProvider(LLMProvider):
    """Deterministic, evidence-grounded mock LLM provider for tests and reproducible scenarios."""

    async def check_health(self) -> bool:
        return not settings.is_production

    async def generate_structured(self, prompt: str, schema: type[T]) -> T:
        """Inspect prompt evidence and deterministically synthesize a grounded StructuredRCAResponse."""
        if settings.is_production:
            raise RuntimeError("Mock analysis is disabled in production.")
        # Extract evidence section specifically to avoid matching system instructions
        evidence_section = (
            prompt.split("EVIDENCE ITEMS:")[-1].split("SIMILAR HISTORICAL INCIDENTS")[0]
            if "EVIDENCE ITEMS:" in prompt
            else prompt
        )
        evidence_lower = evidence_section.lower()
        evd_tags = re.findall(r"\[EVD-(\d+)\]", evidence_section)

        # Extract dynamic context from prompt
        title_match = re.search(r"INCIDENT:\s*([^\n|]+)", prompt)
        incident_title = (
            title_match.group(1).strip() if title_match else "Production Service Degraded"
        )

        past_solutions = re.findall(r"Past Solution:\s*([^\n]+)", prompt)
        cited = [f"EVD-{t}" for t in evd_tags[:3]] if evd_tags else []

        # Service name extraction
        svc_match = re.search(r"Service:\s*([^\n|]+)", prompt)
        affected_svc = svc_match.group(1).strip() if svc_match else "api-service"

        has_critical_indicators = any(
            k in evidence_lower
            for k in [
                "migration",
                "deploy",
                "commit",
                "nullpointer",
                "fragmentation",
                "leak",
                "exhausted",
                "5xx",
                "error",
                "pool",
                "connection",
                "auth",
                "cascade",
                "timeout",
            ]
        )

        if not evd_tags or not has_critical_indicators:
            rca_data = {
                "incident_summary": f"Telemetry is currently gathering for '{incident_title}'.",
                "impact": "Indeterminate system impact based on preliminary telemetry.",
                "timeline_interpretation": "Single alert received without corresponding change or system metrics.",
                "root_cause_candidates": [
                    {
                        "hypothesis": "Possible transient network anomaly or sporadic timeout",
                        "plausibility": "possible",
                        "supporting_evidence": cited[:1],
                        "contradicting_evidence": [],
                    }
                ],
                "probable_root_cause": "Insufficient evidence.",
                "supporting_evidence_ids": cited[:1],
                "contradicting_evidence_ids": [],
                "affected_services": [affected_svc],
                "related_deployment_id": None,
                "related_pr_id": None,
                "uncertainty_notes": "No recent deployment, configuration, or log telemetry links to this alert.",
                "immediate_remediation": [
                    "Inspect live service logs and error telemetry",
                    "Verify upstream network connectivity",
                ],
                "long_term_prevention": [
                    "Implement comprehensive distributed tracing and error telemetry collection"
                ],
                "validation_steps": ["Confirm alert clears in monitoring dashboard"],
            }
            return schema.model_validate(rca_data)

        # 2. Database migration / connection pool scenario
        if any(
            k in evidence_lower for k in ["migration", "pool", "connection", "database", "deadlock"]
        ):
            remeds = [
                "Terminate blocking database transactions or migration locks",
                "Scale connection pool pool_size and max_overflow limits",
            ]
            if past_solutions:
                remeds.insert(0, f"Proven institutional fix: {past_solutions[0]}")

            rca_data = {
                "incident_summary": f"Database lock during schema change saturated connection pool for {affected_svc}.",
                "impact": f"Client requests timed out due to database connection exhaustion on {affected_svc}.",
                "timeline_interpretation": "A migration deployment executed minutes prior to connection pool saturation alerts firing.",
                "root_cause_candidates": [
                    {
                        "hypothesis": "Exclusive table lock during column alteration saturated connection pool",
                        "plausibility": "likely",
                        "supporting_evidence": cited,
                        "contradicting_evidence": [],
                    }
                ],
                "probable_root_cause": "Database schema migration executed an exclusive lock without concurrent indexing, causing pool exhaustion.",
                "supporting_evidence_ids": cited,
                "contradicting_evidence_ids": [],
                "affected_services": [affected_svc, "database"],
                "related_deployment_id": None,
                "related_pr_id": None,
                "uncertainty_notes": "Query lock duration was inferred from connection count telemetry.",
                "immediate_remediation": remeds,
                "long_term_prevention": [
                    "Enforce zero-downtime migration guidelines with non-blocking DDL and pg_repack"
                ],
                "validation_steps": [
                    "Verify active connection gauge drops below 50% and health probes return HTTP 200"
                ],
            }
            return schema.model_validate(rca_data)

        # 3. Auth cascade / Token failure scenario
        if any(k in evidence_lower for k in ["auth", "token", "cascade", "jwt", "unauthorized"]):
            remeds = [
                "Refresh upstream token validation caching layer",
                "Verify authentication service health and rotate compromised keys if applicable",
            ]
            if past_solutions:
                remeds.insert(0, f"Proven institutional fix: {past_solutions[0]}")

            rca_data = {
                "incident_summary": f"Authentication validation failure cascade triggered downstream 5xx errors on {affected_svc}.",
                "impact": "User requests failed with authorization degradation and cascading service timeouts.",
                "timeline_interpretation": "Downstream services failed to validate credentials after configuration reload.",
                "root_cause_candidates": [
                    {
                        "hypothesis": "Authentication service latency spiked, causing cascading gateway timeouts",
                        "plausibility": "likely",
                        "supporting_evidence": cited,
                        "contradicting_evidence": [],
                    }
                ],
                "probable_root_cause": "Authentication service degradation caused cascading upstream timeouts in request validation.",
                "supporting_evidence_ids": cited,
                "contradicting_evidence_ids": [],
                "affected_services": [affected_svc, "auth-service"],
                "related_deployment_id": None,
                "related_pr_id": None,
                "uncertainty_notes": "Upstream token cache hit rates require inspection in application metrics.",
                "immediate_remediation": remeds,
                "long_term_prevention": [
                    "Implement circuit-breaker patterns for authentication lookups with degraded fallback mode"
                ],
                "validation_steps": [
                    "Confirm auth probe latency drops under 100ms and 401/500 error rates subside"
                ],
            }
            return schema.model_validate(rca_data)

        # 4. Default correlated deployment / exception failure
        remeds = [
            "Roll back service to previous stable commit",
            "Check application stack trace for unhandled exceptions in request path",
        ]
        if past_solutions:
            remeds.insert(0, f"Proven institutional fix: {past_solutions[0]}")

        rca_data = {
            "incident_summary": f"Correlated change introduced an unhandled exception path in {affected_svc} ({incident_title}).",
            "impact": f"Elevated 5xx error rates and latency degradation observed on {affected_svc}.",
            "timeline_interpretation": "Service deployment or configuration change was followed immediately by alert threshold breaches.",
            "root_cause_candidates": [
                {
                    "hypothesis": "Recent code release introduced unhandled exception in request handler",
                    "plausibility": "likely",
                    "supporting_evidence": cited,
                    "contradicting_evidence": [],
                }
            ],
            "probable_root_cause": f"Recent deployment or configuration update introduced regression in {affected_svc} request handler.",
            "supporting_evidence_ids": cited,
            "contradicting_evidence_ids": [],
            "affected_services": [affected_svc],
            "related_deployment_id": None,
            "related_pr_id": None,
            "uncertainty_notes": "Awaiting detailed stack trace confirmation from application logs.",
            "immediate_remediation": remeds,
            "long_term_prevention": [
                "Add automated integration tests and canary deployment gates covering this request path"
            ],
            "validation_steps": [
                "Confirm error rates return to 0% and health probes succeed after fix"
            ],
        }
        return schema.model_validate(rca_data)
