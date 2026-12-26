"use client";

import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ProjectLinks } from "./ProjectInventory";
import Pagination, { PAGE_SIZE } from "./Pagination";
import ScheduleCoverage from "./monitoring/ScheduleCoverage";
import { colors, monitorLabel } from "./monitorStatus";
import { Activity, CircleAlert, Clock, Gauge, Pause, Play } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { FirstSteps, NewMonitor } from "./Setup";
import {
  RefreshCw,
  ArrowUpRight,
  TriangleAlert,
  Radar,
  Check,
  ChevronRight,
  Clock3,
} from "lucide-react";
import {
  fetchMonitoredServices,
  getActiveProjectId,
  getIncidents,
  getDeliveryHistory,
  probeService,
  updateMonitoringConfig,
  updateService,
  getServiceHealthHistory,
} from "../lib/api";

type Sample = {
  checked_at: string;
  is_healthy: boolean;
  latency_ms: number;
  status_code: number | null;
  error_message: string | null;
};
type Monitor = {
  service_id: string;
  name: string;
  status: string;
  check_interval_seconds: number;
  trend: Sample[];
  last_checked_at: string | null;
  latest_latency_ms: number | null;
  latest_status_code: number | null;
  next_check_at: string | null;
  config_updated_at: string;
  uptime_percentage: number | null;
  checks_24h: number;
  failures_24h: number;
  p95_latency_ms_24h: number | null;
  coverage_percentage: number | null;
  health_check_url: string | null;
};
type Incident = {
  service_id: string | null;
  id: string;
  title: string;
  severity: string;
  incident_code: string;
  status: string;
  created_at: string;
};
type Delivery = {
  incident_id: string | null;
  id: string;
  state: string;
  event_type: string;
  attempts: number;
  updated_at: string;
};
const time = (s: string | null) =>
  s ? new Date(s).toLocaleString() : "No sample";
const pct = (n: number | null) => (n == null ? "—" : n.toFixed(2) + "%");

export default function Overview({
  monitoring = false,
}: {
  monitoring?: boolean;
}) {
  return monitoring ? <MonitorRoute /> : <OverviewContent monitoring={false} />;
}

function MonitorRoute() {
  const params = useSearchParams();
  return <OverviewContent monitoring routeService={params.get("service") ?? ""} />;
}

function OverviewContent({monitoring, routeService = ""}: {monitoring: boolean; routeService?: string}) {
  const project = getActiveProjectId() || "";
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [state, setState] = useState("");
  const client = useQueryClient();
  const [expanded, select] = useState("");
  const selected = monitoring ? routeService : expanded;
  const [details, showDetails] = useState(false);
  const [paused, pause] = useState(false);
  const opts = { refetchInterval: paused ? (false as const) : 15000, retry: 1,
    refetchOnWindowFocus: !paused, refetchOnReconnect: !paused };
  const services = useQuery<Monitor[]>({
    queryKey: ["monitors", project],
    queryFn: () => fetchMonitoredServices(project),
    ...opts,
  });
  const incidents = useQuery<Incident[]>({
    queryKey: ["open", project],
    queryFn: async () => {
      const all: Incident[] = [];
      while (true) {
        if (getActiveProjectId() !== project) throw new Error("Project changed");
        const page: Incident[] = await getIncidents("open", undefined, 250, all.length);
        all.push(...page);
        if (page.length < 250) return all;
      }
    },
    ...opts,
  });
  const mail = useQuery<Delivery[]>({
    enabled: !monitoring,
    queryKey: ["delivery", project],
    queryFn: getDeliveryHistory,
    ...opts,
  });
  const monitors = services.data ?? [];
  const missing = monitors.filter((m) =>
    ["STALE", "UNKNOWN", "NOT_CONFIGURED"].includes(m.status),
  );
  const affected = monitors.filter((m) =>
    ["DOWN", "DEGRADED"].includes(m.status),
  );
  const samples = monitors.reduce((n, m) => n + m.checks_24h, 0);
  const failures = monitors.reduce((n, m) => n + m.failures_24h, 0);
  const gaps = monitors.filter(m => m.coverage_percentage != null && m.coverage_percentage < 95);
  const latency = monitors.filter(m => m.status === "HEALTHY" || m.status === "DEGRADED")
    .flatMap(m => m.latest_latency_ms === null ? [] : [m.latest_latency_ms]);
  const slowest = latency.length ? Math.max(...latency) : null;
  const active = monitors.find((m) => m.service_id === selected);
  const rows = monitors.filter(
    (m) =>
      (m.name + " " + (m.health_check_url ?? "")).toLowerCase().includes(filter.trim().toLowerCase()) &&
      (!state || m.status === state),
  );
  const start = Math.min(offset, Math.floor(Math.max(0, rows.length - 1) / PAGE_SIZE) * PAGE_SIZE);
  const visible = rows.slice(start, start + PAGE_SIZE);
  const refresh = () => {
    services.refetch();
    incidents.refetch();
    if (!monitoring) mail.refetch();
    if (selected) void client.invalidateQueries({ queryKey: ["history", project, selected] });
  };
  const label = services.isError
    ? "Update failed"
    : services.isPending
      ? "Loading"
      : new Date(services.dataUpdatedAt).toLocaleTimeString();
  const healthy = monitors.filter((m) => m.status === "HEALTHY").length;
  const open = incidents.data?.length ?? 0;
  const waiting = monitors.filter((m) => m.status === "UNKNOWN").length;
  const firstIncident = incidents.isSuccess
    ? incidents.data.find((i) => i.severity === "P1") || incidents.data[0]
    : undefined;
  if (
    services.isSuccess &&
    !monitors.length &&
    incidents.isSuccess &&
    incidents.data.length === 0
  )
    return <div className="iq-view"><ProjectLinks project={project} /><FirstSteps project={project} done={refresh} /></div>;
  const fresh = services.isSuccess && incidents.isSuccess && !paused;
  const clear =
    fresh && healthy === monitors.length && monitors.length > 0 && open === 0;
  const headline = !fresh
    ? paused
      ? "Updates paused"
      : services.isError || incidents.isError
        ? "Status unavailable"
        : "Checking your services…"
    : affected.length
      ? affected.length === 1
        ? affected[0].name +
          (affected[0].status === "DOWN" ? " is down" : " is slow")
        : affected.length + " services need attention"
      : open
        ? open === 1
          ? "One incident remains open"
          : open + " incidents remain open"
        : clear
          ? gaps.length ? "Latest checks passed with gaps in coverage" : "All monitored services are healthy"
          : waiting === monitors.length && waiting > 0
            ? "Waiting for the first check"
            : "Some checks are inactive";
  const GuideIcon = clear && !gaps.length
    ? Check
    : fresh && (affected.length || open)
      ? TriangleAlert
      : Radar;
  const color = clear && !gaps.length
    ? colors.HEALTHY
    : !fresh
      ? "#a1b8d5"
      : affected.some((m) => m.status === "DOWN")
        ? colors.DOWN
        : colors.DEGRADED;
  function inspect(id: string) {
    const next = selected === id ? "" : id;
    if (!monitoring) select(next);
    if (monitoring) window.history.replaceState(null, "", next ? "/monitoring?service=" + encodeURIComponent(next) : "/monitoring");
    if (next)
      requestAnimationFrame(() =>
        document
          .getElementById("monitor-details")
          ?.scrollIntoView({ block: "nearest" }),
      );
  }
  return (
    <div className="iq-view">
      <div className="iq-row">
        <div>
          <h1>{monitoring ? "Monitors" : "Overview"}</h1>
          <span className="iq-muted iq-updated">{paused ? "Snapshot" : "Updated"} · {label}{!paused && services.isSuccess && " · Every 15s"}</span>
        </div>
        <div className="iq-row">
          <button className="iq-button" onClick={() => { if (paused) refresh(); pause(!paused); }}>
            {paused ? <Play size={14} /> : <Pause size={14} />}
            {paused ? "Resume updates" : "Pause updates"}
          </button>
          <button aria-label="Refresh" className="iq-button" onClick={refresh}>
            <RefreshCw size={16} className={services.isFetching ? "animate-spin" : ""} />
          </button>
          <NewMonitor project={project} done={refresh} />
        </div>
      </div>
      {services.isError && (
        <div role="alert" className="iq-error">
          Monitor data unavailable. Current service health is unknown.
        </div>
      )}
      {paused && (
        <div className="iq-notice">
          Automatic refresh paused. All readings are a snapshot.
        </div>
      )}
      {!monitoring && (
        <section
          className="iq-summary"
          style={{ "--tone": color } as React.CSSProperties}
        >
          <div className="iq-dial" aria-hidden="true">
            <svg viewBox="0 0 100 100">
              <circle
                cx="50"
                cy="50"
                r="44"
                pathLength="100"
                stroke="#243343"
              />
              <circle
                cx="50"
                cy="50"
                r="44"
                pathLength="100"
                stroke="var(--tone)"
                strokeDasharray={
                  fresh && monitors.length
                    ? (healthy * 100) / monitors.length + " 100"
                    : "0 100"
                }
              />
            </svg>
            <GuideIcon size={32} />
          </div>
          <div className="iq-outcome">
            <h2>{headline}</h2>
            <p>
              {!fresh
                ? "Refresh to see the latest checks and incidents."
                : healthy +
                  " of " +
                  monitors.length +
                  " healthy · " +
                  open +
                  " open incident" +
                  (open === 1 ? "" : "s")}
            </p>
            {firstIncident && fresh ? (
              <Link href={"/incidents/" + firstIncident.id}>
                Review incident <ArrowUpRight size={15} />
              </Link>
            ) : (
              <Link href="/monitoring">
                View monitors <ChevronRight size={15} />
              </Link>
            )}
          </div>
          <div className="iq-ratio">
            <small>Successful checks · 24h</small>
            <strong>
              {services.isSuccess && samples
                ? pct(100 * (1 - failures / samples))
                : "—"}
            </strong>
            <span>
              {services.isSuccess
                ? samples.toLocaleString() + " scheduled checks"
                : "No current data"}
            </span>
          </div>
        </section>
      )}
      {services.isSuccess && <div className="iq-readings" aria-label="Project readings">
        <div><span><Activity/> Healthy now</span><strong>{healthy} <small>/ {monitors.length}</small></strong>
          <span>{affected.length} down or slow · {monitors.length - healthy - affected.length} inactive or waiting</span></div>
        <div><span><CircleAlert/> Failed checks · 24h</span>
          <strong>{samples ? failures.toLocaleString() : "—"}</strong><span>{samples.toLocaleString()} scheduled results</span></div>
        <div><span><Gauge/> Slowest response</span><strong>{slowest == null ? "—" : Math.round(slowest) + " ms"}</strong>
          <span>Latest successful responses</span></div>
        <div><span><Clock/> Coverage below 95%</span><strong className={gaps.length ? "iq-warn" : ""}>{monitors.some(m => m.coverage_percentage != null) ? gaps.length : "—"}</strong>
          <span>Monitors · last 24 hours</span></div>
      </div>}
      {services.isSuccess && gaps.length > 0 && <div className="iq-notice">
        <Clock3 size={17}/><span>Some scheduled checks are missing. Success rates include only completed checks. Open a monitor for its coverage.</span>
      </div>}
      {services.isSuccess && missing.length > 0 && (
        <div className="iq-notice" role="status">
          <Clock3 size={17} />
          <span>
            {waiting === missing.length
              ? "Waiting for scheduled checks. This page refreshes every 15 seconds when updates are on."
              : missing.length +
                " without a current result. Select a monitor to check its address and recent history."}
          </span>
        </div>
      )}
      {incidents.isError && <p className="iq-error" role="alert">Open incidents unavailable. Refresh to retry.</p>}
      {selected && !active && services.isSuccess && <div role="status" className="iq-notice">This monitor is unavailable in the selected project. <button onClick={() => inspect("")}>Dismiss</button></div>}
      {active && services.isSuccess && (
        <MonitorDetails
          key={active.service_id}
          item={active}
          project={project}
          pausedUpdates={paused}
          incident={incidents.isSuccess ? incidents.data.find(i => i.service_id === active.service_id) : undefined}
          close={() => inspect("")}
          refresh={refresh}
        />
      )}
      <section className="iq-panel" id="monitor-list">
        <header className="iq-row">
          <h2>{monitoring ? "Scheduled checks" : "Your monitors"} <span className="iq-count">{services.isSuccess && rows.length}</span></h2>
          <div className="iq-row">
            <input
              aria-label="Search services"
              placeholder="Search name or URL"
              value={filter}
              onChange={(e) => {setFilter(e.target.value); setOffset(0);}}
            />
            <select
              aria-label="Filter status"
              value={state}
              onChange={(e) => {setState(e.target.value); setOffset(0);}}
            >
              <option value="">All statuses</option>
              {[
                "HEALTHY",
                "DOWN",
                "DEGRADED",
                "UNKNOWN",
                "STALE",
                "PAUSED",
                "NOT_CONFIGURED",
              ].map((s) => (
                <option key={s} value={s}>
                  {monitorLabel(s)}
                </option>
              ))}
            </select>
            <button
              className="iq-button"
              aria-pressed={details}
              onClick={() => showDetails(!details)}
            >
              {details ? "Simple view" : "Detailed view"}
            </button>
          </div>
        </header>
        {!services.isSuccess ? (
          <div className="iq-empty">{label}</div>
        ) : !rows.length ? (
          <div className="iq-empty">
            {monitors.length
              ? "No matching services"
              : "Add your first service to begin collecting checks."}
            {!!monitors.length && <button className="iq-button" onClick={() => {setState(""); setFilter("");}}>Clear filters</button>}
          </div>
        ) : !details ? (
          <div>
            {visible.map((m) => (
              <button
                key={m.service_id}
                type="button"
                className="iq-monitor"
                aria-expanded={m.service_id === selected}
                onClick={() => inspect(m.service_id)}
              >
                <span className="iq-site">
                  <i style={{ background: colors[m.status] || "#8fa2bd" }} />
                  <span>{m.name}<small className="iq-muted">{m.health_check_url?.split(/[?#]/)[0] || "No endpoint configured"}</small></span>
                </span>
                <span
                  className="iq-chip"
                  style={{ color: colors[m.status] || "#b1c4dc" }}
                >
                  {monitorLabel(m.status)}
                </span>
                <span className="iq-latency">{m.latest_latency_ms == null ? "—" : Math.round(m.latest_latency_ms) + " ms"}
                  <small className="iq-muted">{m.latest_status_code ? "HTTP " + m.latest_status_code : m.last_checked_at ? "No response" : "Waiting"}</small>
                </span>
                <span className="iq-ticks" aria-label="Scheduled check history">
                  {m.trend.length
                    ? m.trend.map((t, i) => (
                        <i
                          key={i}
                          title={
                            time(t.checked_at) + " · " + (t.status_code ?? "No response") + " · " + t.latency_ms + " ms"
                          }
                          style={{
                            background: !t.is_healthy
                              ? colors.DOWN
                              : t.latency_ms >= 2000
                                ? colors.DEGRADED
                                : colors.HEALTHY,
                          }}
                        />
                      ))
                    : "No checks yet"}
                </span>
                <span className="iq-latest">
                  {m.last_checked_at ? (
                    <>
                      <small>Last check · {m.check_interval_seconds}s</small>
                      {new Date(m.last_checked_at).toLocaleTimeString()}
                    </>
                  ) : (
                    "—"
                  )}
                </span>
                <ChevronRight size={17} />
              </button>
            ))}
          </div>
        ) : (
          <div className="iq-scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Service",
                    "Status",
                    "Latest checks",
                    "Success · 24h",
                    "Coverage",
                    "p95 · 24h",
                    "Last check",
                  ].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {visible.map((m) => (
                  <tr key={m.service_id}>
                    <td>
                      <button
                        aria-expanded={selected === m.service_id}
                        onClick={() => inspect(m.service_id)}
                      >
                        {m.name} ↗
                      </button>
                      <span className="iq-muted">
                        Every {m.check_interval_seconds}s
                      </span>
                    </td>
                    <td>
                      <span className="iq-chip" style={{ color: colors[m.status] ?? "#b1c4dc" }}>{monitorLabel(m.status)}</span>
                    </td>
                    <td>
                      <div
                        className="iq-bars"
                        aria-label="Recent scheduled checks"
                      >
                        {m.trend.length === 0
                          ? "—"
                          : m.trend.map((t, i) => (
                              <i
                                key={i}
                                title={
                                  time(t.checked_at) +
                                  " · " +
                                  t.latency_ms +
                                  " ms · " +
                                  (t.status_code ?? "No response")
                                }
                                style={{
                                  height:
                                    8 +
                                    (20 * t.latency_ms) /
                                      Math.max(
                                        1,
                                        ...m.trend.map((s) => s.latency_ms),
                                      ),
                                  background: !t.is_healthy
                                    ? colors.DOWN
                                    : t.latency_ms >= 2000
                                      ? colors.DEGRADED
                                      : colors.HEALTHY,
                                }}
                              />
                            ))}
                      </div>
                    </td>
                    <td>{pct(m.uptime_percentage)}</td>
                    <td>{pct(m.coverage_percentage)}</td>
                    <td>
                      {m.p95_latency_ms_24h == null
                        ? "—"
                        : Math.round(m.p95_latency_ms_24h) + " ms"}
                    </td>
                    <td>{time(m.last_checked_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {services.isSuccess && <Pagination label="Monitor pages" total={rows.length} offset={start}
          change={next => {setOffset(next); document.getElementById("monitor-list")?.scrollIntoView({block:"start"});}} />}
        {details && (
          <footer className="iq-legend">
            Bar height compares response times for each service. Coverage shows
            how many scheduled checks ran. The p95 is the response time that 95%
            of recorded checks met or beat.
          </footer>
        )}
        {!details && rows.length > 0 && <footer className="iq-legend iq-key">
          <span>Last 20 scheduled checks</span><span>● Passed</span><span>● Slow (2s+)</span><span>● Failed</span>
        </footer>}
      </section>
      {!monitoring && (
        <>
          <div className="iq-bottom">
            <section className="iq-panel">
              <header className="iq-row">
                <h2>Open incidents</h2>
                <Link href="/incidents">View all ↗</Link>
              </header>
              {incidents.isSuccess && incidents.data.length ? (
                incidents.data.slice(0, 5).map((i) => (
                  <Link
                    className="iq-tr"
                    href={"/incidents/" + i.id}
                    key={i.id}
                  >
                    <b
                      style={{
                        color:
                          i.severity === "P1" ? colors.DOWN : colors.DEGRADED,
                      }}
                    >
                      {i.severity}
                    </b>
                    <span>
                      {i.title}
                      <small className="iq-muted">
                        {i.incident_code} · {time(i.created_at)}
                      </small>
                    </span>
                    {i.status}
                    <ArrowUpRight size={16} />
                  </Link>
                ))
              ) : (
                <div className="iq-empty">
                  {incidents.isError
                    ? "Incident data unavailable"
                    : incidents.isPending
                      ? "Loading incidents…"
                      : "No open incidents recorded"}
                </div>
              )}
            </section>
            <section className="iq-panel">
              <header className="iq-row">
                <h2>Notification history</h2>
                <Link href="/settings">Settings ↗</Link>
              </header>
              {mail.isSuccess && mail.data.length ? (
                mail.data.slice(0, 5).map((d) => (
                  <Link className="iq-tr" key={d.id} href={d.incident_id ? "/incidents/" + d.incident_id : "/settings"}>
                    <span>
                      {({ p1_incident: "P1 · Critical incident", p2_incident: "P2 · Major incident", incident_recovered: "Service recovered" } as Record<string, string>)[d.event_type] ?? d.event_type.replaceAll("_", " ")}
                      <small className="iq-muted">
                        {time(d.updated_at)} · {d.attempts} {d.attempts === 1 ? "attempt" : "attempts"}
                      </small>
                    </span>
                    {d.state.replaceAll("_", " ")}
                  </Link>
                ))
              ) : (
                <div className="iq-empty">
                  {mail.isError
                    ? "Delivery history unavailable"
                    : mail.isPending
                      ? "Loading…"
                      : "No notification attempts recorded"}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}

type HistoryRow = Sample & { id: string; source: string };
function MonitorDetails({
  item,
  project,
  incident,
  pausedUpdates,
  close,
  refresh,
}: {
  item: Monitor;
  project: string;
  incident?: Incident;
  pausedUpdates: boolean;
  close: () => void;
  refresh: () => void;
}) {
  const [message, setMessage] = useState("");
  const [pending, busy] = useState(false);
  const history = useQuery<HistoryRow[]>({
    queryKey: ["history", project, item.service_id, item.config_updated_at],
    queryFn: () => getServiceHealthHistory(item.service_id, 20, true),
    refetchInterval: pausedUpdates ? false : 15000,
    refetchOnWindowFocus: !pausedUpdates,
    refetchOnReconnect: !pausedUpdates,
  });
  async function perform(action: () => Promise<string>) {
    busy(true);
    setMessage("");
    try {
      setMessage(await action());
      refresh();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Action failed");
    } finally {
      busy(false);
    }
  }
  const save = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const url = String(data.get("url")).trim();
    perform(async () => {
      await updateMonitoringConfig(item.service_id, {
        health_check_url: url || null,
        check_interval_seconds: Number(data.get("interval")),
      });
      return url
        ? "Configuration saved. New scheduled readings will appear here."
        : "Endpoint removed. Scheduled checks are off.";
    });
  };
  const paused = item.status === "PAUSED";
  return (
    <section className="iq-panel" id="monitor-details">
      <header className="iq-row">
        <h2>{item.name}</h2>
        <div className="iq-row">
          <button
            className="iq-button"
            disabled={pending || !item.health_check_url}
            onClick={() =>
              perform(async () => {
                const result: Sample = await probeService(item.service_id);
                return (
                  "Manual check · " +
                  (result.error_message ||
                    "HTTP " +
                      result.status_code +
                      " · " +
                      result.latency_ms +
                      " ms")
                );
              })
            }
          >
            Check now
          </button>
          <button
            className="iq-button"
            disabled={pending}
            onClick={() =>
              perform(async () => {
                await updateService(item.service_id, { is_active: paused });
                return paused ? "Scheduling resumed" : "Scheduling paused";
              })
            }
          >
            {paused ? "Resume" : "Pause"} checks
          </button>
          <button onClick={close}>Close</button>
        </div>
      </header>
      <div className="iq-readings iq-detail-metrics">
        <div><span>Success · 24h</span><strong>{pct(item.uptime_percentage)}</strong></div>
        <div><span>Coverage · 24h</span><strong>{pct(item.coverage_percentage)}</strong></div>
        <div><span>p95 response · 24h</span><strong>{item.p95_latency_ms_24h == null ? "—" : Math.round(item.p95_latency_ms_24h) + " ms"}</strong></div>
        <div><span>Next scheduled check</span><strong>{item.next_check_at ? new Date(item.next_check_at).toLocaleTimeString() : "—"}</strong></div>
      </div>
      {incident && <Link className="iq-tr" href={"/incidents/" + incident.id}>{incident.severity} · {incident.title} ↗</Link>}
      <nav className="iq-row" aria-label="Service investigation">
        <Link className="iq-button" href={`/logs?service=${item.service_id}`}>Logs</Link>
        <Link className="iq-button" href={`/feedback?service=${item.service_id}`}>Feedback</Link>
        <Link className="iq-button" href={`/incidents?service=${item.service_id}`}>Incidents</Link>
      </nav>
      {!paused && item.health_check_url && <ScheduleCoverage
        project={project} service={item.service_id} revision={item.config_updated_at} paused={pausedUpdates}
      />}
      <form key={item.config_updated_at} className="iq-config" onSubmit={save}>
        <label>
          Website or API address
          <input
            name="url"
            type="url"
            maxLength={500}
            placeholder="https://example.com/health"
            defaultValue={item.health_check_url ?? ""}
          />
        </label>
        <label>
          Interval in seconds
          <input
            type="number"
            name="interval"
            min={5}
            max={86400}
            required
            defaultValue={item.check_interval_seconds}
          />
        </label>
        <button disabled={pending} className="iq-button primary">
          Save
        </button>
      </form>
      <p className="iq-legend">
        An empty endpoint disables scheduled checks. Editing the service starts
        a new measurement window. Only the current configuration appears here. Manual checks do not affect uptime.
      </p>
      {message && (
        <p role="status" className="iq-tr">
          {message}
        </p>
      )}
      <div className="iq-scroll">
        <table aria-label="Current configuration history">
          <thead>
            <tr>
              <th>Checked</th>
              <th>Source</th>
              <th>Result</th>
              <th>Latency</th>
            </tr>
          </thead>
          <tbody>
            {history.isSuccess &&
              history.data.map((t) => (
                <tr key={t.id}>
                  <td>{time(t.checked_at)}</td>
                  <td>{t.source}</td>
                  <td style={{color:t.is_healthy ? colors.HEALTHY : colors.DOWN}}>{t.is_healthy ? "Passed" : "Failed"} · {t.error_message || (t.status_code ? "HTTP " + t.status_code : "No response")}</td>
                  <td>{t.latency_ms} ms</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      {(!history.isSuccess || !history.data.length) && (
        <div className="iq-empty">
          {history.isError
            ? "History unavailable"
            : history.isPending
              ? "Loading checks…"
              : "No checks recorded"}
        </div>
      )}
    </section>
  );
}
