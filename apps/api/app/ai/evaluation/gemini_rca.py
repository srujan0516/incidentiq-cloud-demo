"""Gemini LLM Integration and Timing for Root Cause Analysis (RCA)."""

import json
import logging
import os
import re
import time
from typing import Any

logger = logging.getLogger(__name__)


class GeminiRCAEvaluator:
    """Evaluates Gemini LLM RCA generation with strict latency measurements."""

    def __init__(self, model: str = "gemini-2.5-flash"):
        self.model = model
        self.api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self._client = None
        self._init_client()

    def _init_client(self):
        if not self.api_key:
            logger.warning("GEMINI_API_KEY is not set. Gemini calls will not succeed.")
            return
        try:
            from google import genai
            self._client = genai.Client(api_key=self.api_key)
        except ImportError:
            import google.generativeai as gai
            gai.configure(api_key=self.api_key)
            self._client = gai

    def generate_rca(
        self,
        incident: dict[str, Any],
        retrieved_incidents: list[dict[str, Any]],
        evidences: list[dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], float, bool]:
        """Generate structured RCA report and measure response time.

        Returns:
            (parsed_rca_dict, response_time_seconds, is_success)
        """
        if not self._client:
            return {
                "error": "GEMINI_API_KEY not configured",
                "probable_root_cause": "Configuration missing.",
            }, 0.0, False

        # Assemble evidence-grounded prompt
        title = incident.get("title", "Unknown Incident")
        desc = incident.get("description", "No description provided.")
        sev = incident.get("severity", "P2")

        prompt_lines = [
            "You are IncidentIQ RCA Engine, an AI reliability engineer.",
            "Analyze this incident and retrieved historical incidents to produce a grounded Root Cause Analysis.",
            "\n=== TARGET INCIDENT ===",
            f"Title: {title}",
            f"Severity: {sev}",
            f"Description: {desc}",
            "\n=== SIMILAR HISTORICAL INCIDENTS RETRIEVED ===",
        ]

        if not retrieved_incidents:
            prompt_lines.append("No similar incidents found in vector index.")
        else:
            for idx, r_inc in enumerate(retrieved_incidents[:3], start=1):
                prompt_lines.append(
                    f"[{idx}] Title: {r_inc.get('title')}\n"
                    f"    Description: {r_inc.get('description', '')[:200]}\n"
                    f"    Severity: {r_inc.get('severity')}"
                )

        if evidences:
            prompt_lines.append("\n=== ASSOCIATED EVIDENCE & TELEMETRY ===")
            for idx, ev in enumerate(evidences[:3], start=1):
                prompt_lines.append(
                    f"[EVD-{idx}] Type: {ev.get('evidence_type')} | Title: {ev.get('title')}\n"
                    f"    Content: {ev.get('content', '')[:200]}"
                )

        prompt_lines.append(
            "\n=== OUTPUT FORMAT (JSON ONLY) ===\n"
            "Return a JSON object with keys:\n"
            "- 'incident_summary': string\n"
            "- 'probable_root_cause': string\n"
            "- 'confidence_score': float between 0.0 and 1.0\n"
            "- 'immediate_remediation': list of strings\n"
            "- 'long_term_prevention': list of strings\n"
        )
        prompt_text = "\n".join(prompt_lines)

        t_start = time.perf_counter()
        try:
            if hasattr(self._client, "models"):
                # modern google.genai client
                resp = self._client.models.generate_content(
                    model=self.model,
                    contents=prompt_text,
                )
                raw_text = resp.text or "{}"
            else:
                # legacy google.generativeai client
                model_inst = self._client.GenerativeModel(self.model)
                resp = model_inst.generate_content(prompt_text)
                raw_text = resp.text or "{}"

            llm_latency_seconds = time.perf_counter() - t_start

            # Clean and parse JSON
            cleaned = raw_text.strip()
            match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
            if match:
                cleaned = match.group(1).strip()

            parsed = json.loads(cleaned)
            return parsed, llm_latency_seconds, True

        except Exception as exc:
            llm_latency_seconds = time.perf_counter() - t_start
            logger.error(f"Gemini API call failed after {llm_latency_seconds:.2f}s: {exc}")
            return {
                "error": str(exc),
                "probable_root_cause": "Analysis failed due to API error.",
            }, llm_latency_seconds, False
