"use client";

import Link from "next/link";
import { useContext } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Send } from "lucide-react";
import {
  getCurrentUser, getNotificationConfig, sendTestNotification,
  fetchRepositories, createRepository, updateProject,
} from "../../lib/api";
import { ProjectInventory, type Project } from "../ProjectInventory";
import { useProject } from "../incidents/incident";

type Profile = { full_name: string; email: string; username?: string };
type EmailConfig = {
  notification_enabled: boolean; dry_run: boolean; smtp_host: string | null;
  smtp_port: number; smtp_from: string; smtp_tls: boolean;
};
type Repository = { id: string; full_name: string; default_branch: string; is_active: boolean };

function Notice({ query }: {
  query: { isError: boolean; isPaused: boolean; isPending: boolean; refetch: () => unknown };
}) {
  if (query.isError || query.isPaused) return (
    <div className="iq-row iq-error" role="alert">
      Latest settings unavailable.
      <button className="iq-button" onClick={() => query.refetch()}>Retry</button>
    </div>
  );
  return query.isPending ? <p role="status">Loading…</p> : null;
}

function Snippet({ text }: { text: string }) {
  const copy = useMutation({ mutationFn: () => navigator.clipboard.writeText(text) });
  return (
    <div className="iq-row rounded-lg bg-[#0b1019] p-3">
      <code className="min-w-0 flex-[1_1_420px] select-all text-xs whitespace-pre-wrap text-[#a5dbff] [overflow-wrap:anywhere]">{text}</code>
      <button className="iq-button" onClick={() => copy.mutate()}><Copy size={14} />{copy.isSuccess ? "Copied" : "Copy"}</button>
      {copy.isError && <p role="alert">Select the text and copy it manually.</p>}
    </div>
  );
}

function ProjectSettings({ project }: { project: Project }) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (data: FormData) => {
      const value = (field: string) => String(data.get(field) || "").trim();
      if (value("name").length < 2) throw new Error("Enter a project name of at least two characters.");
      return updateProject(project.id, {
        name: value("name"), description: value("description"),
        live_url: value("live_url"), git_repo_url: value("git_repo_url"),
        alert_email: value("alert_email") || null,
      });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["workspace"] }),
  });
  return (
    <section className="iq-panel">
      <header className="iq-row"><h2>Project details</h2>
        {project.live_url && /^https?:\/\//i.test(project.live_url) &&
          <a className="text-[#91bdff]" href={project.live_url} target="_blank" rel="noopener noreferrer">Open website</a>}
      </header>
      <form className="space-y-4 p-5" onChange={() => { if (!save.isPending) save.reset(); }}
        onSubmit={(e) => { e.preventDefault(); save.mutate(new FormData(e.currentTarget)); }}>
        <fieldset className="grid gap-4 md:grid-cols-2" disabled={save.isPending}>
          <label className="grid gap-1.5">Project name<input required name="name" minLength={2} maxLength={255} defaultValue={project.name} /></label>
          <label className="grid gap-1.5">Default alert email<input name="alert_email" type="email" defaultValue={project.alert_email || ""} /></label>
          <label className="grid gap-1.5">Website<input name="live_url" type="url" pattern="https?://.+" defaultValue={project.live_url || ""} /></label>
          <label className="grid gap-1.5">Repository URL<input name="git_repo_url" type="url" pattern="https?://.+" defaultValue={project.git_repo_url || ""} /></label>
          <label className="grid gap-1.5 md:col-span-2">Description<input name="description" defaultValue={project.description || ""} /></label>
        </fieldset>
        <p className="iq-muted">The default email receives alerts without a matching notification rule. Clear it to remove the default recipient.</p>
        {save.isError && <p role="alert" className="iq-error">{save.error.message}</p>}
        <div className="flex items-center gap-3">
          <button className="iq-button primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save changes"}</button>
          {save.isSuccess && <span role="status" className="text-[#42dfc1]">Project saved</span>}
        </div>
      </form>
    </section>
  );
}

function EmailSettings() {
  const query = useQuery<EmailConfig>({ queryKey: ["email-config"], queryFn: getNotificationConfig });
  const config = query.data;
  const status = !config?.notification_enabled ? "Disabled" : config.dry_run ? "Dry run" :
    config.smtp_host ? "Configured" : "Unconfigured";
  const test = useMutation({
    mutationFn: (email: string): Promise<{ success: boolean; message: string }> => sendTestNotification(email),
  });
  return (
    <section className="iq-panel space-y-4 p-5">
      <div className="iq-row"><h2>Email delivery</h2>{query.isSuccess && <span className="iq-chip">{status}</span>}</div>
      <Notice query={query} />
      {config && <>
        <p className="text-[#acbed2]">Sender · {config.smtp_from || "Unset"} <span className="ml-4">Relay</span> · {config.smtp_host
          ? config.smtp_host + ":" + config.smtp_port + (config.smtp_tls ? " (STARTTLS)" : " (plain SMTP)") : "Unset"}</p>
        {status === "Configured" ? (
          <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => {
            e.preventDefault();
            test.mutate(String(new FormData(e.currentTarget).get("email")));
          }}>
            <label className="grid min-w-0 gap-1.5">Test recipient<input type="email" name="email" required placeholder="you@example.com" /></label>
            <button className="iq-button" disabled={test.isPending || !query.isSuccess || query.isPaused}>
              <Send size={14} />{test.isPending ? "Sending…" : "Send test email"}
            </button>
          </form>
        ) : <p className="iq-muted">Test emails are unavailable in this mode. Check the server’s notification settings.</p>}
        {test.isError && <p className="iq-error" role="alert">{test.error.message}</p>}
        {test.data && <p role="status" className={test.data.success ? "text-[#42dfc1]" : "iq-error"}>{test.data.message}</p>}
      </>}
    </section>
  );
}

function Repositories({ project }: { project: string }) {
  const query = useQuery<Repository[]>({ queryKey: ["repositories", project], queryFn: fetchRepositories });
  const add = useMutation({
    mutationFn: (form: FormData) => {
      const full = String(form.get("full_name")).trim();
      return createRepository({
        project_id: project, github_repo_id: Number(form.get("id")),
        name: full.split("/")[1], full_name: full, default_branch: String(form.get("branch")).trim(),
      });
    },
    onSuccess: () => query.refetch(),
  });
  return (
    <section className="iq-panel space-y-4 p-5">
      <h2>GitHub repositories</h2>
      <Notice query={query} />
      {query.data?.map((repo) => <p key={repo.id}>{repo.full_name} · {repo.default_branch} · {repo.is_active ? "Enabled" : "Disabled"}</p>)}
      {query.data?.length === 0 && <p className="iq-muted">No repositories linked to this project.</p>}
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => {
        e.preventDefault();
        const form = e.currentTarget;
        add.mutate(new FormData(form), { onSuccess: () => form.reset() });
      }}>
        <label className="grid min-w-0 gap-1.5">Owner and repository<input required name="full_name" pattern="[^/ ]+/[^/ ]+" placeholder="owner/repo" /></label>
        <label className="grid min-w-0 gap-1.5">GitHub repository ID<input required name="id" type="number" min={1} max={Number.MAX_SAFE_INTEGER} /></label>
        <label className="grid min-w-0 gap-1.5">Default branch<input required name="branch" defaultValue="main" /></label>
        <button className="iq-button" disabled={add.isPending}>{add.isPending ? "Adding…" : "Add repository"}</button>
      </form>
      {add.isError && <p className="iq-error" role="alert">{add.error.message}</p>}
      {add.isSuccess && <p role="status">Repository saved.</p>}
      <p className="iq-muted">Use the numeric ID from GitHub. To receive pull request events, configure your GitHub App separately with the matching webhook secret and a publicly reachable URL.</p>
      <Snippet text={window.location.origin + "/api/v1/integrations/github/webhook"} />
    </section>
  );
}

export default function SettingsPage() {
  const id = useProject();
  const project = useContext(ProjectInventory).find((item) => item.id === id);
  const profile = useQuery<Profile>({ queryKey: ["profile"], queryFn: getCurrentUser });
  const org = typeof window === "undefined" ? null : localStorage.getItem("current_org_id");
  return (
    <div className="iq-view [overflow-wrap:anywhere]">
      <header className="iq-row">
        <div><h1>Settings</h1><p className="iq-muted">{project?.name || "Workspace"}</p></div>
        <Link href="/projects" className="iq-button">Manage projects</Link>
      </header>
      {project && <ProjectSettings key={project.id} project={project} />}
      <EmailSettings />
      {project && <>
        <Repositories key={project.id} project={project.id} />
        <details className="iq-panel space-y-3 p-5">
          <summary className="cursor-pointer font-semibold">Send application logs</summary>
          <p>Use Bash with your access token in <code>INCIDENTIQ_TOKEN</code>. Replace <code>api</code> with a service name or slug. This writes a sample log to the selected project.</p>
          <Snippet text={[
            'curl -X POST "' + window.location.origin + '/api/v1/logs/ingest"',
            '-H "Authorization: Bearer $INCIDENTIQ_TOKEN"',
            '-H "X-Organization-ID: ' + org + '"',
            '-H "X-Project-ID: ' + project.id + '"',
            '-H "Content-Type: application/json"',
            `-d '{"service_slug":"api","logs":[{"severity":"WARN","message":"Sample warning from settings"}]}'`,
          ].join(" ")} />
          <Link className="text-[#91bdff]" href="/logs">View logs</Link>
        </details>
      </>}
      <section className="iq-panel space-y-3 p-5">
        <h2>Account</h2>
        <Notice query={profile} />
        {profile.data && <p>{profile.data.full_name} · {profile.data.email} {profile.data.username && "· @" + profile.data.username}</p>}
      </section>
    </div>
  );
}
