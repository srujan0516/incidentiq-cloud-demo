"use client";

import { useContext, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, ArrowUpRight, Folder, Plus, Settings } from "lucide-react";
import { createProject, setActiveProjectId } from "../../lib/api";
import { ProjectInventory, type Project } from "../ProjectInventory";
import { useProject } from "../incidents/incident";

function External({ href, label }: { href?: string | null; label: string }) {
  if (!href || !/^https?:\/\//i.test(href)) return null;
  return (
    <a className="inline-flex items-center gap-1 text-[#91bdff]" href={href} target="_blank" rel="noopener noreferrer">
      {label}<ArrowUpRight size={14} />
    </a>
  );
}

export default function ProjectsPage() {
  const projects = useContext(ProjectInventory);
  const active = useProject();
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [filter, setFilter] = useState("");
  const visible = projects.filter((project) => project.name.toLowerCase().includes(filter.trim().toLowerCase()));

  function open(project: Pick<Project, "id" | "name">, route: string) {
    if (active !== project.id) setActiveProjectId(project.id, project.name);
    router.push(route);
  }

  const create = useMutation({
    mutationFn: async (form: FormData) => {
      const text = (name: string) => String(form.get(name) || "").trim();
      if (text("name").length < 2) throw new Error("Enter at least two characters for the project name.");
      return createProject({
        name: text("name"),
        description: text("description") || undefined,
        live_url: text("live_url") || undefined,
        git_repo_url: text("git_repo_url") || undefined,
        alert_email: text("alert_email") || undefined,
      });
    },
    onSuccess: (project) => open(project, "/dashboard"),
  });

  return (
    <div className="iq-view">
      <header className="iq-row">
        <div>
          <h1>Projects</h1>
          <p className="iq-muted">Each project groups its own services, monitors and incidents.</p>
        </div>
        {!creating && projects.length > 0 && (
          <button className="iq-button primary" onClick={() => { create.reset(); setCreating(true); }}>
            <Plus size={16} /> New project
          </button>
        )}
      </header>
      {(creating || !projects.length) && (
        <section className="iq-panel">
          <header><h2>{projects.length ? "New project" : "Create your first project"}</h2></header>
          <form className="grid gap-4 p-5" onSubmit={(event) => {
            event.preventDefault();
            create.mutate(new FormData(event.currentTarget));
          }}>
            <div className="grid gap-4 md:grid-cols-2">
              <label className="grid gap-2">Project name<input name="name" required minLength={2} maxLength={255} placeholder="Storefront" /></label>
              <label className="grid gap-2">Alert email (optional)<input name="alert_email" type="email" placeholder="oncall@example.com" /></label>
              <label className="grid gap-2">Website (optional)<input name="live_url" type="url" pattern="https?://.+" placeholder="https://example.com" /></label>
              <label className="grid gap-2">Repository URL (optional)<input name="git_repo_url" type="url" pattern="https?://.+" placeholder="https://github.com/owner/repo" /></label>
              <label className="grid gap-2 md:col-span-2">Description (optional)<input name="description" /></label>
            </div>
            <p className="iq-muted">These links are for reference. Add a monitor from the overview after creating your project.</p>
            {create.isError && <p className="iq-error" role="alert">{create.error.message}</p>}
            <div className="flex flex-wrap gap-2">
              <button className="iq-button primary" disabled={create.isPending}>{create.isPending ? "Creating…" : "Create project"}</button>
              {projects.length > 0 && <button className="iq-button" type="button" disabled={create.isPending} onClick={() => setCreating(false)}>Cancel</button>}
            </div>
          </form>
        </section>
      )}
      {!!projects.length && (
        <section className="iq-panel">
          <header className="iq-row">
            <h2>All projects · {projects.length}</h2>
            <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} aria-label="Find a project" placeholder="Find a project" />
          </header>
          {!visible.length && <p className="iq-empty">No projects match your search.</p>}
          <ul className="divide-y divide-[#243143]">
            {visible.map((project) => (
              <li className="iq-row p-5" key={project.id}>
                <div className="min-w-0 flex-[1_1_320px] space-y-2 [overflow-wrap:anywhere]">
                  <h3 className="flex flex-wrap items-center gap-2 font-semibold">
                    <Folder size={16} className="text-[#97a8bc]" />{project.name}
                    {active === project.id && <span className="iq-chip text-[#42dfc1]">Selected</span>}
                  </h3>
                  {project.description && <p className="text-[#bac8db]">{project.description}</p>}
                  <p className="text-xs text-[#9bacc3] flex flex-wrap gap-x-4 gap-y-1">
                    <span>Services · {project.service_count}</span><span>Monitors · {project.monitor_count}</span>
                    {project.has_code_review && <span>Code scan available</span>}
                  </p>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
                    <External href={project.live_url} label="Website" />
                    <External href={project.git_repo_url} label="Repository" />
                    <span className="text-[#a5b7ca]">{project.alert_email || "No default alert email"}</span>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button className="iq-button" disabled={create.isPending} onClick={() => open(project, "/settings")}><Settings size={15} /> Settings</button>
                  {active === project.id ? <Link className="iq-button" href="/dashboard">Overview <ArrowRight size={15} /></Link> :
                    <button className="iq-button" disabled={create.isPending} onClick={() => open(project, "/dashboard")}>Open project <ArrowRight size={15} /></button>}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
