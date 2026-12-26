"""Incident Postmortem and Change Risk Reporting Service.

Supports clean GitHub-flavored Markdown exports and standalone printable HTML
with `@media print` CSS for instant browser-native 'Save as PDF' functionality.
"""

import html
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.models.incident import Incident
from app.core.models.pull_request import PRAnalysis, PullRequest
from app.core.models.rca import RCAStatus


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _md(value: str | None) -> str:
    """Keep untrusted values on a single line, outside Markdown and HTML syntax."""
    text = html.escape(" ".join((value or "").split()))
    return re.sub(r"[\\`*_|~\[\]#!]", lambda m: f"&#{ord(m[0])};", text)


def _likelihood(candidate: dict) -> str:
    if candidate.get("plausibility"):
        return str(candidate["plausibility"])
    probability = candidate.get("probability")
    return f"{probability:.0%}" if isinstance(probability, int | float) else "Not assessed"


@dataclass
class IncidentHistory:
    """One interpretation of observed events for the list, Markdown and printable report."""

    incident: Incident

    def __post_init__(self):
        inc = self.incident
        self.events = sorted(inc.events, key=lambda e: _utc(e.timestamp))
        self.resolved = inc.status == "resolved"
        self.resolved_at = inc.resolved_at if self.resolved else None
        self.escalation = next(
            (
                event
                for event in self.events
                if event.source == "synthetic_prober" and event.title.startswith("Escalated to P1:")
            ),
            None,
        )
        self.recovery = (
            next(
                (
                    event
                    for event in reversed(self.events)
                    if event.source == "synthetic_prober"
                    and event.title.startswith("Health probe recovered:")
                ),
                None,
            )
            if self.resolved
            else None
        )
        self.solution = (
            next(
                (
                    event.description.removeprefix("Note: ").strip()
                    for event in reversed(self.events)
                    if event.source == "user_action"
                    and event.title.startswith("Incident status changed to RESOLVED by ")
                    and event.description
                ),
                None,
            )
            if self.resolved
            else None
        )
        self.opening = next(
            (
                event
                for event in self.events
                if event.source == "synthetic_prober"
                and event.event_type == "alert"
                and event is not self.escalation
            ),
            None,
        )
        latest = inc.rcas[0] if inc.rcas else None
        self.rca = latest if latest and latest.status == RCAStatus.COMPLETED.value else None

    def observations(self):
        if not self.opening:
            return [self.incident.description or "No incident description recorded."]
        notes = [f"Opened after {self.opening.description or self.opening.title}"]
        if self.escalation:
            notes.append(
                f"Escalated to P1 after {self.escalation.description or self.escalation.title}"
            )
        if self.recovery:
            notes.append(f"Monitor recovery. {self.recovery.description or self.recovery.title}")
        return notes


class ReportService:
    """Generates structured Markdown and printable HTML incident reports and change audits."""

    @staticmethod
    def _format_dt(dt: datetime | None) -> str:
        return _utc(dt).strftime("%Y-%m-%d %H:%M:%S UTC") if dt else "Not recorded"

    @staticmethod
    def _calculate_duration(start: datetime | None, end: datetime | None) -> str:
        if not start or not end or _utc(end) < _utc(start):
            return "Not recorded"
        total = int((_utc(end) - _utc(start)).total_seconds())
        hours, remainder = divmod(total, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours}h {minutes}m {seconds}s"
        return f"{minutes}m {seconds}s" if minutes else f"{seconds}s"

    def _timing(self, history: IncidentHistory, generated: datetime):
        inc = history.incident
        times = [
            ("First observed", self._format_dt(inc.source_started_at)),
            ("Opened", self._format_dt(inc.created_at)),
            ("Detection delay", self._calculate_duration(inc.source_started_at, inc.created_at)),
        ]
        if history.escalation:
            times.append(("Escalated to P1", self._format_dt(history.escalation.timestamp)))
        times.append(("Acknowledged", self._format_dt(inc.acknowledged_at)))
        if inc.acknowledged_at:
            times.append(
                (
                    "Time to acknowledge",
                    self._calculate_duration(inc.created_at, inc.acknowledged_at),
                )
            )
        if history.resolved:
            times.extend(
                [
                    ("Resolved", self._format_dt(history.resolved_at)),
                    (
                        "Incident duration",
                        self._calculate_duration(inc.created_at, history.resolved_at),
                    ),
                ]
            )
        else:
            times.extend(
                [
                    ("Resolved", "Still open"),
                    ("Open for", self._calculate_duration(inc.created_at, generated)),
                ]
            )
        return times

    async def _load_history(self, db: AsyncSession, org_id: uuid.UUID, incident_id: uuid.UUID):
        stmt = (
            select(Incident)
            .where(Incident.id == incident_id, Incident.org_id == org_id)
            .options(
                selectinload(Incident.events),
                selectinload(Incident.evidences),
                selectinload(Incident.rcas),
                selectinload(Incident.service),
            )
        )
        inc = await db.scalar(stmt)
        if not inc:
            raise ValueError("Incident not found")
        return IncidentHistory(inc)

    async def generate_incident_postmortem_markdown(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        incident_id: uuid.UUID,
    ) -> str:
        """Produce GitHub-flavored Markdown postmortem for an incident."""
        history = await self._load_history(db, org_id, incident_id)
        inc, rca = history.incident, history.rca
        generated = datetime.now(UTC)
        lines = [
            f"# Incident Postmortem: {_md(inc.title)}",
            "",
            f"**Incident ID:** `{inc.id}`  ",
            f"**Service:** {_md(inc.service.name) if inc.service else 'Unassigned'}  ",
            f"**Severity:** {_md(inc.severity)} | **Status:** {_md(inc.status.upper())}  ",
            f"**Report Generated:** {self._format_dt(generated)}",
            "",
            "## 1. Executive Summary",
            "",
            *[f"- {_md(note)}" for note in history.observations()],
            "",
            *[f"- **{label}:** {value}" for label, value in self._timing(history, generated)],
            "",
            "## 2. Root Cause Analysis",
            "",
        ]
        if rca:
            lines.extend(
                [
                    "### Probable Root Cause (AI draft)",
                    f"> {_md(rca.probable_root_cause)}",
                    "",
                    f"**AI summary:** {_md(rca.summary)}  ",
                    f"**Estimated impact:** {_md(rca.impact)}  ",
                    f"**Evidence score:** {rca.confidence_score:.0%}  ",
                    f"**Uncertainty:** {_md(rca.uncertainty_notes) or 'Not assessed'}",
                    "",
                ]
            )
            if rca.root_cause_candidates:
                lines.extend(
                    [
                        "### Evaluated Hypotheses",
                        "",
                        "| Hypothesis | Likelihood | Rationale |",
                        "| :--- | :--- | :--- |",
                    ]
                )
                for cand in rca.root_cause_candidates:
                    lines.append(
                        f"| {_md(cand.get('hypothesis'))} | {_md(_likelihood(cand))} | {_md(cand.get('rationale'))} |"
                    )
                lines.append("")
            for label, actions in (
                ("Suggested remediation", rca.immediate_remediation),
                ("Suggested prevention", rca.long_term_prevention),
            ):
                if actions:
                    lines.extend(
                        [f"### {label}", "", *[f"- [ ] {_md(act)}" for act in actions], ""]
                    )
        else:
            lines.extend(["No root cause established.", ""])
        lines.extend(
            [
                "## 3. Incident Timeline",
                "",
                "| Timestamp (UTC) | Event source | Type | Description |",
                "| :--- | :--- | :--- | :--- |",
            ]
        )
        for event in history.events:
            lines.append(
                f"| {self._format_dt(event.timestamp)} | {_md(event.source)} | {_md(event.event_type.upper())} "
                f"| **{_md(event.title)}** {_md(event.description)} |"
            )
        lines.extend(
            [
                "",
                "## 4. Supporting Evidence Collected",
                "",
                "| Tag | Type | Source | Reliability | Observation |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for idx, ev in enumerate(inc.evidences, 1):
            detail = _md(ev.content) if ev.source == "synthetic_prober" else ""
            lines.append(
                f"| `[EVD-{idx}]` | {_md(ev.evidence_type.upper())} | {_md(ev.source)} | "
                f"{ev.reliability_score:.0%} | **{_md(ev.title)}** {detail} |"
            )
        if not inc.evidences:
            lines.append("| — | — | — | — | No supporting evidence recorded. |")
        return "\n".join(lines) + "\n"

    async def generate_incident_postmortem_html(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        incident_id: uuid.UUID,
    ) -> str:
        """Produce styled, self-contained printable HTML postmortem with `@media print`."""
        history = await self._load_history(db, org_id, incident_id)
        inc, rca = history.incident, history.rca
        service_name = inc.service.name if inc.service else "Unassigned"
        generated = datetime.now(UTC)
        timing_html = "".join(
            f'<div class="card"><div class="card-label">{label}</div>'
            f'<div class="card-val">{value}</div></div>'
            for label, value in self._timing(history, generated)
        )
        observations_html = "".join(
            f"<li>{html.escape(note)}</li>" for note in history.observations()
        )
        status_color = "#166534" if history.resolved else "#92400e"
        status_bg = "#dcfce7" if history.resolved else "#fef3c7"
        analysis_html = "<p>No root cause established.</p>"
        if rca:
            analysis_html = (
                f"<strong>Probable Root Cause (AI draft)</strong><p>{html.escape(rca.probable_root_cause)}</p>"
                f"<p>AI summary: {html.escape(rca.summary)}</p>"
                f"<p>Estimated impact: {html.escape(rca.impact)}</p>"
                f"<p>Evidence score: {rca.confidence_score:.0%}</p>"
                f"<p>Uncertainty: {html.escape(rca.uncertainty_notes or 'Not assessed')}</p>"
            )

        sev_colors = {
            "P1": ("#fee2e2", "#991b1b", "#ef4444"),
            "P2": ("#ffedd5", "#9a3412", "#f97316"),
            "P3": ("#fef9c3", "#854d0e", "#eab308"),
            "P4": ("#f1f5f9", "#334155", "#64748b"),
        }
        bg_col, text_col, border_col = sev_colors.get(
            inc.severity, ("#f1f5f9", "#334155", "#64748b")
        )

        candidates_html = ""
        if rca and rca.root_cause_candidates:
            rows = "".join(
                f"<tr><td><strong>{html.escape(c.get('hypothesis', ''))}</strong></td>"
                f"<td style='text-align:center;'>{html.escape(_likelihood(c))}</td>"
                f"<td>{html.escape(c.get('rationale') or '')}</td></tr>"
                for c in rca.root_cause_candidates
            )
            candidates_html = f"""
            <h3 style="margin-top:20px;">Evaluated Root Cause Hypotheses</h3>
            <table class="data-table">
                <thead><tr><th>Hypothesis</th><th>Likelihood</th><th>Rationale</th></tr></thead>
                <tbody>{rows}</tbody>
            </table>
            """

        remediation_html = ""
        if rca and rca.immediate_remediation:
            items = "".join(f"<li>{html.escape(act)}</li>" for act in rca.immediate_remediation)
            remediation_html += f"<h3>Suggested remediation</h3><ul>{items}</ul>"

        prevention_html = ""
        if rca and rca.long_term_prevention:
            items = "".join(f"<li>{html.escape(act)}</li>" for act in rca.long_term_prevention)
            prevention_html += f"<h3>Suggested prevention</h3><ul>{items}</ul>"

        events_rows = "".join(
            f"<tr><td>{self._format_dt(ev.timestamp)}</td><td><code>{html.escape(ev.source)}</code></td>"
            f"<td><span class='badge'>{html.escape(ev.event_type.upper())}</span></td>"
            f"<td><strong>{html.escape(ev.title)}</strong><br/><small>{html.escape(ev.description or '')}</small></td></tr>"
            for ev in history.events
        )

        evidence_rows = (
            "".join(
                f"<tr><td><code>[EVD-{idx}]</code></td><td><span class='badge'>{html.escape(ev.evidence_type.upper())}</span></td>"
                f"<td>{html.escape(ev.source)}</td><td style='text-align:center;'>{ev.reliability_score*100:.0f}%</td>"
                f"<td>{html.escape(ev.title)}"
                f"{'<br>' + html.escape(ev.content) if ev.source == 'synthetic_prober' else ''}</td></tr>"
                for idx, ev in enumerate(inc.evidences, 1)
            )
            or '<tr><td colspan="5">No supporting evidence recorded.</td></tr>'
        )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Incident Postmortem — {html.escape(inc.title)}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            color: #1e293b;
            background: #f8fafc;
            line-height: 1.5;
            margin: 0;
            padding: 30px 20px;
        }}
        .container {{
            max-width: 900px;
            margin: 0 auto;
            background: #ffffff;
            padding: 40px;
            border-radius: 12px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -2px rgba(0, 0, 0, 0.1);
            border: 1px solid #e2e8f0;
        }}
        .header {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            border-bottom: 2px solid #e2e8f0;
            padding-bottom: 20px;
            margin-bottom: 24px;
        }}
        .brand {{
            font-size: 13px;
            font-weight: 700;
            letter-spacing: 0.05em;
            color: #3b82f6;
            text-transform: uppercase;
        }}
        h1 {{
            margin: 4px 0 0 0;
            font-size: 24px;
            color: #0f172a;
        }}
        .badge-sev {{
            display: inline-block;
            padding: 4px 10px;
            border-radius: 6px;
            font-weight: 700;
            font-size: 14px;
            background: {bg_col};
            color: {text_col};
            border: 1px solid {border_col};
        }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 16px;
            margin-bottom: 24px;
        }}
        .card {{
            background: #f1f5f9;
            padding: 12px 16px;
            border-radius: 8px;
            border: 1px solid #e2e8f0;
        }}
        .card-label {{
            font-size: 11px;
            text-transform: uppercase;
            color: #64748b;
            font-weight: 600;
            margin-bottom: 4px;
        }}
        .card-val {{
            font-size: 15px;
            font-weight: 600;
            color: #0f172a;
        }}
        .alert-box {{
            background: #eff6ff;
            border-left: 4px solid #3b82f6;
            padding: 16px;
            border-radius: 0 8px 8px 0;
            margin-bottom: 24px;
        }}
        .alert-title {{
            font-weight: 700;
            color: #1e40af;
            margin-bottom: 4px;
        }}
        .data-table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 13px;
            margin-top: 12px;
            margin-bottom: 24px;
        }}
        .data-table th, .data-table td {{
            padding: 10px 12px;
            border-bottom: 1px solid #e2e8f0;
            text-align: left;
        }}
        .data-table th {{
            background: #f8fafc;
            color: #475569;
            font-weight: 600;
            text-transform: uppercase;
            font-size: 11px;
        }}
        .badge {{
            display: inline-block;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 11px;
            font-weight: 600;
            background: #e2e8f0;
            color: #334155;
        }}
        .container {{ overflow-wrap: anywhere; }}
        .no-print {{ color: #475569; font-size: 13px; margin-bottom: 15px; }}
        .data-table tr, .card {{ break-inside: avoid; }}
        @media (max-width: 640px) {{
            .grid {{ grid-template-columns: 1fr; }}
            .container {{ padding: 14px; overflow-x: auto; }}
            .header {{ flex-direction: column; gap: 10px; }}
        }}
        @media print {{
            .no-print {{
                display: none !important;
            }}
            body {{
                background: #ffffff;
                padding: 0;
            }}
            .container {{
                box-shadow: none;
                border: none;
                padding: 0;
                max-width: 100%;
            }}
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="no-print">Use your browser’s Print command to print or save a PDF.</div>

        <div class="header">
            <div>
                <div class="brand">IncidentIQ Production Postmortem</div>
                <h1>{html.escape(inc.title)}</h1>
                <div style="color:#64748b; font-size:12px; margin-top:4px;">Service: <strong>{html.escape(service_name)}</strong> &bull; Incident ID: <code>{inc.id}</code></div>
            </div>
            <div>
                <span class="badge-sev">{html.escape(inc.severity)}</span>
                <span class="badge" style="margin-left:6px; background:{status_bg}; color:{status_color}; font-size:13px; padding:4px 8px;">{html.escape(inc.status.upper())}</span>
            </div>
        </div>

        <h2>Executive Summary</h2>
        <ul>{observations_html}</ul>
        <div class="grid">{timing_html}</div>

        <div class="alert-box">
            <div class="alert-title">Root Cause Analysis</div>
            {analysis_html}
        </div>

        {candidates_html}
        {remediation_html}
        {prevention_html}

        <h3 style="margin-top:28px;">Incident Timeline</h3>
        <table class="data-table">
            <thead>
                <tr><th style="width:160px;">Timestamp</th><th style="width:90px;">Source</th><th style="width:80px;">Type</th><th>Event Summary</th></tr>
            </thead>
            <tbody>
                {events_rows}
            </tbody>
        </table>

        <h3 style="margin-top:28px;">Evidence & Grounding Citations</h3>
        <table class="data-table">
            <thead>
                <tr><th style="width:80px;">Tag</th><th style="width:80px;">Type</th><th style="width:100px;">Source</th><th style="width:70px;">Reliability</th><th>Evidence Item</th></tr>
            </thead>
            <tbody>
                {evidence_rows}
            </tbody>
        </table>

        <div style="margin-top:40px; border-top:1px solid #e2e8f0; padding-top:12px; font-size:11px; color:#94a3b8; text-align:center;">
            IncidentIQ &bull; Exported {self._format_dt(generated)}
        </div>
    </div>
</body>
</html>
"""

    async def generate_change_risk_markdown(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        pr_id: uuid.UUID,
    ) -> str:
        """Produce GitHub-flavored Markdown change risk evaluation report."""
        stmt = (
            select(PullRequest)
            .where(PullRequest.id == pr_id, PullRequest.org_id == org_id)
            .options(
                selectinload(PullRequest.analyses),
                selectinload(PullRequest.repository),
            )
        )
        res = await db.execute(stmt)
        pr = res.scalars().first()
        if not pr:
            raise ValueError("Pull request not found")

        analysis: PRAnalysis | None = pr.analyses[0] if pr.analyses else None
        repo_name = pr.repository.full_name if pr.repository else "Unknown"

        lines = [
            f"# Change Intelligence Report: PR #{pr.pr_number} - {pr.title}",
            "",
            f"**Repository:** `{repo_name}`  ",
            f"**Author:** `{pr.author}` | **Branch:** `{pr.head_branch}` -> `{pr.base_branch}`  ",
            f"**Commit SHA:** `{pr.head_sha}`  ",
            "",
            "---",
            "",
            "## Risk Assessment",
            "",
        ]

        if analysis:
            lines.extend(
                [
                    f"**Risk Score:** `{analysis.risk_score}/100`  ",
                    f"**Risk Level:** `{analysis.risk_level.upper()}`  ",
                    f"**Executive Summary:** {analysis.summary}",
                    "",
                    "### Deterministic Risk Rules Fired",
                    "| Risk Factor | Weight | Severity Impact | Description |",
                    "| :--- | :--- | :--- | :--- |",
                ]
            )
            for rf in analysis.risk_factors or []:
                rule = rf.get("rule", "").replace("|", "-")
                pts = rf.get("points", 0)
                sev = rf.get("severity", "MEDIUM")
                desc = rf.get("description", "").replace("|", "-")
                lines.append(f"| {rule} | +{pts} | `{sev}` | {desc} |")

            lines.extend(
                [
                    "",
                    "### Blast Radius Analysis",
                    "",
                ]
            )
            blast = analysis.blast_radius or {}
            directly = blast.get("directly_affected_service", "None")
            downstream = ", ".join(blast.get("downstream_services_at_risk", [])) or "None"
            db_mig = "Yes" if blast.get("database_impact", {}).get("has_migrations") else "No"

            lines.extend(
                [
                    f"- **Direct Service Affected:** `{directly}`",
                    f"- **Downstream Dependencies at Risk:** `{downstream}`",
                    f"- **Database Migrations Detected:** `{db_mig}`",
                    "",
                ]
            )
        else:
            lines.append("_No risk evaluation recorded for this commit._\n")

        lines.extend(
            [
                "---",
                "_Generated automatically by IncidentIQ Change Intelligence._",
            ]
        )
        return "\n".join(lines)
