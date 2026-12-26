"""Blast Radius Analysis Engine.

Determines the direct and downstream systemic impact of a pull request
or code modification across service boundaries, databases, APIs, and infrastructure.
"""

from typing import Any


class BlastRadiusAnalyzer:
    """Calculates systemic blast radius from changed files and architecture metadata."""

    def __init__(self, known_service_dependencies: dict[str, list[str]] | None = None):
        # Known dependency graph: service -> downstream services dependent on it
        self.dependencies = known_service_dependencies or {}

    def analyze(
        self,
        files_changed: list[dict[str, Any]],
        repository_name: str | None = None,
        service_name: str | None = None,
    ) -> dict[str, Any]:
        """Analyze changed files to produce structured blast radius report.

        Args:
            files_changed: List of file objects with 'filename' and optional diff stats.
            repository_name: Repository name.
            service_name: Explicitly associated service name.

        Returns:
            Dictionary containing directly affected service, downstream impact,
            API boundaries, database impact, infrastructure impact, and overall severity.
        """
        file_names = [f.get("filename", "") for f in files_changed]

        # 1. Identify directly affected service
        direct_service = service_name
        if not direct_service:
            # Infer from directory prefix or repository
            for fn in file_names:
                parts = fn.split("/")
                if len(parts) > 1 and parts[0] in ["services", "apps", "packages"]:
                    direct_service = parts[1]
                    break
            if not direct_service and repository_name:
                direct_service = repository_name.split("/")[-1]
            if not direct_service:
                direct_service = "monolith-core"

        # 2. Compute downstream affected services from dependency graph
        downstream = list(self.dependencies.get(direct_service, []))
        # Also check if shared libraries or db are touched
        is_shared_lib = any("shared" in fn.lower() or "common" in fn.lower() for fn in file_names)
        if is_shared_lib:
            for s in self.dependencies:
                if s not in downstream and s != direct_service:
                    downstream.append(s)

        # 3. API boundary impact
        api_files = [
            fn
            for fn in file_names
            if any(
                k in fn.lower() for k in ["router", "controller", "endpoint", "openapi", "graphql"]
            )
        ]

        # 4. Database / Schema impact
        migration_files = [
            fn
            for fn in file_names
            if any(k in fn.lower() for k in ["migration", "alembic", ".sql", "schema"])
        ]
        has_db_impact = len(migration_files) > 0

        # 5. Infrastructure & configuration impact
        infra_files = [
            fn
            for fn in file_names
            if any(
                k in fn.lower()
                for k in ["docker", "k8s", "infra/", "terraform", ".env", "helm", "compose"]
            )
        ]
        has_infra_impact = len(infra_files) > 0

        # 6. Dependency manifest changes
        dep_files = [
            fn
            for fn in file_names
            if any(
                k in fn.lower()
                for k in ["requirements.txt", "package.json", "go.mod", "pom.xml", "cargo.toml"]
            )
        ]

        # 7. Overall blast radius classification
        if has_db_impact and len(downstream) > 1:
            impact_level = "critical"
        elif has_db_impact or has_infra_impact or len(downstream) > 0:
            impact_level = "cross_cutting"
        elif len(api_files) > 0 or len(dep_files) > 0:
            impact_level = "moderate"
        else:
            impact_level = "isolated" if direct_service in self.dependencies else "unknown"

        return {
            "directly_affected_service": direct_service,
            "downstream_services": downstream,
            "dependencies_known": direct_service in self.dependencies,
            "impact_level": impact_level,
            "api_boundaries": {
                "modified": len(api_files) > 0,
                "files": api_files[:5],
                "count": len(api_files),
            },
            "database_impact": {
                "has_migrations": has_db_impact,
                "files": migration_files[:5],
                "count": len(migration_files),
            },
            "infrastructure_impact": {
                "has_infra_changes": has_infra_impact,
                "files": infra_files[:5],
                "count": len(infra_files),
            },
            "dependency_impact": {
                "has_dependency_changes": len(dep_files) > 0,
                "files": dep_files[:5],
                "count": len(dep_files),
            },
            "total_files_evaluated": len(files_changed),
        }
