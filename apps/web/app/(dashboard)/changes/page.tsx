"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitPullRequest, Rocket } from "lucide-react";
import { analyzePullRequest, fetchDeployments, fetchPullRequests } from "../../lib/api";
import { dateTime, displayName, Refresh, useProject } from "../incidents/incident";

type Surface = { files?: string[]; count?: number };
type Analysis = {
  status: string; commit_sha: string; risk_score: number; risk_level: string; summary: string;
  risk_factors?: {rule?: string; reason?: string; description?: string; score?: number}[];
  blast_radius?: {
    impact_level?: string; directly_affected_service?: string; downstream_services?: string[];
    dependencies_known?: boolean; database_impact?: Surface; dependency_impact?: Surface;
    api_boundaries?: Surface; infrastructure_impact?: Surface;
  };
};
type Pull = {
  id: string; title: string; pr_number: number; state: string; head_sha: string;
  head_branch: string; base_branch: string; author: string; html_url?: string;
  latest_analysis?: Analysis;
};
type Release = {
  id: string; environment: string; status: string; commit_sha: string;
  branch: string; deployed_by: string; deployment_time: string;
};

function Assessment({analysis}: {analysis: Analysis}) {
  const impact = analysis.blast_radius;
  const surfaces = {
    Database: impact?.database_impact, API: impact?.api_boundaries,
    Infrastructure: impact?.infrastructure_impact, Dependencies: impact?.dependency_impact,
  };
  return <details className="mt-3 space-y-3">
    <summary className="cursor-pointer text-teal-300">Risk factors and affected files</summary>
    <p>{analysis.summary}</p>
    {analysis.risk_factors?.map((factor, i) => <p key={i}>
      <strong>{factor.rule}</strong> {factor.score != null && "(" + factor.score + " points)"} {factor.reason || factor.description}
    </p>)}
    {impact && <>
      <p>Estimated impact · {displayName(impact.impact_level || "unknown")} {impact.directly_affected_service}</p>
      <p className="iq-muted">Downstream services · {impact.downstream_services?.join(", ") ||
        (impact.dependencies_known ? "None listed" : "Dependency map unavailable")}</p>
      {Object.entries(surfaces).map(([label, data]) => data && <div key={label}>
        <span>{label} · {data.count ?? data.files?.length ?? "Unknown"} matching files</span>
        {data.files?.map(file => <code className="iq-muted" key={file}>{file}</code>)}
      </div>)}
    </>}
  </details>;
}

export default function ChangesPage() {
  const project = useProject();
  const [deployments, setDeployments] = useState(false);
  const client = useQueryClient();
  const pulls = useQuery<Pull[]>({
    queryKey: ["changes", project, "pulls"], queryFn: () => fetchPullRequests(),
    enabled: !!project && !deployments, retry: false,
  });
  const releases = useQuery<Release[]>({
    queryKey: ["changes", project, "releases"], queryFn: () => fetchDeployments(),
    enabled: !!project && deployments, retry: false,
  });
  const analyze = useMutation({
    mutationFn: analyzePullRequest,
    onSuccess: () => client.invalidateQueries({queryKey: ["changes", project, "pulls"]}),
  });
  const active = deployments ? releases : pulls;
  return <div className="iq-view text-sm">
    <header className="iq-row">
      <div>
        <h1>Changes</h1>
        <p className="iq-muted">Compare recent code changes with deployment and incident times.</p>
      </div>
      <Refresh query={active}/>
    </header>
    <section className="iq-panel [overflow-wrap:anywhere]">
      <header className="iq-row">
        <div className="flex flex-wrap gap-2">
          <button className={"iq-button" + (!deployments ? " primary" : "")} aria-pressed={!deployments}
            onClick={() => setDeployments(false)}><GitPullRequest size={15}/> Pull requests</button>
          <button className={"iq-button" + (deployments ? " primary" : "")} aria-pressed={deployments}
            onClick={() => setDeployments(true)}><Rocket size={15}/> Deployments</button>
        </div>
        <span className="iq-muted">Latest 50 records</span>
      </header>
      {active.isError ? <p className="iq-error m-4" role="alert">Could not load {deployments ? "deployments" : "pull requests"}. {active.error.message}</p>
        : active.isPending ? <p className="p-5">Loading changes…</p>
        : !active.data.length ? <p className="p-5">{deployments
          ? "No deployments recorded. Report releases from CI through /api/v1/deployments."
          : "No synchronized pull requests. Check the repository mapping and GitHub webhook."}</p>
        : deployments ? releases.data?.map(d => <article key={d.id} className="iq-row border-b border-slate-800 p-5">
          <div>
            <h2><code title={d.commit_sha}>{d.commit_sha.slice(0, 8)}</code> · {d.environment}</h2>
            <p className="iq-muted">{d.branch} · {d.deployed_by} · {dateTime(d.deployment_time)}</p>
          </div>
          <strong className={d.status === "success" ? "text-emerald-300" : d.status === "failed" ? "text-rose-300" : "text-amber-200"}>
            {displayName(d.status)}
          </strong>
        </article>) : pulls.data?.map(pr => {
          const a = pr.latest_analysis;
          const current = a && a.commit_sha === pr.head_sha;
          const assessed = current && a.status === "completed" && a.risk_level !== "unknown";
          const selected = analyze.variables === pr.id;
          return <article key={pr.id} className="border-b border-slate-800 p-5">
            <div className="iq-row">
              <div className="min-w-0 flex-[1_1_17rem]">
                <h2>#{pr.pr_number} {pr.title}</h2>
                <p className="iq-muted">{displayName(pr.state)} · {pr.author} · {pr.head_branch} → {pr.base_branch} · {pr.head_sha.slice(0,8)}</p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                {assessed ? <strong>{displayName(a.risk_level)} risk · {a.risk_score}/100</strong>
                  : <span className="text-amber-200">{!a ? "Unassessed" : !current ? "Outdated assessment" : a.status === "completed" ? "Risk unknown" : displayName(a.status)}</span>}
                {pr.html_url && /^https:\/\/github\.com\//i.test(pr.html_url) &&
                  <a className="iq-button" target="_blank" rel="noopener noreferrer" href={pr.html_url}>GitHub ↗</a>}
                <button disabled={analyze.isPending} className="iq-button" onClick={() => analyze.mutate(pr.id)}>
                  {selected && analyze.isPending ? "Analyzing…" : assessed ? "Reanalyze" : "Analyze"}
                </button>
              </div>
            </div>
            {selected && analyze.error && <p className="iq-error mt-3" role="alert">{analyze.error.message}</p>}
            {selected && analyze.isSuccess && <p role="status" className="iq-muted mt-2">Assessment request completed.</p>}
            {assessed ? <Assessment analysis={a}/> : current && <p className="mt-2 text-slate-300">{a.summary}</p>}
          </article>;
        })}
    </section>
    <div className="iq-row">
      <details className="max-w-lg">
        <summary className="cursor-pointer">How is change risk estimated?</summary>
        <p className="iq-muted mt-2">Rules score available file changes and incident history to prioritize reviews. Dependency coverage varies by repository.</p>
      </details>
      <nav className="iq-row text-teal-300"><Link href="/monitoring">Monitors →</Link><Link href="/incidents">Incidents →</Link></nav>
    </div>
  </div>;
}
