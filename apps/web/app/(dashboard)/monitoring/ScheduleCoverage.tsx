"use client";

import { useQuery } from "@tanstack/react-query";
import { getCheckCoverage } from "../../lib/api";

type Coverage = {
  config_updated_at: string;
  as_of: string;
  expected: number;
  recorded: number;
  pending: number;
  missing: number;
  expected_15m: number;
  recorded_15m: number;
  gaps: { first: string; last: string; count: number }[];
};

type Props = {
  project: string;
  service: string;
  revision: string;
  paused: boolean;
};

const count = (n: number) => n.toLocaleString();
const stamp = (iso: string) => new Date(iso).toLocaleString(undefined, {
  month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit",
});

export default function ScheduleCoverage({project, service, revision, paused}: Props) {
  const query = useQuery<Coverage | null>({
    queryKey: ["history", project, service, revision, "coverage"],
    queryFn: () => getCheckCoverage(project, service),
    refetchInterval: paused ? false : 60_000,
    refetchOnWindowFocus: !paused,
    refetchOnReconnect: !paused,
    retry: 1,
  });
  const data = query.data;
  if (query.isPending) return <p className="iq-legend">Checking schedule…</p>;
  if (query.isError) return <p className="iq-error" role="alert">
    Schedule details unavailable. <button onClick={() => query.refetch()}>Retry</button>
  </p>;
  if (!data || data.config_updated_at !== revision) {
    return <p className="iq-legend">Configuration changed. Refresh for the latest schedule.</p>;
  }
  return <section className="iq-schedule" aria-label="Schedule coverage">
    <div className="iq-row">
      <h3>Scheduled results</h3>
      <small className="iq-muted">As of {stamp(data.as_of)}</small>
    </div>
    <div className="iq-schedule-counts">
      <span>Last 15 min <b>{data.expected_15m ? count(data.recorded_15m) + " / " + count(data.expected_15m) : "None due"}</b></span>
      <span>Last 24h <b>{count(data.recorded)} / {count(data.expected)}</b></span>
      <span>Pending <b>{data.pending}</b></span>
      <span>Missing <b className={data.missing ? "iq-warn" : ""}>{count(data.missing)}</b></span>
    </div>
    {data.expected > 0 && <div className="iq-coverage-bar" aria-hidden="true">
      <i style={{flexGrow:data.recorded}}/><i style={{flexGrow:data.missing}}/><i style={{flexGrow:data.pending}}/>
    </div>}
    <p className="iq-muted">Recorded checks include failures. A missing result leaves service health unknown for that check.</p>
    {data.gaps.length > 0 && <details>
      <summary>Recent gaps in monitoring</summary>
      <p className="iq-muted">Up to five recent gaps in local time. A check has 20 seconds to report before it counts as missing.</p>
      <ul>{data.gaps.map(gap => <li key={gap.first} className="iq-row">
        <span>{stamp(gap.first)}{gap.count > 1 && " – " + stamp(gap.last)}</span>
        <strong>{count(gap.count)} missing</strong>
      </li>)}</ul>
    </details>}
  </section>;
}
