"use client";

import { Suspense, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import {
  fetchServices, getActiveProjectId,
  fetchRecentLogs, ingestLogs,
} from "../../lib/api";

type Service = { id:string; name:string; slug:string };
type Entry = {
  id: string;
  incident_id: string | null;
  service_id: string | null;
  service_name: string | null;
  severity: string;
  title: string;
  content: string;
  timestamp: string;
};
const levels = ["ERROR","FATAL","CRITICAL","WARN","INFO"];

export default function Page() {
  return <Suspense fallback={<p className="iq-muted">Loading logs…</p>}><Scope /></Suspense>;
}

function Scope() {
  const service = useSearchParams().get("service") || "";
  const project = getActiveProjectId();
  return project ? <Records key={project + service} project={project} service={service} />
    : <Link className="iq-button" href="/projects">Choose a project</Link>;
}

function Records({project, service}: {project: string; service: string}) {
  const router = useRouter();
  const [severity, setSeverity] = useState("");
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");
  const [adding, setAdding] = useState(false);
  const services = useQuery<Service[]>({
    queryKey: ["service-catalog", project],
    queryFn: () => fetchServices(project),
    retry: 1,
  });
  const list = services.data ?? [];
  const selected = list.find(s => s.id === service);
  const invalid = !!service && services.isSuccess && !selected;
  const entries = useQuery<Entry[]>({
    queryKey: ["logs", project, service],
    queryFn: () => fetchRecentLogs(100, service || undefined),
    enabled: !service || !!selected,
    refetchInterval: 30000,
    retry: 1,
  });
  const rows = entries.data?.filter(row =>
    (!service || row.service_id === service) &&
    (!severity || row.severity === severity) &&
    [row.service_name, row.content, row.title].some(value =>
      value?.toLowerCase().includes(search.trim().toLowerCase())
    )
  ) ?? [];
  const options = list.map(s => <option key={s.id} value={s.id}>{s.name} · {s.slug}</option>);
  const refresh = () => {
    services.refetch();
    if (!service || selected) entries.refetch();
  };

  async function perform(action: () => Promise<string>) {
    setBusy(true);
    setNotice("");
    setFailure("");
    try {
      if (getActiveProjectId() !== project) throw new Error("Project changed. Refresh the page.");
      setNotice(await action());
    } catch (err) {
      setFailure(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusy(false);
    }
  }

  function copy(text: string) {
    return perform(async () => {
      if (!navigator.clipboard) throw new Error("Clipboard unavailable. Select and copy the text manually.");
      await navigator.clipboard.writeText(text);
      return "Copied to clipboard.";
    });
  }

  const snippet = `curl "$INCIDENTIQ_URL/api/v1/logs/ingest" -H "Authorization: Bearer $TOKEN" -H "X-Project-ID: ${project}" -H "Content-Type: application/json" -d '${JSON.stringify({service_slug:selected?.slug || "SERVICE_SLUG",logs:[{severity:"ERROR",message:"Request timed out"}]}).replaceAll("'","'\\''")}'`;

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name:string) => String(form.get(name) ?? "").trim();
    const target = list.find(s => s.id === value("service"));
    perform(async () => {
      if (value("service") && !target) throw new Error("Select a current service.");
      if (!target) throw new Error("Choose a service");
      const result = await ingestLogs({project_id:project,service_slug:target.slug,logs:[{
        severity:value("severity"),message:"[Simulation] "+value("message"),environment:"simulation",
        error_type:value("exception"),stack_trace:value("stack"),trace_id:crypto.randomUUID(),
      }]});
      const confirmation = result.errors_recorded ? "Log saved." + (result.correlated_incident_id?" Linked to an incident.":"") : "Received but not stored. INFO logs are discarded.";
      setAdding(false);
      await entries.refetch();
      return confirmation;
    });
  }

  const error = services.error || entries.error;
  return <div className="iq-view text-sm [overflow-wrap:anywhere]">
    <header className="iq-row">
      <div><h1>Application logs</h1>
        <p className="iq-muted">Latest 100 log entries · Refreshes every 30 seconds</p>
      </div>
      <div className="iq-row">
        <button className="iq-button" onClick={refresh} disabled={entries.isFetching}>Refresh</button>
        <button className="iq-button primary" aria-expanded={adding}
          disabled={busy || !services.isSuccess || invalid} onClick={() => setAdding(!adding)}>
          {adding ? "Cancel" : "Simulate log"}
        </button>
      </div>
    </header>
    {error && <p className="iq-error" role="alert">Unable to load logs or services. {error.message}</p>}
    {invalid && <p className="iq-error">Service unavailable in this project. <Link href="/logs">Clear service filter</Link></p>}
    {adding && <form className="iq-panel grid gap-4 p-5" onSubmit={submit}>
      <h2>Record a test log</h2>
      <p className="iq-muted">This writes a real entry marked as a simulation. An active incident may be linked automatically.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 min-w-0">Service
          <select name="service" defaultValue={service} required>
            <option value="">Choose a service</option>{options}
          </select>
        </label>
        <label className="grid gap-1 min-w-0">Severity
          <select name="severity">{levels.map(level => <option key={level}>{level}</option>)}</select>
        </label>
      </div>
      <label className="grid">Message<input name="message" required maxLength={4900} defaultValue="Connection timeout"/></label>
      <label className="grid">Exception type<input name="exception" maxLength={255}/></label>
      <label>Stack trace<textarea className="block w-full bg-slate-950 p-3" name="stack" maxLength={2000}/></label>
      <button disabled={busy} className="iq-button primary justify-self-start">Record log</button>
    </form>}
    {notice && <p role="status" className="text-teal-300">{notice}</p>}
    {failure && <p role="alert" className="iq-error">{failure}</p>}
    <section className="iq-panel">
      <header className="grid gap-3">
        <h2>Log entries{entries.isSuccess && !invalid && " · " + rows.length}</h2>
        <div className="grid gap-3 sm:grid-cols-3">
          <input type="search" aria-label="Search results" placeholder="Search results" value={search} onChange={e=>setSearch(e.target.value)} />
          <select aria-label="Filter by service" value={service} onChange={e=> router.replace("/logs" + (e.target.value ? "?service="+e.target.value : ""))}>
            <option value="">All services</option>{options}
          </select>
          <select aria-label="Filter by severity" value={severity} onChange={e=>setSeverity(e.target.value)}>
            <option value="">All severities</option>{levels.map(level=><option key={level}>{level}</option>)}
          </select>
        </div>
        
      </header>
      {!invalid && !error && (entries.isPending ? <p className="iq-empty">Loading…</p>
        : !rows.length ? <p className="iq-empty">No matching logs in the latest results.</p>
        : rows.map(row => <article key={row.id} className="grid grid-cols-1 gap-3 p-5 border-b border-slate-700/60">
          <div className="iq-row">
            <strong className={["WARN","degraded"].includes(row.severity) ? "text-amber-300" : ["INFO","minor"].includes(row.severity) ? "text-sky-300" : "text-rose-300"}>{row.severity.toUpperCase()}</strong>
            <span>{row.service_name || "Project-wide"}</span>
            <time className="iq-muted">{new Date(row.timestamp).toLocaleString()}</time>
          </div>
          <strong>{row.title}</strong>
          <pre className="overflow-auto bg-slate-950 p-3 text-xs">{row.content}</pre>
          <button disabled={busy} className="iq-button justify-self-start" onClick={()=>copy(row.content)}>Copy log</button>
          {row.incident_id && <Link className="text-teal-300 hover:underline" href={"/incidents/"+row.incident_id}>
            View incident · {row.incident_id.slice(0,8)}
          </Link>}
        </article>))}
    </section>
    <details className="iq-panel p-5">
      <summary className="cursor-pointer">cURL ingestion example</summary>
      <pre className="my-4 overflow-auto bg-slate-950 p-3 text-xs">{snippet}</pre>
      <button disabled={busy} className="iq-button" onClick={()=>copy(snippet)}>Copy example</button>
    </details>
  </div>;
}
