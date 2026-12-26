"""Ground-Truth Cluster and Relevance Definition for Incident Retrieval Evaluation.

In IncidentIQ:
A retrieved incident j is defined as RELEVANT to query incident q (j != q) if:
1. It shares the same service domain and root failure archetype (e.g., database connection pool exhaustion,
   authorization token validation failure, or endpoint health probe failure).
2. Ground-truth relevance is deterministically mapped based on project metadata (service_name + incident archetype).
"""

from typing import Any


class GroundTruthManager:
    """Manages ground-truth relevance labeling for incident retrieval evaluation."""

    def __init__(self, incidents: list[dict[str, Any]], services: list[dict[str, Any]] | None = None):
        self.incidents = incidents
        self.services_map = {s["id"]: s.get("name", "Unknown") for s in (services or [])}
        self.incident_to_cluster: dict[str, str] = {}
        self.cluster_to_incidents: dict[str, list[str]] = {}
        self._build_clusters()

    def _build_clusters(self):
        """Map each incident to its ground-truth failure cluster."""
        for inc in self.incidents:
            inc_id = inc["id"]
            svc_id = inc.get("service_id")
            svc_name = inc.get("service_name") or self.services_map.get(svc_id, "Platform Service")
            title = (inc.get("title") or "").strip()

            # Normalize cluster key: service + standardized failure signature
            cluster_key = f"{svc_name.lower()}::{title.lower()}"
            self.incident_to_cluster[inc_id] = cluster_key
            self.cluster_to_incidents.setdefault(cluster_key, []).append(inc_id)

    def get_relevant_incident_ids(self, query_incident_id: str) -> set[str]:
        """Return the set of incident IDs known to be relevant to the query incident (excluding self)."""
        cluster_key = self.incident_to_cluster.get(query_incident_id)
        if not cluster_key:
            return set()
        all_in_cluster = self.cluster_to_incidents.get(cluster_key, [])
        return {inc_id for inc_id in all_in_cluster if inc_id != query_incident_id}

    def get_evaluable_incidents(self) -> list[dict[str, Any]]:
        """Return incidents that have at least 1 known relevant peer incident in the corpus."""
        evaluable = []
        for inc in self.incidents:
            relevant = self.get_relevant_incident_ids(inc["id"])
            if len(relevant) >= 1:
                evaluable.append(inc)
        return evaluable

    def get_cluster_summary(self) -> dict[str, Any]:
        """Return statistical overview of ground truth clusters."""
        return {
            "total_incidents": len(self.incidents),
            "total_clusters": len(self.cluster_to_incidents),
            "clusters_with_multiple_incidents": sum(1 for incs in self.cluster_to_incidents.values() if len(incs) > 1),
            "evaluable_incidents_count": len(self.get_evaluable_incidents()),
            "cluster_breakdown": {
                cluster: len(incs)
                for cluster, incs in sorted(self.cluster_to_incidents.items(), key=lambda x: -len(x[1]))
            },
        }
