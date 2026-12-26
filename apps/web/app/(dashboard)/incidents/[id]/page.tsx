"use client";

import { use, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Check, CheckCheck, Clock3, Copy, FileDown, History, Search } from "lucide-react";
import { downloadIncidentPostmortem, getIncident, updateIncidentStatus } from "../../../lib/api";
import {
  dateTime, displayName, duration, Failure, incidentCode, type IncidentDetail,
  ProjectPrompt, Refresh, Severity, type Status, StatusLabel, useProject,
} from "../incident";
import { Investigation } from "./investigation";
import s from "../incidents.module.css";

export default function IncidentDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const projectId = useProject();
  if (projectId === undefined) return null;
  if (!projectId) return <ProjectPrompt />;
  return <IncidentWorkspace key={projectId + id} projectId={projectId} id={id} />;
}

function IncidentWorkspace({ id, projectId }: { id: string; projectId: string }) {
  const query = useQuery<IncidentDetail>({
    queryKey: ["incident", projectId, id],
    queryFn: () => getIncident(id),
    refetchInterval: 15_000,
    retry: false,
  });
  const copy = useMutation({ mutationFn: (value: string) => navigator.clipboard.writeText(value) });
  const [tab, setTab] = useState("Timeline");
  const item = query.data;
  const stale = query.isError || query.isPaused;

  return (
    <div className={s.root}>
      <div className={s.header}>
        <Link href="/incidents" className={s.back}><ArrowLeft size={15} /> Incidents</Link>
        <Refresh query={query} />
      </div>
      {query.isLoading && <p role="status" className={s.empty}>Loading incident…</p>}
      {stale && <Failure message={item
        ? "Updates unavailable. Refresh this incident before changing its status."
        : "Could not load this incident in the selected project."} retry={() => query.refetch()} />}
      {item && item.project_id !== projectId && <Failure message="This incident belongs to another project. Select its project or return to the incident queue." />}
      {item && item.project_id === projectId && <>
        <header className={s.summary}>
          <div className={s.actions}>
            <Severity value={item.severity} />
            <StatusLabel value={item.status} />
            <button className={s.copy} onClick={() => copy.mutate(incidentCode(item))} title="Copy incident ID">
              <code>{incidentCode(item)}</code>{copy.isSuccess ? <Check size={13} /> : <Copy size={13} />}
            </button>
            {copy.isError && <small>Select the ID to copy it manually.</small>}
          </div>
          <h1>{item.title}</h1>
          {item.description && <p className={s.description}>{item.description}</p>}
          {item.status !== "resolved" && <ResponseActions key={item.status} item={item} disabled={stale} />}
        </header>

        <div className={s.workspace}>
          <section className={s.panel} aria-label="Investigation">
            <div className={s.tabs} aria-label="Investigation sections">
              {["Timeline", "Evidence", "Changes", "AI analysis", "History"].map((name) => (
                <button key={name} aria-pressed={name === tab} onClick={() => setTab(name)}>
                  {name}{name === "Timeline" && <span className={s.count}>{item.events.length}</span>}
                </button>
              ))}
            </div>
            {tab === "Timeline" && <Timeline events={item.events} />}
            <Investigation tab={tab} item={item} disabled={stale} />
          </section>
          <RecordPanel item={item} asOf={query.dataUpdatedAt} />
        </div>
      </>}
    </div>
  );
}

function ResponseActions({ item, disabled }: { item: IncidentDetail; disabled: boolean }) {
  const client = useQueryClient();
  const [action, setAction] = useState<"mitigated" | "resolved" | null>(null);
  const [note, setNote] = useState("");
  const mutation = useMutation({
    mutationFn: ({ status, notes }: { status: Status; notes?: string }) => updateIncidentStatus(item.id, status, notes),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["incident", item.project_id, item.id], exact: true }),
        client.invalidateQueries({ queryKey: ["incidents", item.project_id] }),
      ]);
    },
  });
  const busy = disabled || mutation.isPending || mutation.isPaused;
  const resolving = action === "resolved";

  return <div className={s.response}>
    {action ? (
      <form className={s.form} onSubmit={(event) => {
        event.preventDefault();
        if (note.trim()) mutation.mutate({ status: action, notes: note.trim() });
      }}>
        <label>
          {resolving ? "What confirmed recovery?" : "What did you do to reduce the impact?"}
          <textarea autoFocus required rows={3} value={note} onChange={(event) => setNote(event.target.value)}
            placeholder={resolving ? "Record the checks you ran and their results." : "Record the change and any remaining impact."} />
        </label>
        {resolving && <p>Closing records your decision and may send a resolution alert. Check the service independently before continuing.</p>}
        <div className={s.actions}>
          <button type="submit" className={s.primary} disabled={busy || !note.trim()}>
            {resolving ? "Confirm resolution" : "Save mitigation"}
          </button>
          <button type="button" className={s.button} disabled={mutation.isPending} onClick={() => {
            setAction(null); setNote(""); mutation.reset();
          }}>Cancel</button>
        </div>
      </form>
    ) : (
      <div className={s.actions}>
        {item.status === "triggered" && <button className={s.primary} disabled={busy}
          onClick={() => mutation.mutate({ status: "acknowledged" })}>
          <Check size={16} /> Acknowledge
        </button>}
        {item.status === "acknowledged" && <button className={s.primary} disabled={busy}
          onClick={() => mutation.mutate({ status: "investigating" })}>
          <Search size={15} /> Start investigation
        </button>}
        {item.status === "investigating" && <button className={s.primary} disabled={busy}
          onClick={() => setAction("mitigated")}>Record mitigation</button>}
        <button className={item.status === "mitigated" ? s.primary : s.button} disabled={busy}
          onClick={() => setAction("resolved")}>
          <CheckCheck size={16} /> Resolve incident
        </button>
      </div>
    )}
    {mutation.isPending && <p role="status">Updating incident…</p>}
    {mutation.isError && <Failure message={mutation.error.message || "Could not update incident status."} />}
  </div>;
}

function Timeline({ events }: { events: IncidentDetail["events"] }) {
  if (!events.length) return <div className={s.empty}><History size={22} />No timeline events recorded.</div>;
  const sorted = [...events].sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));
  return <ol className={s.timeline}>
    {sorted.map((event) => <li key={event.id} data-kind={event.event_type}>
      <div className={s.meta}>
        <time dateTime={event.timestamp} title={dateTime(event.timestamp)}>{dateTime(event.timestamp, "short")}</time>
        <span>{displayName(event.source)}</span>
      </div>
      <h3>{event.title}</h3>
      {event.description && <p className={s.description}>{event.description}</p>}
    </li>)}
  </ol>;
}

function RecordPanel({ item, asOf }: { item: IncidentDetail; asOf: number }) {
  const download = useMutation({
    mutationFn: (format: "markdown" | "html") => downloadIncidentPostmortem(item.id, item.title, format),
  });
  const finished = item.resolved_at ? Date.parse(item.resolved_at) : asOf;
  return <aside className={s.panel}>
    <div className={s.panelHeader}><Clock3 size={15} /><h2>Incident details</h2></div>
    <dl className={s.facts}>
            <div><dt>Service</dt><dd>{item.service_id ? <Link className={s.back} href={"/monitoring?service=" + item.service_id}>{item.service_name || "View monitor"} ↗</Link> : item.service_name || "Unassigned"}</dd></div>
      <div><dt>Source</dt><dd>{displayName(item.source)}</dd></div>
      <div><dt>Opened</dt><dd>{dateTime(item.created_at)}</dd></div>
      <div><dt>Acknowledged</dt><dd>{item.acknowledged_at ? dateTime(item.acknowledged_at) : "Not recorded"}</dd></div>
      {item.resolved_at && <div><dt>Resolved</dt><dd>{dateTime(item.resolved_at)}</dd></div>}
      <div><dt>{item.status === "resolved" ? "Duration" : "Open for"}</dt>
        <dd>{item.status === "resolved" && !item.resolved_at ? "Unknown" : duration(item.created_at, finished)}</dd></div>
    </dl>
    <div className={s.exports}>
      <h3>Download postmortem</h3>
      <div className={s.actions}>
        <button disabled={download.isPending} className={s.button} onClick={() => download.mutate("markdown")}>
          <FileDown size={14} /> Markdown
        </button>
        <button disabled={download.isPending} className={s.button} onClick={() => download.mutate("html")}>
          <FileDown size={14} /> HTML
        </button>
      </div>
      {download.isError && <Failure message="Download failed. Retry the export." />}
    </div>
  </aside>;
}
