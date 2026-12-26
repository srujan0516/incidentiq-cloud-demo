"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, FilePlus2, GitCommitHorizontal, Sparkles } from "lucide-react";
import {
  createIncidentEvidence, generateRCA, getIncidentCorrelations, getIncidentEvidence,
  getIncidentRCA, getSimilarIncidents, promoteRCAToKnowledge,
} from "../../../lib/api";
import { dateTime, displayName, Failure, type IncidentDetail } from "../incident";
import s from "../incidents.module.css";

type Observation = {
  id: string;
  evidence_type: string;
  source: string;
  title: string;
  content: string;
  timestamp: string;
};
type Change = {
  deployment_id: string;
  commit_sha: string;
  service_name: string;
  environment: string;
  deployment_time: string;
  temporal_summary: string;
  pull_request: { pr_number: number; title: string; author: string; html_url: string | null } | null;
  change_risk: { risk_level: string; summary: string } | null;
};
type SimilarRecord = {
  id?: string;
  incident_id: string;
  is_knowledge_base: boolean;
  verification_status?: string;
  title: string;
  resolution: string;
  affected_service: string;
};
type Analysis = {
  id: string;
  status: "generating" | "completed" | "degraded" | "failed";
  summary: string;
  impact: string;
  timeline_interpretation: string;
  probable_root_cause: string;
  supporting_evidence_ids: string[] | null;
  contradicting_evidence_ids: string[] | null;
  uncertainty_notes: string | null;
  validation_steps: string[] | null;
  immediate_remediation: string[] | null;
  long_term_prevention: string[] | null;
  affected_services: string[] | null;
  root_cause_candidates: { hypothesis: string; plausibility: string }[] | null;
};

function QueryNotice({ query, label }: {
  query: { isError: boolean; isPending: boolean; isPaused: boolean; refetch: () => unknown };
  label: string;
}) {
  if (query.isError || query.isPaused) return <Failure message={"Could not refresh " + label + "."} retry={() => query.refetch()} />;
  if (query.isPending) return <p role="status">Loading {label}…</p>;
  return null;
}

export function Investigation({ tab, item, disabled }: { tab: string; item: IncidentDetail; disabled: boolean }) {
  const client = useQueryClient();
  const key = ["incident", item.project_id, item.id];
  const evidence = useQuery<Observation[]>({
    queryKey: [...key, "evidence"], queryFn: () => getIncidentEvidence(item.id),
    enabled: tab === "Evidence" || tab === "AI analysis", retry: false,
    refetchInterval: tab === "Evidence" ? 30_000 : false,
  });
  const changes = useQuery<Change[]>({
    queryKey: [...key, "changes"], queryFn: () => getIncidentCorrelations(item.id),
    enabled: tab === "Changes", retry: false,
  });
  const history = useQuery<SimilarRecord[]>({
    queryKey: [...key, "history"], queryFn: () => getSimilarIncidents(item.id),
    enabled: tab === "History", retry: false, staleTime: 60_000,
  });
  const analysis = useQuery<Analysis | null>({
    queryKey: [...key, "analysis"],
    queryFn: async () => {
      try {
        return await getIncidentRCA(item.id);
      } catch (error) {
        if (error instanceof Error && error.message.startsWith("No RCA found for this incident")) return null;
        throw error;
      }
    },
    enabled: tab === "AI analysis", retry: false,
  });
  const generate = useMutation({
    mutationFn: (): Promise<Analysis> => generateRCA(item.id),
    onSuccess: (result) => {
      client.setQueryData([...key, "analysis"], result);
      void client.invalidateQueries({ queryKey: key, exact: true });
      void client.invalidateQueries({ queryKey: [...key, "evidence"] });
    },
  });

  return <>
    <div hidden={tab !== "Evidence"}>
      <div className={s.stack}>
        <EvidenceEditor item={item} disabled={disabled} />
        <QueryNotice label="evidence" query={evidence} />
        {evidence.data?.length === 0 && <p>No evidence has been attached.</p>}
        {evidence.data?.slice().reverse().map((entry) => <EvidenceEntry key={entry.id} entry={entry} />)}
      </div>
    </div>
    {tab === "Changes" && <div className={s.stack}>
      <QueryNotice label="changes" query={changes} />
      {changes.data?.length === 0 && <p>No nearby deployments found for this incident.</p>}
      {!!changes.data?.length && <p>Check the affected versions and traffic before attributing impact to a release.</p>}
      {changes.data?.map((row) => {
        const pr = row.pull_request;
        return <article key={row.deployment_id}>
          <div className={s.meta}><GitCommitHorizontal size={16} /><code>{row.commit_sha.slice(0, 8)}</code>
            <span>{row.environment}</span><time>{dateTime(row.deployment_time)}</time></div>
          <h3>{row.service_name}</h3><p>{row.temporal_summary}</p>
          {pr && <p>
            {pr.html_url && /^https:\/\//i.test(pr.html_url) ?
              <a className={s.back} target="_blank" rel="noopener noreferrer" href={pr.html_url}>
                #{pr.pr_number} {pr.title} <ArrowUpRight size={14} />
              </a> : <>#{pr.pr_number} {pr.title}</>} · {pr.author}
          </p>}
          {row.change_risk && <p>Change risk · {row.change_risk.risk_level} — {row.change_risk.summary}</p>}
        </article>;
      })}
    </div>}
    {tab === "History" && <div className={s.stack}>
      <QueryNotice label="similar incidents and knowledge" query={history} />
      {history.data?.length === 0 && <p>No similar records found in this project.</p>}
      {history.data?.map((row) => <article key={row.id || row.incident_id}>
        <div className={s.meta}>
          <span>{row.is_knowledge_base ? "Knowledge" : "Past incident"}</span>
          <span>{row.affected_service}</span>
          {row.verification_status && <span>{displayName(row.verification_status)}</span>}
        </div>
        <h3>{row.title}</h3>
        {row.resolution && <p className={s.description}>{row.resolution}</p>}
        <Link href={row.is_knowledge_base ? "/knowledge" : "/incidents/" + row.incident_id} className={s.back}>
          {row.is_knowledge_base ? "Browse knowledge" : "Open past incident"} <ArrowUpRight size={14} />
        </Link>
      </article>)}
    </div>}
    <div hidden={tab !== "AI analysis"}>
      <div className={s.stack}>
        <div className={s.actions}>
          <button className={s.primary} disabled={disabled || generate.isPending || analysis.isFetching}
            onClick={() => generate.mutate()}>
            <Sparkles size={15} />{generate.isPending ? "Analyzing…" : analysis.data ? "Run again" : "Generate analysis"}
          </button>
          <span>Completed analyses may trigger notifications.</span>
        </div>
        <QueryNotice query={analysis} label="analysis" />
        {generate.isError && <Failure message="Analysis request failed. Review evidence and try again." />}
        {analysis.data === null && !generate.isPending && <p>No analysis has been generated for this incident.</p>}
        {analysis.data && analysis.data.status !== "completed" && <Failure message={analysis.data.summary || "Analysis unavailable."} />}
        {analysis.data?.status === "completed" && <>
          <QueryNotice query={evidence} label="evidence" />
          <Draft key={analysis.data.id} draft={analysis.data} evidence={evidence.data ?? []}
            disabled={disabled || generate.isPending || evidence.isError || analysis.isError} />
        </>}
      </div>
    </div>
  </>;
}

function EvidenceEditor({ item, disabled }: { item: IncidentDetail; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (payload: { title: string; content: string; evidence_type: string }) =>
      createIncidentEvidence(item.id, { ...payload, source: "engineer_observation" }),
    onSuccess: () => {
      setOpen(false);
      void client.invalidateQueries({ queryKey: ["incident", item.project_id, item.id, "evidence"] });
    },
  });
  if (!open) return <div className={s.actions}>
    <button className={s.button} disabled={disabled} onClick={() => { save.reset(); setOpen(true); }}>
      <FilePlus2 size={15} /> Add evidence
    </button>
    {save.isSuccess && <span role="status">Evidence saved</span>}
  </div>;
  return <form className={s.form} onSubmit={(event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const title = String(data.get("title")).trim();
    const content = String(data.get("content")).trim();
    if (title && content) save.mutate({ title, content, evidence_type: String(data.get("kind")) });
  }}>
    <label>Title<input name="title" maxLength={500} required pattern=".*\S.*" /></label>
    <label>Type
      <select name="kind">{["log", "metric", "alert", "deployment", "commit", "code_change", "config"].map((kind) =>
        <option key={kind} value={kind}>{displayName(kind)}</option>)}</select>
    </label>
    <label>Observation<textarea name="content" required rows={5} placeholder="Remove credentials and personal data before saving." /></label>
    <div className={s.actions}>
      <button type="submit" className={s.primary} disabled={save.isPending || disabled}>{save.isPending ? "Saving…" : "Save evidence"}</button>
      <button type="button" className={s.button} disabled={save.isPending} onClick={() => setOpen(false)}>Cancel</button>
    </div>
    {save.isError && <Failure message={save.error.message} />}
  </form>;
}

function EvidenceEntry({ entry }: { entry: Observation }) {
  return <details className={s.entry}>
    <summary>{entry.title}</summary>
    <div className={s.meta}>
      <span>{displayName(entry.evidence_type)}</span><span>{displayName(entry.source)}</span>
      <time>{dateTime(entry.timestamp)}</time><code>{entry.id}</code>
    </div>
    <pre>{entry.content}</pre>
  </details>;
}

function Draft({ draft, evidence, disabled }: { draft: Analysis; evidence: Observation[]; disabled: boolean }) {
  const [reviewed, setReviewed] = useState(false);
  const promote = useMutation({ mutationFn: () => promoteRCAToKnowledge(draft.id) });
  const supporting = draft.supporting_evidence_ids ?? [];
  const conflicting = draft.contradicting_evidence_ids ?? [];
  const observations = new Map(evidence.map((entry) => [entry.id, entry]));
  const canReview = supporting.length > 0 && !/insufficient evidence/i.test(draft.probable_root_cause)
    && [...supporting, ...conflicting].every((id) => observations.has(id));

  return <>
    <article>
      <div className={s.meta}>Proposed cause · Requires review</div>
      <h3>{draft.probable_root_cause}</h3>
      <p>{draft.summary}</p>
      {draft.uncertainty_notes && <p className={s.warning}>{draft.uncertainty_notes}</p>}
      {draft.impact && <p>{draft.impact}</p>}
      {!!draft.affected_services?.length && <p>Affected services · {draft.affected_services.join(", ")}</p>}
      {draft.timeline_interpretation && <p>{draft.timeline_interpretation}</p>}
    </article>
    {Object.entries({ "Supporting evidence": supporting, "Contradicting evidence": conflicting }).map(([title, ids]) =>
      <article key={title}>
        <h3>{title}</h3>
        {ids.length === 0 && <p>None cited in this draft.</p>}
        {ids.map((id) => {
          const entry = observations.get(id);
          return entry ? <EvidenceEntry key={id} entry={entry} /> : <p className={s.warning} key={id}>Unavailable reference · {id}</p>;
        })}
      </article>
    )}
    {!!draft.root_cause_candidates?.length && <article>
      <h3>Hypotheses considered</h3>
      {draft.root_cause_candidates.map((candidate, index) => <p key={index}>{displayName(candidate.plausibility)} · {candidate.hypothesis}</p>)}
    </article>}
    {Object.entries({
      "Suggested actions": draft.immediate_remediation,
      "Recovery checks": draft.validation_steps,
      "Prevention": draft.long_term_prevention,
    }).map(([title, steps]) => steps?.length ? <article key={title}>
      <h3>{title}</h3>
      <ol>{steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
    </article> : null)}
    {promote.isSuccess ? <p role="status">Review saved to knowledge.</p> : canReview && <article>
      <label className={s.consent}>
        <input type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} />
        I reviewed the evidence and independently confirmed this cause.
      </label>
      <div><button className={s.button} disabled={disabled || !reviewed || promote.isPending} onClick={() => promote.mutate()}>
        Confirm and save to knowledge
      </button></div>
      {promote.isError && <Failure message={promote.error.message} />}
    </article>}
  </>;
}
