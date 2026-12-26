"use client";

import { createContext, useContext } from "react";
import Link from "next/link";
import { Activity, ArrowUpRight, CodeXml } from "lucide-react";
import { setActiveProjectId } from "../lib/api";

export type Project = {
  id: string;
  name: string;
  description?: string | null;
  live_url?: string | null;
  git_repo_url?: string | null;
  alert_email?: string | null;
  monitor_count: number;
  service_count: number;
  has_code_review: boolean;
};
export const ProjectInventory = createContext<Project[]>([]);

export function ProjectLinks({ project }: { project: string }) {
  const projects = useContext(ProjectInventory);
  const current = projects.find(p => p.id === project);
  const monitored = projects.filter(p => p.monitor_count > 0 && p.id !== project);
  if (!current) return null;
  return <section className="iq-panel iq-projects">
    <header className="iq-row">
      <div><h2>{current.name}</h2><p className="iq-muted">No monitors in this project</p></div>
      {current.has_code_review && <Link className="iq-button primary" href="/code-health">
        <CodeXml size={16}/> View code health <ArrowUpRight size={14}/>
      </Link>}
    </header>
    {monitored.length > 0 && <div className="iq-project-options">
      <span>Switch to a monitored project</span>
      {monitored.map(p => <button key={p.id} className="iq-button"
        onClick={() => setActiveProjectId(p.id, p.name)}>
        <Activity size={16}/> {p.name} · {p.monitor_count} {p.monitor_count === 1 ? "monitor" : "monitors"}
      </button>)}
    </div>}
  </section>;
}
