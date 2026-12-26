"use client";

import { Suspense, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import {
  fetchServices, getActiveProjectId,
  fetchFeedback, getIncidents, submitCustomerFeedback, correlateFeedback,
} from "../../lib/api";

type Service = { id:string; name:string; slug:string };
type Entry = {
  id: string;
  incident_id: string | null;
  service_id: string | null;
  service_name: string | null;
  severity: string;
  area: string;
  feedback_text: string;
  reporter_email: string | null;
  incident_title: string | null;
  created_at: string;
};
const levels = ["degraded","outage","minor"];

export default function Page() {
  return <Suspense fallback={<p className="iq-muted">Loading feedback…</p>}><Scope /></Suspense>;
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
    queryKey: ["feedback", project, service],
    queryFn: () => fetchFeedback(service || undefined),
    enabled: !service || !!selected,
    refetchInterval: 30000,
    retry: 1,
  });
  const rows = entries.data?.filter(row =>
    (!service || row.service_id === service) &&
    (!severity || row.severity === severity) &&
    [row.service_name, row.area, row.feedback_text].some(value =>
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

  const [link,setLink] = useState("");
  const incidents = useQuery<{id:string;title:string;severity:string}[]>({
    queryKey:["feedback-targets",project],enabled:!!link,queryFn:()=>getIncidents()
  });
  const snippet = `fetch("/api/v1/feedback/submit", {
  method: "POST", headers: {"Content-Type":"application/json"},
  body: JSON.stringify(${JSON.stringify({project_id:project,service_slug:selected?.slug,area:"Checkout",severity:"degraded",feedback_text:"Payment timed out"},null,2)})
});`;

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name:string) => String(form.get(name) ?? "").trim();
    const target = list.find(s => s.id === value("service"));
    perform(async () => {
      if (value("service") && !target) throw new Error("Select a current service.");
      const result = await submitCustomerFeedback({project_id:project,service_slug:target?.slug,area:value("area"),severity:value("severity"),feedback_text:value("message"),reporter_email:value("email")||undefined});
      const confirmation = "Report received · "+result.reference_id;
      setAdding(false);
      await entries.refetch();
      return confirmation;
    });
  }

  const error = services.error || entries.error;
  return <div className="iq-view text-sm [overflow-wrap:anywhere]">
    <header className="iq-row">
      <div><h1>Customer feedback</h1>
        <p className="iq-muted">Latest 50 reports · Refreshes every 30 seconds</p>
      </div>
      <div className="iq-row">
        <button className="iq-button" onClick={refresh} disabled={entries.isFetching}>Refresh</button>
        <button className="iq-button primary" aria-expanded={adding}
          disabled={busy || !services.isSuccess || invalid} onClick={() => setAdding(!adding)}>
          {adding ? "Cancel" : "New report"}
        </button>
      </div>
    </header>
    {error && <p className="iq-error" role="alert">Unable to load feedback or services. {error.message}</p>}
    {invalid && <p className="iq-error">Service unavailable in this project. <Link href="/feedback">Clear service filter</Link></p>}
    {adding && <form className="iq-panel grid gap-4 p-5" onSubmit={submit}>
      <h2>Report a customer issue</h2>
      <p className="iq-muted">Reports without a service may match any active project incident. An active incident may be linked automatically.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1 min-w-0">Service
          <select name="service" defaultValue={service} >
            <option value="">Project-wide</option>{options}
          </select>
        </label>
        <label className="grid gap-1 min-w-0">Severity
          <select name="severity">{levels.map(level => <option key={level}>{level}</option>)}</select>
        </label>
      </div>
      <label className="grid">Affected area<input name="area" required maxLength={255}/></label>
      <label>Description<textarea className="block w-full bg-slate-950 p-3" name="message" required minLength={3} maxLength={5000}/></label>
      <label className="grid">Contact email (optional)<input type="email" name="email" maxLength={255}/></label>
      <button disabled={busy} className="iq-button primary justify-self-start">Submit report</button>
    </form>}
    {notice && <p role="status" className="text-teal-300">{notice}</p>}
    {failure && <p role="alert" className="iq-error">{failure}</p>}
    <section className="iq-panel">
      <header className="grid gap-3">
        <h2>Problem reports{entries.isSuccess && !invalid && " · " + rows.length}</h2>
        <div className="grid gap-3 sm:grid-cols-3">
          <input type="search" aria-label="Search results" placeholder="Search results" value={search} onChange={e=>setSearch(e.target.value)} />
          <select aria-label="Filter by service" value={service} onChange={e=> router.replace("/feedback" + (e.target.value ? "?service="+e.target.value : ""))}>
            <option value="">All services</option>{options}
          </select>
          <select aria-label="Filter by severity" value={severity} onChange={e=>setSeverity(e.target.value)}>
            <option value="">All severities</option>{levels.map(level=><option key={level}>{level}</option>)}
          </select>
        </div>
        {entries.isSuccess && !invalid && <p className="iq-muted">{rows.filter(r=>r.incident_id).length} linked · {rows.filter(r=>r.severity==="outage").length} outage reports in these results</p>}
      </header>
      {!invalid && !error && (entries.isPending ? <p className="iq-empty">Loading…</p>
        : !rows.length ? <p className="iq-empty">No matching reports in the latest results.</p>
        : rows.map(row => <article key={row.id} className="grid grid-cols-1 gap-3 p-5 border-b border-slate-700/60">
          <div className="iq-row">
            <strong className={["WARN","degraded"].includes(row.severity) ? "text-amber-300" : ["INFO","minor"].includes(row.severity) ? "text-sky-300" : "text-rose-300"}>{row.severity.toUpperCase()}</strong>
            <span>{row.service_name || "Project-wide"}</span>
            <time className="iq-muted">{new Date(row.created_at).toLocaleString()}</time>
          </div>
          <strong>{row.area} · #{row.id.slice(0,8)}</strong>
          <p>{row.feedback_text}</p><small>{row.reporter_email || "Anonymous"}</small>
          {!row.incident_id && (link!==row.id ?
            <button className="iq-button justify-self-start" onClick={()=>setLink(row.id)}>Link to incident</button>
            : incidents.isError ? <p className="iq-error">{incidents.error.message}</p>
            : <form className="iq-row" onSubmit={e=>{
              e.preventDefault();
              const id=String(new FormData(e.currentTarget).get("incident"));
              perform(async()=>{
                await correlateFeedback(row.id,{incident_id:id});
                setLink(""); await entries.refetch(); return "Incident linked.";
              });
            }}>
              <select required name="incident" aria-label="Target incident">
                <option value="">Choose a recent incident</option>
                {incidents.data?.map(i=><option key={i.id} value={i.id}>{i.severity} · {i.title} · {i.id.slice(0,8)}</option>)}
              </select>
              <button className="iq-button" disabled={busy}>Confirm link</button>
            </form>)}
          {row.incident_id && <Link className="text-teal-300 hover:underline" href={"/incidents/"+row.incident_id}>
            View incident · {row.incident_title || row.incident_id.slice(0,8)}
          </Link>}
        </article>))}
    </section>
    <details className="iq-panel p-5">
      <summary className="cursor-pointer">Public feedback API · JavaScript</summary>
      <pre className="my-4 overflow-auto bg-slate-950 p-3 text-xs">{snippet}</pre>
      <button disabled={busy} className="iq-button" onClick={()=>copy(snippet)}>Copy example</button>
    </details>
  </div>;
}
