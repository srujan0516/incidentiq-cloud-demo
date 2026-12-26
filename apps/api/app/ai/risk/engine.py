"""Deterministic Change Risk Engine.

Evaluates code modifications against multiple architectural, security,
operational, and historical signals to produce an explainable risk assessment.
"""

from typing import Any, TypedDict

from app.core.models.pull_request import RiskLevel


class _RiskRule(TypedDict):
    pattern: str
    category: str
    reason: str
    points: int


# Critical directory and file patterns that impact stability and security
CRITICAL_RULE_PATTERNS: list[_RiskRule] = [
    {
        "pattern": "migrations/",
        "category": "database",
        "reason": "Database schema migration detected",
        "points": 35,
    },
    {
        "pattern": "alembic/",
        "category": "database",
        "reason": "Database migration script detected",
        "points": 35,
    },
    {
        "pattern": ".sql",
        "category": "database",
        "reason": "Direct SQL script modification detected",
        "points": 30,
    },
    {
        "pattern": "auth/",
        "category": "security",
        "reason": "Authentication and authorization logic modified",
        "points": 30,
    },
    {
        "pattern": "security",
        "category": "security",
        "reason": "Security-sensitive configuration modified",
        "points": 25,
    },
    {
        "pattern": "jwt",
        "category": "security",
        "reason": "Token or session handling logic modified",
        "points": 25,
    },
    {
        "pattern": ".env",
        "category": "configuration",
        "reason": "Environment variable configuration modified",
        "points": 25,
    },
    {
        "pattern": "config",
        "category": "configuration",
        "reason": "Core application configuration modified",
        "points": 20,
    },
    {
        "pattern": "docker",
        "category": "infrastructure",
        "reason": "Container runtime configuration modified",
        "points": 20,
    },
    {
        "pattern": "infra/",
        "category": "infrastructure",
        "reason": "Infrastructure orchestration modified",
        "points": 25,
    },
    {
        "pattern": "k8s/",
        "category": "infrastructure",
        "reason": "Kubernetes manifest modified",
        "points": 25,
    },
    {
        "pattern": "requirements.txt",
        "category": "dependencies",
        "reason": "Python third-party dependencies updated",
        "points": 20,
    },
    {
        "pattern": "package.json",
        "category": "dependencies",
        "reason": "Node.js dependencies updated",
        "points": 20,
    },
    {
        "pattern": "router",
        "category": "api_surface",
        "reason": "Public API route definition modified",
        "points": 15,
    },
    {
        "pattern": "openapi",
        "category": "api_surface",
        "reason": "API schema contract modified",
        "points": 20,
    },
]

TEST_INDICATOR_PATTERNS = ["test_", "_test.", ".spec.", ".test.", "tests/", "test/"]


class DeterministicRiskEngine:
    """Explainable deterministic change risk scoring engine."""

    def __init__(self, baseline_score: int = 10):
        self.baseline_score = baseline_score

    def evaluate(
        self,
        files_changed: list[dict[str, Any]],
        has_previous_incidents: bool = False,
        service_name: str | None = None,
    ) -> tuple[str, int, str, list[dict[str, Any]]]:
        """Compute deterministic risk assessment.

        Args:
            files_changed: List of changed file dicts containing at least 'filename'
                           and optionally 'additions', 'deletions', 'changes'.
            has_previous_incidents: Flag if the affected service has past P1/P2 incidents.
            service_name: Name of target service if mapped.

        Returns:
            (risk_level, risk_score, summary, rules_triggered)
        """
        if not files_changed:
            return "unknown", 0, "Changed files unavailable. Risk has not been assessed.", []
        score = self.baseline_score
        rules_triggered: list[dict[str, Any]] = []

        file_names = [f.get("filename", "") for f in files_changed]
        total_files = len(files_changed)

        # 1. Critical pattern evaluation
        for rule_def in CRITICAL_RULE_PATTERNS:
            pattern = rule_def["pattern"]
            matches = [fn for fn in file_names if pattern in fn.lower()]
            if matches:
                pts = rule_def["points"]
                score += pts
                rules_triggered.append(
                    {
                        "rule": f"Match: {pattern}",
                        "category": rule_def["category"],
                        "reason": rule_def["reason"],
                        "score": pts,
                        "matching_files": matches[:3],
                    }
                )

        # 2. Diff volume evaluation
        total_additions = sum(f.get("additions", 0) for f in files_changed)
        total_deletions = sum(f.get("deletions", 0) for f in files_changed)
        total_changes = sum(f.get("changes", 0) for f in files_changed) or (
            total_additions + total_deletions
        )

        if total_changes > 1000:
            score += 30
            rules_triggered.append(
                {
                    "rule": "Diff Churn > 1000 lines",
                    "category": "volume",
                    "reason": f"Extreme code churn ({total_changes} lines across {total_files} files)",
                    "score": 30,
                }
            )
        elif total_changes > 400:
            score += 20
            rules_triggered.append(
                {
                    "rule": "Diff Churn > 400 lines",
                    "category": "volume",
                    "reason": f"High code churn ({total_changes} lines across {total_files} files)",
                    "score": 20,
                }
            )
        elif total_changes > 150:
            score += 10
            rules_triggered.append(
                {
                    "rule": "Diff Churn > 150 lines",
                    "category": "volume",
                    "reason": f"Moderate code churn ({total_changes} lines)",
                    "score": 10,
                }
            )

        # 3. Test presence vs absence analysis
        test_files = [
            fn for fn in file_names if any(t_pat in fn.lower() for t_pat in TEST_INDICATOR_PATTERNS)
        ]
        non_test_files = [fn for fn in file_names if fn not in test_files]

        if non_test_files and not test_files:
            # Code modified with zero test changes
            penalty = 15 if total_changes > 100 else 10
            score += penalty
            rules_triggered.append(
                {
                    "rule": "No Test Modifications",
                    "category": "test_coverage",
                    "reason": f"Core code modified ({len(non_test_files)} file(s)) without corresponding test updates",
                    "score": penalty,
                }
            )
        elif test_files and len(test_files) >= len(non_test_files):
            # Well-tested change earns a risk mitigation credit
            score -= 10
            rules_triggered.append(
                {
                    "rule": "Comprehensive Test Coverage",
                    "category": "test_coverage",
                    "reason": f"Change includes {len(test_files)} test file(s) accompanying modifications",
                    "score": -10,
                }
            )

        # 4. Historical service incident factor
        if has_previous_incidents:
            score += 15
            rules_triggered.append(
                {
                    "rule": "Historical Service Vulnerability",
                    "category": "historical",
                    "reason": f"Service '{service_name or 'target'}' has recorded prior production incidents",
                    "score": 15,
                }
            )

        # 5. Clamp final score to [0, 100]
        score = min(100, max(0, score))

        # Determine RiskLevel
        if score >= 75:
            level = RiskLevel.CRITICAL.value
        elif score >= 50:
            level = RiskLevel.HIGH.value
        elif score >= 25:
            level = RiskLevel.MEDIUM.value
        else:
            level = RiskLevel.LOW.value

        reasons_summary = [r["reason"] for r in rules_triggered if r["score"] > 0]
        reasons_text = (
            "; ".join(reasons_summary[:3]) if reasons_summary else "Standard modification"
        )

        summary = (
            f"IncidentIQ analyzed {total_files} file(s). "
            f"Evaluated risk score is {score}/100 ({level.upper()}). "
            f"Key factors: {reasons_text}."
        )

        return level, score, summary, rules_triggered
