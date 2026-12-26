INCIDENTIQ_USER_PROMPT_V1 = """\
INCIDENT:
Title: {incident_title}
Description: {incident_description}
Severity: {incident_severity}
Detected At: {incident_detected_at}
Primary Service: {service_name}
Affected Services: {affected_services}
Impact: {impact_summary}

EVIDENCE:
{evidence_section}

SIMILAR PAST INCIDENTS:
{similar_incidents_section}

RELEVANT KNOWLEDGE:
{knowledge_section}

TASK:
Analyze the evidence above and generate a root cause analysis.
Every claim you make MUST reference at least one evidence ID from the EVIDENCE section above.
If you cannot find supporting evidence for a claim, explicitly mark it as UNCERTAIN.

Return ONLY valid JSON matching this exact schema (no markdown, no extra text):
{schema_json}
"""
