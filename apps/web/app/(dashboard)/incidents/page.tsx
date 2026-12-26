"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Inbox, Search, SearchX, X } from "lucide-react";
import { fetchServices, getIncidents } from "../../lib/api";
import {
  dateTime, displayName, duration, Failure, type Incident, incidentCode,
  ProjectPrompt, Refresh, Severity, StatusLabel, useProject,
} from "./incident";
import s from "./incidents.module.css";

const views = { Open: "open", "Needs ack": "triggered", Resolved: "resolved", All: undefined };
type View = keyof typeof views;

function urgency(incident: Incident) {
  if (incident.status === "triggered") return 0;
  if (incident.status === "resolved") return 2;
  return 1;
}

const PAGE_SIZE = 25;
const BATCH_SIZE = 100;

export default function IncidentsPage() {
  return <Suspense fallback={<p>Loading incidents…</p>}><Scope /></Suspense>;
}

function Scope() {
  const service = useSearchParams().get("service") || undefined;
  const projectId = useProject();
  if (projectId === undefined) return null;
  if (!projectId) return <ProjectPrompt />;
  return <Queue key={projectId + service} projectId={projectId} service={service} />;
}

function Queue({ projectId, service }: { projectId: string; service?: string }) {
  const catalog = useQuery<{ id: string; name: string }[]>({
    queryKey: ["service-catalog", projectId],
    queryFn: () => fetchServices(projectId),
    enabled: Boolean(service),
    retry: 1,
  });
  const selected = catalog.data?.find(s => s.id === service);
  const [view, setView] = useState<View>("Open");
  const [text, setText] = useState("");
  const [severity, setSeverity] = useState("");
  const [sort, setSort] = useState("priority");
  const [page, setPage] = useState(0);
  const query = useInfiniteQuery({
    queryKey: ["incidents", projectId, "queue", view, severity, service],
    initialPageParam: 0,
    queryFn: ({ pageParam }): Promise<Incident[]> =>
      getIncidents(views[view], severity || undefined, BATCH_SIZE, pageParam, service),
    getNextPageParam: (batch, _, offset) => batch.length === BATCH_SIZE ? offset + BATCH_SIZE : undefined,
    refetchInterval: 15_000,
    retry: false,
  });

  // A new incident can move the offset boundary between requests.
  const records = query.data?.pages.flat() ?? [];
  const incidents = [...new Map(records.map((row) => [row.id, row])).values()];
  const term = text.toLowerCase().trim();
  const matches = incidents.filter((row) => {
    const fields = [row.title, row.description, row.id, incidentCode(row), row.service_name, row.status, displayName(row.source)];
    return !term || fields.some((field) => field?.toLowerCase().includes(term));
  });
  matches.sort((a, b) => {
    const newer = Date.parse(b.created_at) - Date.parse(a.created_at);
    if (sort === "newest") return newer;
    if (sort === "oldest") return -newer;
    return urgency(a) - urgency(b) || a.severity.localeCompare(b.severity) || newer;
  });
  const lastPage = Math.max(0, Math.ceil(matches.length / PAGE_SIZE) - 1);
  const current = Math.min(page, lastPage);
  const start = current * PAGE_SIZE;
  const filtered = Boolean(term || severity);

  return (
    <div className={s.root}>
      <header className={s.header}>
        <h1>Incidents</h1>
        <Refresh query={query} />
      </header>
      {service && <div className="iq-row">
        <strong>{selected?.name ?? (catalog.isPending ? "Loading service…" : "Service unavailable")}</strong>
        <Link className="iq-button" href="/incidents">All services</Link>
        {selected && <Link className="iq-button" href={`/monitoring?service=${service}`}>View monitor</Link>}
      </div>}

      {query.isError && <Failure message={query.data
        ? "Refresh failed. Showing the last incident list."
        : "Could not load incidents for this project."} retry={() => query.refetch()} />}
      {query.isPaused && <Failure message="Connection unavailable. Updates are paused." />}

      <section className={s.panel} aria-label="Incident queue">
        <div className={s.tabs} aria-label="Incident views">
          {(Object.keys(views) as View[]).map((name) => (
            <button key={name} aria-pressed={view === name} onClick={() => { setView(name); setPage(0); }}>
              {name}
              {query.data && name === view && <span className={s.count} data-alert={name === "Needs ack" && incidents.length > 0}>
                {incidents.length}{query.hasNextPage && "+"}
              </span>}
            </button>
          ))}
        </div>

        <div className={s.filters}>
          <label className={s.search}>
            <Search size={16} />
            <input type="search" aria-label="Search incidents" placeholder="Search by title, ID, service or status"
              value={text} onChange={(e) => { setText(e.target.value); setPage(0); }} />
          </label>
          <select aria-label="Severity" value={severity} onChange={(e) => { setSeverity(e.target.value); setPage(0); }}>
            <option value="">All severities</option>
            <option value="P1">P1 · Critical</option>
            <option value="P2">P2 · Major</option>
            <option value="P3">P3 · Moderate</option>
            <option value="P4">P4 · Minor</option>
          </select>
          <select aria-label="Sort incidents" value={sort} onChange={(e) => { setSort(e.target.value); setPage(0); }}>
            <option value="priority">Priority first</option>
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
          </select>
        </div>

        {query.hasNextPage && <div className={s.footer}>
          <span>Search and sort cover the latest {incidents.length} loaded incidents.</span>
          <button className={s.button} disabled={query.isFetching} onClick={() => query.fetchNextPage()}>
            {query.isFetchingNextPage ? "Loading…" : "Load older incidents"}
          </button>
        </div>}
        {query.isLoading && <p className={s.empty} role="status">Loading incidents…</p>}
        {query.data && (matches.length === 0 ? (
          <div className={s.empty} role="status">
            {filtered ? <SearchX size={27} /> : <Inbox size={27} />}
            <h2>{filtered ? "No matching incidents" : {
              Open: "No open incidents", "Needs ack": "No incidents need acknowledgement",
              Resolved: "No resolved incidents", All: "No incidents recorded",
            }[view]}</h2>
            {filtered ? <button className={s.button} onClick={() => { setText(""); setSeverity(""); setPage(0); }}>
              <X size={15} /> Clear filters
            </button> : view !== "All" ? <button className={s.button} onClick={() => { setView("All"); setPage(0); }}>
              View all incidents
            </button> : <Link href="/monitoring" className={s.button}>View monitors</Link>}
          </div>
        ) : (
          <>
            <div className={s.columns} aria-hidden="true">
              <span>Severity</span><span>Incident</span><span>Service</span><span>Status</span><span>Opened</span>
            </div>
            <ul>
              {matches.slice(start, start + PAGE_SIZE).map((incident) => (
                <li key={incident.id}>
                  <Link href={"/incidents/" + incident.id} prefetch={false} className={s.row}>
                    <Severity value={incident.severity} />
                    <span className={s.subject}>
                      <strong>{incident.title}</strong>
                      <span className={s.meta}>
                        <code>{incidentCode(incident)}</code>
                        <span>{displayName(incident.source)}</span>
                      </span>
                    </span>
                    <span className={s.service}>{incident.service_name || "Unassigned"}</span>
                    <StatusLabel value={incident.status} />
                    <time className={s.opened} dateTime={incident.created_at} title={dateTime(incident.created_at)}>
                      {incident.status !== "resolved" && <b>{duration(incident.created_at, query.dataUpdatedAt)}</b>}
                      {dateTime(incident.created_at, "short")}
                    </time>
                    <ChevronRight size={16} className={s.chevron} />
                  </Link>
                </li>
              ))}
            </ul>
            <footer className={s.footer}>
              <span>{start + 1}–{Math.min(matches.length, start + PAGE_SIZE)} of {matches.length} incidents</span>
              {lastPage > 0 && <div className={s.actions}>
                <button className={s.button} disabled={!current} onClick={() => setPage(current - 1)} aria-label="Previous page">
                  <ChevronLeft size={16} />
                </button>
                <button className={s.button} disabled={current === lastPage} onClick={() => setPage(current + 1)} aria-label="Next page">
                  <ChevronRight size={16} />
                </button>
              </div>}
            </footer>
          </>
        ))}
      </section>
    </div>
  );
}
