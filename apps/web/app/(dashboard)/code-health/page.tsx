"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, RefreshCw, Search, Wrench } from "lucide-react";
import { fetchCodeHealth } from "../../lib/api";
import { dateTime, ProjectPrompt, useProject } from "../incidents/incident";
import { LocalPreview, ScanCommand, supportsLocalPreview } from "./LocalCommands";
import s from "./review.module.css";

type Finding = { line: number; rule: string; advice: string };
type ReviewFile = {
  path: string;
  changes: number;
  fix_commits: number;
  confirmed_defects: number;
  findings: Finding[];
  points: Record<string, number>;
  score: number;
  previous_score: number | null;
  prediction?: { risk: number; driver: string } | null;
  covered_lines?: number | null;
  executable_lines?: number | null;
  failed_tests?: number | null;
  tests?: number | null;
};
type Model = {
  status: "active" | "baseline" | "insufficient";
  target: string;
  reason: string;
  training_rows: number;
  positives: number;
  validation_rows: number;
  validation_positives: number;
  precision_at_20: number | null;
  baseline_at_20: number | null;
  reviewed_at_20?: number | null;
};
type Snapshot = {
  revision: string;
  dirty: boolean;
  created_at: string;
  previous_at: string | null;
  scanned: number;
  skipped: number;
  flagged: number;
  commits: number;
  modules: ReviewFile[];
  model?: Model | null;
};

const filters = ["All files", "Findings", "Fix candidates", "Failed tests"] as const;
const fixable = (f: Finding) => supportsLocalPreview(f.rule);
const findingLabels: Record<string, string> = {
  syntax: "Python syntax error", silent_error: "Error ignored", large_function: "Long function",
  mutable_default: "Shared default argument", blocking_sleep: "Blocking sleep in async code",
  empty_catch: "Empty catch block", zero_division: "Division by zero", duplicate_key: "Duplicate dictionary key",
  tuple_assert: "Assertion always passes", literal_identity: "Identity check on a literal",
  literal_call: "Literal used as a function", index_out_of_range: "Index out of range",
  zero_slice_step: "Zero slice step", unpack_mismatch: "Unpacking length mismatch",
  invalid_raise: "Raising a non-exception",
};
const percent = (value: number) => (value * 100).toFixed(2) + "%";
const labels: Record<string,string> = {
  code: "Code", quality: "Tests", confirmed: "Defects", changes: "Changes", fixes: "Fix history", forecast: "Forecast"
};

function ReviewMetrics({ model }: { model: Model }) {
  const budget = model.reviewed_at_20;
  const positives = model.validation_positives;
  if (!budget || !positives || model.precision_at_20 == null || model.baseline_at_20 == null) return null;
  const rows = [
    { label: "Model", precision: model.precision_at_20 },
    { label: "Frequency", precision: model.baseline_at_20 },
  ];
  return <div className={s.reviewMetrics}>
    <table>
      <caption>{budget.toLocaleString()} reviews across all validation windows</caption>
      <thead><tr><th scope="col">Ranking</th><th scope="col">Recall</th><th scope="col">F1</th></tr></thead>
      <tbody>{rows.map(({label, precision}) => {
        const hits = Math.min(positives, precision * budget);
        return <tr key={label}><th scope="row">{label}</th>
          <td>{percent(hits / positives)}</td>
          <td>{(2 * hits / (budget + positives)).toFixed(3)}</td></tr>;
      })}</tbody>
    </table>
    <p>Recall measures how many later fixes the review list caught. F1 combines precision and recall. Scores share credit for ties.</p>
  </div>;
}

function Validation({ model }: { model: Model }) {
  return <details className={s.validation}>
    <summary>
      <span className={s.status}>{model.status === "active" ? "Learned ranking active" : "Evidence-based ranking"}</span>
      <span>{model.status === "insufficient" ? "Waiting for more history" : "Compare predictions"}</span>
    </summary>
    <div className={s.validationBody}>
      <p><strong>{model.target}</strong> · {model.reason}</p>
      <p>{model.training_rows.toLocaleString()} training observations ({model.positives} positive) · {model.validation_rows.toLocaleString()} later observations ({model.validation_positives} positive)</p>
      {model.precision_at_20 != null && model.baseline_at_20 != null &&
        <><p>Precision measures the share of the top fifth of files associated with a later fix.</p>
          <div className={s.compare}><span>Learned model</span><progress value={model.precision_at_20} max={1} />{percent(model.precision_at_20)}</div>
          <div className={s.compare}><span>Change count</span><progress value={model.baseline_at_20} max={1} />{percent(model.baseline_at_20)}</div>
          <ReviewMetrics model={model} />
        </>}
      <p>Each observation covers a file and a five-commit window. Commit titles can misclassify fixes. Only a linked, reviewed history provides confirmed labels.</p>
    </div>
  </details>;
}

function FileRow({ file }: { file: ReviewFile }) {
  const parts = file.path.split("/");
  const basename = parts.pop();
  const delta = file.previous_score == null ? 0 : file.score - file.previous_score;
  const hasFix = file.findings.some(fixable);
  return <details className={s.row}>
    <summary>
      <span className={s.path}>
        <strong>{basename}</strong>
        <small>{parts.join("/") || "Repository root"}</small>
      </span>
      <span className={s.history}>{file.changes} changes · {file.fix_commits} fix commits</span>
      <span className={s.signal}>
        {!!file.failed_tests ? <b>{file.failed_tests} failed tests</b> :
          hasFix ? <span className={s.tag}><Wrench size={13} /> Fix candidate</span> :
          file.findings.length ? file.findings.length + (file.findings.length === 1 ? " finding" : " findings") : "History"}
      </span>
      <span className={s.points}>{file.score} pts{delta !== 0 && <small>{delta > 0 ? "+" : ""}{delta}</small>}</span>
      <ChevronRight className={s.arrow} size={16} />
    </summary>
    <div className={s.body}>
      <div className={s.tags}>
        {Object.entries(file.points).map(([k,n]) => <span key={k}>{labels[k] ?? k} <b>+{n}</b></span>)}
      </div>
      <p>{file.path}</p>
      <p>{file.confirmed_defects} imported defects · {file.executable_lines ? file.covered_lines + "/" + file.executable_lines + " lines covered" : "No measurable coverage"} · {file.tests != null ? file.failed_tests + " failures in " + file.tests + " reported cases" : "No mapped tests"}</p>
      {file.prediction && <p>Relative forecast {file.prediction.risk}/100 · Strongest signal from {file.prediction.driver}</p>}
      {file.findings.map((finding,i) => <section key={i} className={s.finding}>
        <strong>Line {finding.line} · {findingLabels[finding.rule] ?? finding.rule.replaceAll("_", " ")}</strong>
        <p>{finding.advice}</p>
        <LocalPreview path={file.path} line={finding.line} rule={finding.rule} />
      </section>)}
      {!file.findings.length && <p>{file.failed_tests ? "Inspect the failing assertions and reproduce the failure locally." : "Review recent edits and add tests that reproduce the reported behavior."}</p>}
    </div>
  </details>;
}

function Files({ scan }: { scan: Snapshot }) {
  const [term, search] = useState("");
  const [filter, select] = useState<typeof filters[number]>("All files");
  const rows = scan.modules.filter(file =>
    (filter === "All files" || (filter === "Findings" && file.findings.length > 0)
      || (filter === "Fix candidates" && file.findings.some(fixable))
      || (filter === "Failed tests" && !!file.failed_tests))
    && file.path.toLowerCase().includes(term.trim().toLowerCase())
  );
  return <>
    <section className="iq-panel">
      <div className={s.metrics}>
        <div><span>Files scanned</span><strong>{scan.scanned}</strong></div>
        <div><span>Files with findings</span><strong>{scan.flagged}</strong></div>
        <div><span>Commits checked</span><strong>{scan.commits}</strong></div>
        <div><span>Skipped files</span><strong>{scan.skipped}</strong></div>
      </div>
      {scan.model && <Validation model={scan.model} />}
    </section>
    <section className="iq-panel">
      <header className="iq-row">
        <h2>Review queue</h2>
        <label className={s.search}><Search size={15} />
          <input type="search" aria-label="Filter files" placeholder="Search files" value={term} onChange={e=>search(e.target.value)} />
        </label>
      </header>
      <div className={s.filters} role="group" aria-label="Review filters">
        {filters.map(name => <button key={name} aria-pressed={filter === name} onClick={()=>select(name)}>{name}</button>)}
      </div>
      <p className={s.caption}>Showing {rows.length} of {scan.modules.length} ranked files. Higher points mean review sooner. Scores are capped at 100 and do not estimate the chance of a bug.</p>
      {rows.map(file => <FileRow key={file.path} file={file} />)}
      {!rows.length && <div className="iq-empty">
        <p>No matching files in this list.</p>
        <button className="iq-button" onClick={()=>{search(""); select("All files");}}>Clear filters</button>
      </div>}
    </section>
  </>;
}

export default function CodeHealth() {
  const project = useProject();
  if (project === undefined) return null;
  if (!project) return <ProjectPrompt />;
  return <Review key={project} project={project} />;
}

function Review({project}: {project:string}) {
  const query = useQuery<Snapshot | null>({
    queryKey: ["code-health", project],
    queryFn: () => fetchCodeHealth(project),
    refetchInterval: 30_000,
    retry: 1,
  });
  const scan = query.data;
  return <div className="iq-view">
    <div className="iq-row">
      <div>
        <h1>Code health</h1>
        <p className="iq-muted">{scan ? "Scanned " + dateTime(scan.created_at) + " · " + scan.revision.slice(0,10) + (scan.dirty ? " + local changes" : "") : "Find files worth reviewing before your next release."}</p>
      </div>
      <button className="iq-button" disabled={query.isFetching} onClick={() => query.refetch()}><RefreshCw size={14}/> Refresh</button>
    </div>
    {query.isError && <p role="alert" className="iq-error">Could not refresh code health. Check the connection and try again.</p>}
    {query.isLoading && <p role="status" className="iq-muted">Loading the latest scan…</p>}
    {query.isSuccess && <ScanCommand project={project} first={!scan} />}
    {scan && <Files scan={scan} />}
  </div>;
}
