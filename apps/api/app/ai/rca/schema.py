"""Strongly Typed Pydantic Schemas for Root Cause Analysis (RCA)."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class RootCauseCandidate(BaseModel):
    """Potential failure hypothesis evaluated against evidence."""

    hypothesis: str = Field(..., description="Description of the potential cause")
    plausibility: Literal["likely", "possible", "unlikely"] = Field(
        ..., description="Plausibility rating grounded in evidence"
    )
    supporting_evidence: list[str] = Field(
        default_factory=list, description="Explicit citations to evidence items [EVD-x]"
    )
    contradicting_evidence: list[str] = Field(
        default_factory=list, description="Citations to evidence contradicting this hypothesis"
    )


class StructuredRCAResponse(BaseModel):
    """Complete, evidence-grounded Root Cause Analysis schema."""

    incident_summary: str = Field(..., description="Concise factual summary of the incident")
    impact: str = Field(..., description="Observed system and user impact")
    timeline_interpretation: str = Field(
        ..., description="Chronological interpretation of sequence of events"
    )
    root_cause_candidates: list[RootCauseCandidate] = Field(
        default_factory=list, description="Hypotheses considered"
    )
    probable_root_cause: str = Field(
        ...,
        description="Most probable cause, or explicitly 'Insufficient evidence.' if unsupported",
    )
    supporting_evidence_ids: list[str] = Field(
        default_factory=list,
        description="IDs of all supporting evidence items cited (e.g. ['EVD-1', 'EVD-2'])",
    )
    contradicting_evidence_ids: list[str] = Field(
        default_factory=list,
        description="IDs of contradicting or anomaly evidence items",
    )
    affected_services: list[str] = Field(
        default_factory=list, description="Direct and downstream services affected"
    )
    related_deployment_id: str | None = Field(
        None, description="UUID or ID of correlated deployment, if grounded in evidence"
    )
    related_pr_id: str | None = Field(
        None, description="UUID or ID of correlated PR, if grounded in evidence"
    )
    uncertainty_notes: str = Field(
        ..., description="Explicit statement of gaps, assumptions, and uncertainties"
    )
    immediate_remediation: list[str] = Field(
        default_factory=list, description="Immediate actionable recovery steps"
    )
    long_term_prevention: list[str] = Field(
        default_factory=list, description="Preventive architectural or operational measures"
    )
    validation_steps: list[str] = Field(
        default_factory=list, description="Verification steps to ensure issue is fully resolved"
    )

    @field_validator(
        "immediate_remediation",
        "long_term_prevention",
        "validation_steps",
        "affected_services",
        "supporting_evidence_ids",
        "contradicting_evidence_ids",
        mode="before",
    )
    @classmethod
    def coerce_list_of_strings(cls, v):
        """Coerce string lines or single string into list of strings if LLM returns text."""
        if isinstance(v, str):
            lines = [line.strip("- *0123456789.") for line in v.split("\n") if line.strip()]
            return lines or [v]
        return v

    @model_validator(mode="before")
    @classmethod
    def map_aliases_and_defaults(cls, values):
        """Map common LLM key variations and fill optional uncertainties."""
        if isinstance(values, dict):
            if "summary" in values and "incident_summary" not in values:
                values["incident_summary"] = values["summary"]
            if "uncertainty_notes" not in values or not values.get("uncertainty_notes"):
                values["uncertainty_notes"] = (
                    "Uncertainty was not assessed. Review the cited evidence."
                )
        return values
