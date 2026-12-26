export const colors: Record<string, string> = {
  HEALTHY: "#42dfc1",
  DOWN: "#ff828d",
  DEGRADED: "#ffc16b",
  STALE: "#ffc16b",
};

const labels: Record<string, string> = {
  HEALTHY: "Healthy",
  DOWN: "Down",
  DEGRADED: "Slow",
  UNKNOWN: "Waiting",
  STALE: "Overdue",
  PAUSED: "Paused",
  NOT_CONFIGURED: "No URL",
};

export function monitorLabel(status: string) {
  return labels[status] ?? status.replaceAll("_", " ");
}
