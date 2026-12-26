const API_BASE = "/api/v1";

export function isAuthenticated() {
  if (typeof window === "undefined") return false;
  return !!localStorage.getItem("access_token");
}

export function logout() {
  if (typeof window !== "undefined") {
    localStorage.removeItem("access_token");
    localStorage.removeItem("current_project_id");
    localStorage.removeItem("current_project_name");
    localStorage.removeItem("current_org_id");
    window.location.href = "/login";
  }
}

export function getActiveProjectId(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("current_project_id");
}

export function setActiveProjectId(id: string, name?: string) {
  if (typeof window !== "undefined") {
    localStorage.setItem("current_project_id", id);
    if (name) localStorage.setItem("current_project_name", name);
    window.dispatchEvent(new CustomEvent("project-changed", { detail: { id, name } }));
  }
}

async function fetchWithAuth(endpoint: string, options: RequestInit = {}) {
  const token = typeof window !== "undefined" ? localStorage.getItem("access_token") : null;
  const projectId = typeof window !== "undefined" ? localStorage.getItem("current_project_id") : null;
  const orgId = typeof window !== "undefined" ? localStorage.getItem("current_org_id") : null;

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(projectId ? { "X-Project-ID": projectId } : {}),
    ...(orgId ? { "X-Organization-ID": orgId } : {}),
    ...((options.headers as Record<string, string>) || {}),
  };

  const response = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers,
  });

  if (response.status === 401) {
    logout();
    throw new Error("Session expired. Please log in again.");
  }

  if (!response.ok) {
    let message = "An error occurred";
    try {
      const data = await response.json();
      message = typeof data.detail === "string" ? data.detail : data.detail?.[0]?.msg || message;
    } catch { /* Keep the default message when the server returns non-JSON. */ }
    throw new Error(message);
  }

  if (response.status === 204) return null;
  return response.json();
}

export function getDeliveryHistory() {
  return fetchWithAuth("/notifications/deliveries");
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------
export async function login(email: string, password: string) {
  const response = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });

  if (!response.ok) {
    let message = "Invalid credentials";
    try {
      const data = await response.json();
      message = typeof data.detail === "string" ? data.detail : data.detail?.[0]?.msg || message;
    } catch { /* Keep the default message when the server returns non-JSON. */ }
    throw new Error(message);
  }

  const data = await response.json();
  if (typeof window !== "undefined") {
    localStorage.removeItem("current_org_id");
    localStorage.removeItem("current_project_id");
    localStorage.removeItem("current_project_name");
    localStorage.setItem("access_token", data.access_token);
  }
  return data;
}

export async function registerUser(
  email: string,
  password: string,
  full_name: string,
  organization_name: string,
  username?: string
) {
  const response = await fetch(`${API_BASE}/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, full_name, org_name: organization_name, username }),
  });

  if (!response.ok) {
    let message = "Registration failed";
    try {
      const errorData = await response.json();
      message = errorData.detail || message;
    } catch { /* Keep the default message when the server returns non-JSON. */ }
    throw new Error(message);
  }

  return login(email, password);
}

export async function getCurrentUser() {
  return fetchWithAuth("/auth/me");
}

// ---------------------------------------------------------------------------
// Tenancy: Projects & Collaborators
// ---------------------------------------------------------------------------
export async function fetchProjects() {
  return fetchWithAuth("/tenancy/projects");
}

export async function createProject(payload: {
  name: string;
  description?: string;
  live_url?: string;
  git_repo_url?: string;
  alert_email?: string | null;
} | string, description?: string) {
  const body = typeof payload === "string" 
    ? { name: payload, description } 
    : payload;
  return fetchWithAuth("/tenancy/projects", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function updateProject(id: string, payload: {
  name?: string;
  description?: string;
  live_url?: string;
  git_repo_url?: string;
  alert_email?: string | null;
}) {
  return fetchWithAuth(`/tenancy/projects/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function getProject(id: string) {
  return fetchWithAuth(`/tenancy/projects/${id}`);
}

export async function deleteProject(id: string) {
  return fetchWithAuth(`/tenancy/projects/${id}`, {
    method: "DELETE",
  });
}

export async function fetchProjectCollaborators(projectId: string) {
  return fetchWithAuth(`/tenancy/projects/${projectId}/collaborators`);
}

export async function inviteProjectCollaborator(projectId: string, payload: {
  email?: string;
  username?: string;
  role?: string;
}) {
  return fetchWithAuth(`/tenancy/projects/${projectId}/collaborators`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Tenancy: Services
// ---------------------------------------------------------------------------
export async function fetchServices(projectId?: string) {
  const q = projectId ? `?project_id=${projectId}` : "";
  return fetchWithAuth(`/tenancy/services${q}`);
}

export async function getServiceCatalog(project: string, search: string, offset: number, limit: number, signal: AbortSignal) {
  const params = new URLSearchParams({search, offset: String(offset), limit: String(limit)});
  return fetchWithAuth(`/monitoring/catalog?${params}`, {
    headers: { "X-Project-ID": project }, signal,
  });
}

export function createFirstMonitor(payload: {
  name: string;
  project_name?: string;
  health_check_url: string;
  check_interval_seconds: number;
  alert_email?: string;
}): Promise<{id: string; name: string}> {
  return fetchWithAuth("/tenancy/first-monitor", {method:"POST", body:JSON.stringify(payload)});
}

export async function createService(payload: {
  project_id: string;
  name: string;
  tier: string;
  description?: string;
  health_check_url?: string;
  check_interval_seconds?: number;
}) {
  return fetchWithAuth("/tenancy/services", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateService(serviceId: string, payload: Partial<{
  name: string;
  tier: string;
  description: string;
  health_check_url: string;
  check_interval_seconds: number;
  is_active: boolean;
}>) {
  return fetchWithAuth(`/tenancy/services/${serviceId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteService(serviceId: string) {
  return fetchWithAuth(`/tenancy/services/${serviceId}`, {
    method: "DELETE",
  });
}

// ---------------------------------------------------------------------------
// Synthetic Monitoring
// ---------------------------------------------------------------------------
export async function fetchMonitoredServices(projectId?: string) {
  const q = projectId ? `?project_id=${projectId}` : "";
    return fetchWithAuth(`/monitoring/services${q}`, projectId ? { headers: { "X-Project-ID": projectId } } : {});
}

export async function probeService(serviceId: string) {
  return fetchWithAuth(`/monitoring/services/${serviceId}/probe`, {
    method: "POST",
  });
}

export async function getCheckCoverage(project: string, service: string) {
  return fetchWithAuth(`/monitoring/services/${service}/coverage`, {
    headers: { "X-Project-ID": project },
  });
}

export async function getServiceHealthHistory(serviceId: string, limit = 20, current = false) {
  return fetchWithAuth(`/monitoring/services/${serviceId}/history?limit=${limit}&current_config=${current}`);
}

export async function updateMonitoringConfig(serviceId: string, payload: {
  health_check_url?: string | null;
  check_interval_seconds: number;
}) {
  return fetchWithAuth(`/monitoring/services/${serviceId}/config`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Incidents
// ---------------------------------------------------------------------------
export async function getIncidents(statusFilter?: string, severityFilter?: string, limit = 250, offset = 0, serviceId?: string) {
  const params = new URLSearchParams();
  if (serviceId) params.set("service_id", serviceId);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  if (statusFilter) params.append("status", statusFilter);
  if (severityFilter) params.append("severity", severityFilter);
  const q = params.toString() ? `?${params.toString()}` : "";
  return fetchWithAuth(`/incidents${q}`);
}

export async function getIncident(id: string) {
  return fetchWithAuth(`/incidents/${id}`);
}

export async function updateIncidentStatus(id: string, status: string, notes?: string) {
  return fetchWithAuth(`/incidents/${id}/status`, {
    method: "PATCH",
    body: JSON.stringify({ status, notes }),
  });
}

export async function getIncidentTimeline(id: string) {
  return fetchWithAuth(`/incidents/${id}/timeline`);
}

export async function getIncidentCorrelations(id: string) {
  return fetchWithAuth(`/incidents/${id}/correlations`);
}

export async function getSimilarIncidents(id: string) {
  return fetchWithAuth(`/incidents/${id}/similar`);
}

export async function seedScenario(scenarioId: string) {
  return fetchWithAuth(`/incidents/scenarios/${scenarioId}/seed`, {
    method: "POST",
  });
}

// ---------------------------------------------------------------------------
// Evidence
// ---------------------------------------------------------------------------
export async function getIncidentEvidence(incidentId: string) {
  return fetchWithAuth(`/incidents/${incidentId}/evidence`);
}

export async function createIncidentEvidence(incidentId: string, payload: {
  title: string;
  content: string;
  evidence_type?: string;
  source?: string;
  reliability_score?: number;
  structured_data?: Record<string, unknown> | null;
}) {
  return fetchWithAuth(`/incidents/${incidentId}/evidence`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Root Cause Analysis (RAG + Mistral 7B)
// ---------------------------------------------------------------------------
export async function generateRCA(incidentId: string) {
  return fetchWithAuth(`/rca/${incidentId}/generate`, {
    method: "POST",
  });
}

export async function getIncidentRCA(incidentId: string) {
  return fetchWithAuth(`/rca/${incidentId}`);
}

// ---------------------------------------------------------------------------
// Engineering Knowledge & Memory
// ---------------------------------------------------------------------------
export async function fetchKnowledge(query?: string, category?: string) {
  const params = new URLSearchParams();
  if (query) params.append("q", query);
  if (category) params.append("category", category);
  const q = params.toString() ? `?${params.toString()}` : "";
  return fetchWithAuth(`/knowledge${q}`);
}

export async function createKnowledge(payload: {
  title: string;
  summary: string;
  category?: string;
  service_id?: string;
  project_id?: string;
  metadata?: Record<string, unknown> | null;
}) {
  return fetchWithAuth("/knowledge", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function promoteRCAToKnowledge(rcaId: string) {
  return fetchWithAuth(`/knowledge/promote/${rcaId}`, {
    method: "POST",
  });
}

export async function verifyKnowledgeItem(knowledgeId: string, status: string = "verified") {
  return fetchWithAuth(`/knowledge/${knowledgeId}/verify`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

// ---------------------------------------------------------------------------
// Reports
// ---------------------------------------------------------------------------
export async function fetchReportsSummary() {
  return fetchWithAuth("/reports/summary");
}

export async function fetchCodeHealth(projectId: string) {
  return fetchWithAuth("/code-health", { headers: { "X-Project-ID": projectId } });
}

export function getPostmortemMarkdownUrl(incidentId: string) {
  return `${API_BASE}/reports/incidents/${incidentId}/markdown`;
}

export function getPostmortemHtmlUrl(incidentId: string) {
  return `${API_BASE}/reports/incidents/${incidentId}/html`;
}

export function getChangeRiskMarkdownUrl(prId: string) {
  return `${API_BASE}/reports/changes/${prId}/markdown`;
}

// ---------------------------------------------------------------------------
// Code Changes & PR Risk Analysis
// ---------------------------------------------------------------------------
export async function fetchPullRequests(state?: string) {
  const q = state ? `?state=${state}` : "";
  return fetchWithAuth(`/changes${q}`);
}

export async function getPullRequest(prId: string) {
  return fetchWithAuth(`/changes/${prId}`);
}

export async function analyzePullRequest(prId: string) {
  return fetchWithAuth(`/changes/${prId}/analyze`, {
    method: "POST",
  });
}

// ---------------------------------------------------------------------------
// Deployments
// ---------------------------------------------------------------------------
export async function fetchDeployments(environment?: string) {
  const q = environment ? `?environment=${environment}` : "";
  return fetchWithAuth(`/deployments${q}`);
}

export async function recordDeployment(payload: {
  environment: string;
  commit_sha: string;
  branch: string;
  status: string;
  service_slug?: string;
  repo_full_name?: string;
  deployed_by?: string;
  metadata?: Record<string, unknown> | null;
}) {
  return fetchWithAuth("/deployments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Application Logs
// ---------------------------------------------------------------------------
export async function fetchRecentLogs(limit = 50, serviceId?: string) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (serviceId) params.set("service_id", serviceId);
  return fetchWithAuth(`/logs?${params}`);
}

export async function ingestLogs(payload: {
  service_slug: string;
  project_id?: string;
  logs: Array<{
    severity: string;
    message: string;
    error_type?: string;
    stack_trace?: string;
    trace_id?: string;
    environment?: string;
    metadata?: Record<string, unknown> | null;
  }>;
}) {
  return fetchWithAuth("/logs/ingest", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Integrations: GitHub & Notifications
// ---------------------------------------------------------------------------
export async function fetchRepositories() {
  return fetchWithAuth("/tenancy/repositories");
}

export async function createRepository(payload: {
  project_id: string;
  github_repo_id: number;
  name: string;
  full_name: string;
  default_branch?: string;
}) {
  return fetchWithAuth("/tenancy/repositories", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getGitHubInstallations() {
  return fetchWithAuth("/integrations/github/installations");
}

export async function getNotificationConfig() {
  return fetchWithAuth("/notifications/config");
}

export async function sendTestNotification(recipient?: string) {
  return fetchWithAuth("/notifications/test", {
    method: "POST",
    body: JSON.stringify({ recipient }),
  });
}

export async function fetchNotificationRecipients() {
  return fetchWithAuth("/notifications/recipients");
}

export async function addNotificationRecipient(payload: { name: string; email: string }) {
  return fetchWithAuth("/notifications/recipients", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function deleteNotificationRecipient(recipientId: string) {
  return fetchWithAuth(`/notifications/recipients/${recipientId}`, {
    method: "DELETE",
  });
}

export async function fetchNotificationRules() {
  return fetchWithAuth("/notifications/rules");
}

export async function upsertNotificationRule(payload: {
  event_type: string;
  recipient_ids: string[];
  is_enabled: boolean;
}) {
  return fetchWithAuth("/notifications/rules", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Customer Problem Feedback
// ---------------------------------------------------------------------------
export async function fetchFeedback(serviceId?: string) {
  const params = new URLSearchParams();
  if (serviceId) params.append("service_id", serviceId);
  const q = params.toString() ? `?${params.toString()}` : "";
  return fetchWithAuth(`/feedback${q}`);
}

export async function submitCustomerFeedback(payload: {
  project_id: string;
  area: string;
  severity?: string;
  feedback_text: string;
  reporter_email?: string;
  service_slug?: string;
}) {
  const res = await fetch(`${API_BASE}/feedback/submit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    let err = "Failed to submit feedback";
    try {
      const data = await res.json();
      err = data.detail || err;
    } catch { /* Keep the default message when the server returns non-JSON. */ }
    throw new Error(err);
  }

  return res.json();
}

export async function correlateFeedback(
  feedbackId: string,
  payload: { incident_id?: string; status?: string }
) {
  return fetchWithAuth(`/feedback/${feedbackId}/correlate`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------------------
// Downloadable Incident Reports
// ---------------------------------------------------------------------------
export async function downloadIncidentPostmortem(
  incidentId: string,
  incidentTitle?: string,
  format: "markdown" | "html" = "markdown"
) {
  const token = typeof window !== "undefined" ? localStorage.getItem("access_token") : null;
  const orgId = typeof window !== "undefined" ? localStorage.getItem("current_org_id") : null;
  const projectId = getActiveProjectId();
  const endpoint =
    format === "markdown"
      ? `/reports/incidents/${incidentId}/markdown`
      : `/reports/incidents/${incidentId}/html`;

  const res = await fetch(`${API_BASE}${endpoint}`, {
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(orgId ? { "X-Organization-ID": orgId } : {}),
      ...(projectId ? { "X-Project-ID": projectId } : {}),
    },
  });

  if (!res.ok) {
    throw new Error("Failed to download incident postmortem report");
  }

  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  const safeName = (incidentTitle || `incident-${incidentId}`)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");
  a.download = `postmortem-${safeName}.${format === "markdown" ? "md" : "html"}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
