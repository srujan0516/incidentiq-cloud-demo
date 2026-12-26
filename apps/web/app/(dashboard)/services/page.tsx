"use client";

import React, { useContext, useEffect, useRef, useState } from "react";
import { ProjectInventory } from "../ProjectInventory";
import Pagination, { PAGE_SIZE } from "../Pagination";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  fetchServices,
  createService,
  updateService,
  deleteService,
  probeService,
  getActiveProjectId,
  getServiceCatalog,
} from "../../lib/api";
import { Plus, RefreshCw, ExternalLink, Activity, Edit3, Trash2, X } from "lucide-react";
import { colors, monitorLabel } from "../monitorStatus";
import Link from "next/link";

type Service = {
  id: string;
  name: string;
  slug: string;
  tier: string;
  description?: string | null;
  health_check_url: string | null;
  check_interval_seconds: number;
};

type CatalogRow = Service & { status: string; last_checked_at: string | null; open_incident_id: string | null };

export default function ServicesPage() {
  const projects = useContext(ProjectInventory);
  const client = useQueryClient();
  const activeProject = projects.find(p => p.id === getActiveProjectId());
  const [filter, setFilter] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setSearch(filter.trim());
      setOffset(0);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [filter]);
  const [editor, setEditor] = useState<Service | "new" | null>(null);
  const [failure, setFailure] = useState("");
  const [bulkResult, setBulkResult] = useState("");
  const project = activeProject?.id;
  const catalog = useQuery<{items: CatalogRow[]; total: number}>({
    enabled: !!project, refetchInterval: 15000, retry: 1,
    queryKey: ["catalog-page", project, search, offset],
    queryFn: ({ signal }) => getServiceCatalog(project!, search, offset, PAGE_SIZE, signal),
  });
  const loading = catalog.isPending || filter.trim() !== search;
  const visible = loading ? [] : catalog.data?.items ?? [];
  const loadAll = () => Promise.all([
    client.invalidateQueries({ queryKey: ["catalog-page", project] }),
    client.invalidateQueries({ queryKey: ["service-catalog", project] }),
    client.invalidateQueries({ queryKey: ["monitors", project] }),
    client.invalidateQueries({ queryKey: ["workspace"] }),
  ]);

  // Probing states
  const [probingServiceId, setProbingServiceId] = useState<string | null>(null);
  const [isProbingAll, setIsProbingAll] = useState(false);
  const [probeResult, setProbeResult] = useState<{ id: string; success: boolean; latency: number; msg: string } | null>(null);

  const handleDeleteService = async (serviceId: string) => {
    if (!confirm("Are you sure you want to remove this endpoint?")) return;
    try {
      setFailure("");
      await deleteService(serviceId);
      if (visible.length === 1 && offset) setOffset(offset - PAGE_SIZE);
      await loadAll();
    } catch (e) {
      setFailure(e instanceof Error ? e.message : "Failed to delete service");
    }
  };

  const handleProbe = async (serviceId: string) => {
    setProbingServiceId(serviceId);
    setProbeResult(null);
    try {
      const res = await probeService(serviceId);
      setProbeResult({
        id: serviceId,
        success: res.is_healthy,
        latency: res.latency_ms,
        msg: res.is_healthy ? `Healthy (${res.status_code || 200})` : `Probe Failed (${res.error_message || res.status_code || "Timeout"})`
      });
    } catch (e) {
      setProbeResult({
        id: serviceId,
        success: false,
        latency: 0,
        msg: e instanceof Error ? e.message : "Health check failed"
      });
    } finally {
      setProbingServiceId(null);
    }
  };

  const handleProbeAll = async () => {
    setIsProbingAll(true);
    setProbeResult(null);
    setBulkResult("");
    const failures: string[] = [];
    let passed = 0;
    let skipped = 0;
    try {
      const services: Service[] = await fetchServices(project);
      for (const svc of services) {
        if (getActiveProjectId() !== project) return;
        if (!svc.health_check_url) { skipped++; continue; }
        try {
          const result = await probeService(svc.id);
          if (result.is_healthy) passed++;
          else failures.push(svc.name + " — " + (result.error_message || "Unhealthy response"));
        } catch (err) {
          failures.push(svc.name + " — " + (err instanceof Error ? err.message : "Probe request failed"));
        }
      }
      setBulkResult([`Manual checks · ${passed} passed · ${failures.length} failed · ${skipped} unconfigured`, ...failures].join("\n"));
    } catch (err) {
      setFailure(err instanceof Error ? err.message : "Unable to load the project endpoints.");
    } finally {
      setIsProbingAll(false);
    }
  };

  if (!activeProject) return <Link href="/projects">Select a project</Link>;
  const busy = isProbingAll || !!probingServiceId;

  return <div className="iq-view text-sm [overflow-wrap:anywhere]">
    <header className="iq-row">
      <div>
        <h1>Services</h1>
        <p className="iq-muted">Scheduled results refresh every 15 seconds · <Link className="text-teal-300" href="/settings">Project settings</Link></p>
      </div>
      <div className="iq-row">
        <button className="iq-button" disabled={busy || !catalog.isSuccess || !activeProject.service_count}
          onClick={handleProbeAll} title="Run a manual check on every configured endpoint in this project">
          <Activity size={15}/>{isProbingAll ? "Checking…" : "Check all"}
        </button>
        <button className="iq-button primary" onClick={()=>setEditor("new")}><Plus size={15}/>Add service</button>
        <button className="iq-button" aria-label="Refresh services" onClick={loadAll} disabled={catalog.isFetching}>
          <RefreshCw size={15}/>
        </button>
      </div>
    </header>
    {failure && <p className="iq-error" role="alert">{failure}</p>}
    {bulkResult && <p role="status" className="whitespace-pre-line">{bulkResult}</p>}
    <section className="iq-panel" id="endpoints">
      <header className="iq-row">
        <h2>Endpoints{catalog.isSuccess && !loading && " · " + catalog.data.total}</h2>
        <input aria-label="Search endpoints" type="search" maxLength={255} value={filter} onChange={e=>setFilter(e.target.value)}
          placeholder="Search name or URL" className="max-w-full"/>
      </header>
      {loading && <p className="iq-empty">Loading endpoints…</p>}
      {catalog.isError && <p className="iq-error" role="alert">Unable to load services. {catalog.error.message}</p>}
      {catalog.isSuccess && !loading && !visible.length && <div className="iq-empty">
        {offset ? <button className="iq-button" onClick={()=>setOffset(0)}>Return to first page</button>
          : search ? <button className="iq-button" onClick={()=>setFilter("")}>No matches · Clear search</button>
          : <button className="iq-button" onClick={()=>setEditor("new")}>Add your first service</button>}
      </div>}
      {visible.map(svc => {
        const status = svc.status;
        const result = probeResult?.id === svc.id ? probeResult : null;
        const scope = "?service=" + svc.id;
        return <article key={svc.id} className="grid min-w-0 gap-4 border-b border-slate-700/60 p-5 last:border-b-0 lg:grid-cols-[minmax(0,1fr)_minmax(150px,auto)_auto]">
          <div className="min-w-0 space-y-1.5">
            <h3 className="font-semibold text-base">{svc.name} <span className="iq-muted font-normal">· {svc.tier}</span></h3>
            <p className="iq-muted">{svc.slug}{svc.description && " · " + svc.description}</p>
            {svc.health_check_url ? <a href={svc.health_check_url} target="_blank" rel="noreferrer"
              className="inline-flex max-w-full items-center gap-1 text-xs text-slate-300 hover:underline">
              <span className="truncate">{svc.health_check_url}</span><ExternalLink size={12} className="shrink-0"/>
            </a> : <p className="iq-muted">No endpoint configured</p>}
            {svc.open_incident_id && <Link className="block text-amber-300 hover:underline" href={"/incidents/" + svc.open_incident_id}>View open incident ↗</Link>}
            {result && <p role="status" className={result.success ? "text-teal-300" : "text-rose-300"}>
              Manual check · {result.msg}{result.latency > 0 && " · " + Math.round(result.latency) + " ms"}
            </p>}
          </div>
          <div className="space-y-1">
            <span className="iq-chip" style={{ color: catalog.isError ? "#ffc16b" : colors[status] ?? "#b1c4dc" }}>
              {catalog.isError ? "Unavailable" : monitorLabel(status)}
            </span>
            {svc.health_check_url && <p className="iq-muted">Every {svc.check_interval_seconds}s</p>}
            {svc.last_checked_at && <p className="iq-muted">Last check · {new Date(svc.last_checked_at).toLocaleString()}</p>}
          </div>
          <div className="grid content-start gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Link className="iq-button" href={"/monitoring" + scope}>View monitor</Link>
              <button className="iq-button" disabled={busy || !svc.health_check_url} onClick={()=>handleProbe(svc.id)}>
                {probingServiceId === svc.id ? "Checking…" : "Check now"}
              </button>
              <button className="iq-button" aria-label={"Edit " + svc.name} onClick={()=>setEditor(svc)}><Edit3 size={15}/></button>
              <button className="iq-button" aria-label={"Delete " + svc.name} disabled={busy} onClick={()=>handleDeleteService(svc.id)}><Trash2 size={15}/></button>
            </div>
            <nav aria-label={svc.name + " investigation"} className="flex flex-wrap gap-4 text-teal-300">
              <Link href={"/logs" + scope}>Logs</Link>
              <Link href={"/feedback" + scope}>Feedback</Link>
              <Link href={"/incidents" + scope}>Incidents</Link>
            </nav>
          </div>
        </article>;
      })}
      {!loading && catalog.isSuccess && <Pagination label="Service pages" total={catalog.data.total} offset={offset}
        change={next=>{setOffset(next); document.getElementById("endpoints")?.scrollIntoView({block:"start"});}}/>}
    </section>
    {editor && <ServiceEditor service={editor === "new" ? null : editor} project={activeProject.id}
      close={()=>setEditor(null)} saved={()=>{setEditor(null); if(editor === "new"){setFilter(""); setOffset(0);} void loadAll();}}/>}
  </div>;
}

function ServiceEditor({service, project, close, saved}: {
  service: Service | null; project: string; close: () => void; saved: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(()=>{
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const data = new FormData(e.currentTarget);
    const field = (name:string) => String(data.get(name) ?? "").trim();
    const fields = {
      name: field("name"), tier: field("tier"), description: field("description"),
      health_check_url: field("url"), check_interval_seconds: Number(field("interval")),
    };
    if (fields.name.length < 2) return setError("Enter a name with at least two characters.");
    setBusy(true);
    setError("");
    try {
      if (service) await updateService(service.id, fields);
      else await createService({ ...fields, project_id:project });
      saved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save service.");
      setBusy(false);
    }
  }
  return <dialog ref={ref} aria-labelledby="service-editor" onCancel={e=>{e.preventDefault(); if (!busy) close();}}
    className="m-auto max-h-[90dvh] w-[min(460px,92vw)] overflow-auto rounded-xl border border-slate-700 bg-[#111925] p-5 text-slate-100 backdrop:bg-black/70">
    <form onSubmit={submit} className="grid gap-4">
      <div className="iq-row">
        <h2 id="service-editor">{service ? "Edit service" : "Add service"}</h2>
        <button type="button" disabled={busy} aria-label="Close" onClick={close}><X size={18}/></button>
      </div>
      <label className="grid gap-1">Service name<input name="name" minLength={2} maxLength={255} required defaultValue={service?.name}/></label>
      <label className="grid gap-1">Health check URL<input name="url" maxLength={500} type="url" placeholder="https://example.com/health" defaultValue={service?.health_check_url ?? ""}/></label>
      <p className="iq-muted">Leave the URL blank to keep the service without scheduled checks.</p>
      <label className="grid gap-1">Interval in seconds<input name="interval" type="number" required min={5} max={86400} defaultValue={service?.check_interval_seconds ?? 30}/></label>
      <label className="grid gap-1">Service tier<select name="tier" defaultValue={service?.tier ?? "tier-1"}>
        {["tier-1","tier-2","tier-3"].map(t=><option key={t}>{t}</option>)}
      </select></label>
      <label className="grid gap-1">Description<textarea className="rounded-lg bg-[#0b1019] p-3" name="description" defaultValue={service?.description ?? ""}/></label>
      {error && <p className="iq-error" role="alert">{error}</p>}
      <div className="iq-row">
        <button type="button" className="iq-button" disabled={busy} onClick={close}>Cancel</button>
        <button className="iq-button primary" disabled={busy}>{busy ? "Saving…" : "Save service"}</button>
      </div>
    </form>
  </dialog>;
}
