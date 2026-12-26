"use client";

import { useSyncExternalStore } from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle2, CircleDashed, CircleDot, RefreshCw, Search, ShieldCheck } from "lucide-react";
import { getActiveProjectId } from "../../lib/api";
import s from "./incidents.module.css";

export type Status = "triggered" | "acknowledged" | "investigating" | "mitigated" | "resolved";
export type Incident = {
  id: string;
  incident_code: string;
  title: string;
  description: string | null;
  service_name: string | null;
  service_id?: string | null;
  source: string;
  status: Status;
  severity: "P1" | "P2" | "P3" | "P4";
  created_at: string;
};
export type IncidentDetail = Incident & {
  project_id: string | null;
  acknowledged_at: string | null;
  resolved_at: string | null;
  events: {
    id: string;
    event_type: string;
    source: string;
    title: string;
    description: string | null;
    timestamp: string;
  }[];
};

function subscribeProject(notify: () => void) {
  window.addEventListener("project-changed", notify);
  window.addEventListener("storage", notify);
  return () => {
    window.removeEventListener("project-changed", notify);
    window.removeEventListener("storage", notify);
  };
}

export function useProject() {
  return useSyncExternalStore(subscribeProject, getActiveProjectId, () => undefined);
}

export function ProjectPrompt() {
  return <div className={s.empty}>
    <h2>Select a project to view incidents</h2>
    <Link className={s.button} href="/projects">Manage projects</Link>
  </div>;
}

export function incidentCode(incident: Incident) {
  return incident.incident_code || "INC-" + incident.id.slice(0, 6).toUpperCase();
}

export function displayName(code: string) {
  return code.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
}

export function Severity({ value }: { value: Incident["severity"] }) {
  return <span className={s.severity} data-level={value}>{value}</span>;
}

const statusDetails = {
  triggered: { icon: CircleDot, label: "Triggered" },
  acknowledged: { icon: CheckCircle2, label: "Acknowledged" },
  investigating: { icon: Search, label: "Investigating" },
  mitigated: { icon: ShieldCheck, label: "Mitigated" },
  resolved: { icon: CheckCircle2, label: "Resolved" },
};

export function StatusLabel({ value }: { value: Status }) {
  const { icon: Icon, label } = statusDetails[value] ?? { icon: CircleDashed, label: displayName(value) };
  return <span className={s.status} data-status={value}><Icon size={14} />{label}</span>;
}

export function dateTime(value: string | number, format: "short" | "clock" | "full" = "full") {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "Unknown time";
  return date.toLocaleString(undefined, {
    month: format === "clock" ? undefined : "short",
    day: format === "clock" ? undefined : "numeric",
    year: format === "full" ? "numeric" : undefined,
    hour: "2-digit", minute: "2-digit", second: format === "short" ? undefined : "2-digit",
    hourCycle: "h23",
  });
}

export function duration(start: string, end: number) {
  const elapsed = end - Date.parse(start);
  if (!Number.isFinite(elapsed) || elapsed < 0) return "—";
  const minutes = Math.floor(elapsed / 60000);
  if (!minutes) return "<1m";
  if (minutes < 60) return minutes + "m";
  if (minutes < 1440) return Math.floor(minutes / 60) + "h " + minutes % 60 + "m";
  return Math.floor(minutes / 1440) + "d " + Math.floor(minutes / 60) % 24 + "h";
}

export function Refresh({ query }: {
  query: { dataUpdatedAt: number; isFetching: boolean; refetch: () => unknown };
}) {
  return <div className={s.actions}>
    {!!query.dataUpdatedAt && <span className={s.updated}>
      Updated <time title={dateTime(query.dataUpdatedAt)}>{dateTime(query.dataUpdatedAt, "clock")}</time>
    </span>}
    <button className={s.button} disabled={query.isFetching} onClick={() => query.refetch()}>
      <RefreshCw size={14} className={query.isFetching ? s.spin : undefined} /> Refresh
    </button>
  </div>;
}

export function Failure({ message, retry }: { message: string; retry?: () => void }) {
  return <div role="alert" className={s.error}>
    <AlertCircle size={16} />
    <span>{message}</span>
    {retry && <button onClick={retry}>Retry</button>}
  </div>;
}
