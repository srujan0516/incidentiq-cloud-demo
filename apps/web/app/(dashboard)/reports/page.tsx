"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowUpRight, Download, FileText, RefreshCw } from "lucide-react";
import { downloadIncidentPostmortem, fetchReportsSummary } from "../../lib/api";
import { dateTime, Severity, StatusLabel, useProject, type Incident } from "../incidents/incident";

type Report = Pick<Incident, "title" | "service_name" | "severity" | "status" | "created_at"> & {
  incident_id: string;
  overlap_group?: string | null;
  acknowledged_at: string | null;
  source_started_at: string | null;
  delivery_counts?: Record<string, number>;
  resolved_at: string | null;
  has_rca: boolean;
  probable_root_cause: string | null;
};

const filters = ["All", "Open", "Resolved"] as const;

function elapsed(start: string | null, end: string | null) {
  if (!start || !end) return "—";
  const seconds = Math.floor((Date.parse(end) - Date.parse(start)) / 1000);
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 60) return seconds + "s";
  if (seconds < 3600) return Math.floor(seconds / 60) + "m " + seconds % 60 + "s";
  return Math.floor(seconds / 3600) + "h " + Math.floor(seconds / 60) % 60 + "m";
}

export default function ReportsPage() {
  const project = useProject();
  if (project === undefined) return null;
  if (!project) return (
    <div className="iq-empty">
      <h1>Choose a project to see reports</h1>
      <Link className="iq-button" href="/projects">Manage projects</Link>
    </div>
  );
  return <Reports key={project} project={project} />;
}

function Reports({ project }: { project: string }) {
  const [grouped, setGrouped] = useState(true);
  const [filter, setFilter] = useState<(typeof filters)[number]>("All");
  const query = useQuery<Report[]>({
    queryKey: ["reports", project],
    queryFn: fetchReportsSummary,
    refetchInterval: 30_000,
    retry: 1,
  });

  const reports = query.data ?? [];
  const resolved = reports.filter((row) => row.status === "resolved").length;
  const counts = { All: reports.length, Open: reports.length - resolved, Resolved: resolved };
  const visible = reports.filter((row) =>
    filter === "All" || (filter === "Resolved") === (row.status === "resolved")
  );
  const stale = query.isError || query.isPaused;
  const groups = new Map<string, Report[]>();
  for (const row of visible) {
    const id = (grouped && row.overlap_group) || row.incident_id;
    const rows = groups.get(id) || [];
    rows.push(row);
    groups.set(id, rows);
  }

  return (
    <div className="iq-view">
      <div className="iq-row">
        <div>
          <h1>Incident reports</h1>
          <p className="iq-muted">Download HTML to read or print, or Markdown to edit and share.</p>
        </div>
        <div className="iq-row">
          {query.data && <span className="iq-muted">Updated · {dateTime(query.dataUpdatedAt, "clock")}</span>}
          <button className="iq-button" onClick={() => query.refetch()} disabled={query.isFetching}>
            <RefreshCw size={15} className={query.isFetching ? "motion-safe:animate-spin" : ""} />
            Refresh
          </button>
        </div>
      </div>

      {stale && <p className="iq-error" role="alert">
        {query.data ? "Updates unavailable. Showing the last saved list." : "Reports unavailable. Check your connection and refresh."}
      </p>}
      {query.isLoading && <div className="iq-empty" role="status">Loading incident reports…</div>}
      {query.data && (
        <section className="iq-panel" aria-label="Recent incident reports">
          <header className="iq-row">
            <div className="flex flex-wrap gap-1" role="group" aria-label="Filter reports by incident status">
              {filters.map((name) => (
                <button key={name} aria-pressed={filter === name} onClick={() => setFilter(name)}
                  className="rounded-md px-2.5 py-2 text-[13px] font-medium text-[#adbed2] hover:bg-[#1b2838] aria-pressed:bg-[#12332f] aria-pressed:text-[#42dfc1]">
                  {name} <span className="ml-1 font-mono text-xs">{counts[name]}</span>
                </button>
              ))}
            </div>
            <label className="flex gap-2 items-center text-sm cursor-pointer">
              <input type="checkbox" checked={grouped} onChange={(event) => setGrouped(event.target.checked)} />
              Group overlapping incidents
            </label>
          </header>
          {visible.length > 0 && <p className="iq-muted px-5 pb-3">
            {reports.length === 50 && "Latest 50 incidents. "}
            {grouped && "Groups share time and opened less than two minutes apart. They may have different causes."}
          </p>}
          {visible.length ? (
            <ul className="divide-y divide-[#243143]">
              {[...groups].map(([id, rows]) => rows.length === 1
                ? <ReportRow key={id} report={rows[0]} />
                : <li key={id}>
                    <details>
                      <summary className="cursor-pointer px-5 py-4 hover:bg-[#15202d]">
                        <strong className="text-sm">{rows.length} overlapping incidents</strong>
                        <span className="iq-muted ml-2">{dateTime(rows[rows.length - 1].created_at, "short")} · {rows.filter(r => r.status !== "resolved").length} open</span>
                        <span className="block pl-5 pt-1 text-sm text-[#aebfd2] [overflow-wrap:anywhere]">
                          {[...new Set(rows.map(r => r.service_name))].join(" · ")}
                        </span>
                      </summary>
                      <ul className="divide-y divide-[#243143] border-l-2 border-[#42dfc1] ml-5">
                        {rows.map(row => <ReportRow report={row} key={row.incident_id} />)}
                      </ul>
                    </details>
                  </li>)}
            </ul>
          ) : (
            <div className="iq-empty">
              <FileText size={24} />
              {reports.length ? (
                <>
                  <p>No {filter.toLowerCase()} incidents in this list.</p>
                  <button className="iq-button" onClick={() => setFilter("All")}>Show all reports</button>
                </>
              ) : (
                <>
                  <p>Reports appear here when this project has incidents.</p>
                  <Link className="iq-button" href="/monitoring">View monitors</Link>
                </>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}

function ReportRow({ report }: { report: Report }) {
  const download = useMutation({
    mutationFn: (format: "html" | "markdown") =>
      downloadIncidentPostmortem(report.incident_id, report.title, format),
    networkMode: "always",
  });
  const cause = report.probable_root_cause?.trim();
  const proposed = report.has_rca && cause && !/insufficient evidence/i.test(cause);

  return (
    <li className="flex flex-wrap items-center gap-4 px-5 py-5">
      <div className="min-w-0 flex-[1_1_420px] space-y-2 [overflow-wrap:anywhere]">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Severity value={report.severity} />
          <StatusLabel value={report.status} />
          <span className="iq-muted">{report.service_name || "Unassigned"}</span>
        </div>
        <Link href={"/incidents/" + report.incident_id} className="block text-[15px] font-semibold hover:text-[#42dfc1]">
          {report.title} <ArrowUpRight size={15} className="inline text-[#97a8bc]" />
        </Link>
        <div className="iq-muted flex flex-wrap gap-x-4 gap-y-1">
          <span>Opened <time dateTime={report.created_at}>{dateTime(report.created_at, "short")}</time></span>
          {report.status === "resolved" && report.resolved_at &&
            <span>Resolved <time dateTime={report.resolved_at}>{dateTime(report.resolved_at, "short")}</time></span>}
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-[#b8c7db]">
          <span>Detection delay {elapsed(report.source_started_at, report.created_at)}</span>
          <span>Time to acknowledge {elapsed(report.created_at, report.acknowledged_at)}</span>
          {report.resolved_at && <span>Open for {elapsed(report.created_at, report.resolved_at)}</span>}
          {Object.entries(report.delivery_counts ?? {}).map(([state, count]) => (
            <span key={state}>Mail · {count} {state.replaceAll("_", " ")}</span>
          ))}
        </div>
        {proposed ? (
          <details className="text-[13px] text-[#b8c7db]">
            <summary className="cursor-pointer text-[#91bdff]">Review proposed cause</summary>
            <p className="mt-2 max-w-prose">{cause}</p>
          </details>
        ) : <p className="iq-muted">{report.has_rca ? "No cause identified." : "No root cause analysis recorded."}</p>}
      </div>
      <div className="space-y-2">
        <div className="flex flex-wrap gap-2">
          {(["html", "markdown"] as const).map((format) => {
            const label = format === "html" ? "HTML" : "Markdown";
            return (
              <button key={format} className="iq-button" aria-label={"Download " + label + " report for " + report.title}
                disabled={download.isPending} onClick={() => download.mutate(format)}>
                <Download size={14} />
                {download.isPending && download.variables === format ? "Preparing…" : label}
              </button>
            );
          })}
        </div>
        {download.isError && <p role="alert" className="text-xs text-[#ff999d]">Download failed. Refresh and try again.</p>}
      </div>
    </li>
  );
}
