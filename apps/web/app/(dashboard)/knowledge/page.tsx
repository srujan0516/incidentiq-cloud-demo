"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Plus, Search } from "lucide-react";
import { createKnowledge, fetchKnowledge, fetchServices, verifyKnowledgeItem } from "../../lib/api";
import { dateTime, displayName, Refresh, useProject } from "../incidents/incident";

type Entry = {
  id: string; title: string; category: string; summary: string; created_at: string;
  verification_status: string; incident_id?: string; incident_code?: string;
  service_name?: string; probable_root_cause?: string; solution?: string; similarity?: number;
};
const categories = ["runbook", "pattern", "root_cause", "resolution", "prevention", "architecture", "postmortem"];
const options = categories.map(value => <option key={value} value={value}>{displayName(value)}</option>);

export default function KnowledgePage() {
  const project = useProject();
  const client = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [notice, setNotice] = useState("");
  const entries = useQuery<Entry[]>({
    queryKey: ["knowledge", project, query, category],
    queryFn: () => fetchKnowledge(query, category),
    enabled: !!project, retry: false,
  });
  const services = useQuery<{id: string; name: string}[]>({
    queryKey: ["knowledge-services", project],
    queryFn: () => fetchServices(project!), enabled: !!project && adding, retry: false,
  });
  function reset() {
    setText(""); setQuery(""); setCategory("");
  }
  const save = useMutation({
    mutationFn: async (data: FormData | string) => {
      if (typeof data === "string") return verifyKnowledgeItem(data);
      const value = (key: string) => String(data.get(key) || "").trim();
      if (!value("title") || !value("summary")) throw new Error("Enter a title and description.");
      return createKnowledge({
        title: value("title"), summary: value("summary"), category: value("category"),
        service_id: value("service") || undefined, project_id: project!,
      });
    },
    onSuccess: (_, data) => {
      if (typeof data !== "string") { setAdding(false); reset(); }
      setNotice(typeof data === "string" ? "Entry verified." : "Entry saved.");
      return client.invalidateQueries({queryKey: ["knowledge", project]});
    },
  });
  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setNotice("Copied to clipboard.");
    } catch { setNotice("Clipboard unavailable. Select the text to copy it manually."); }
  }

  return <div className="iq-view text-sm">
    <header className="iq-row">
      <div>
        <h1>Knowledge</h1>
        <p className="iq-muted">Runbooks, incident findings and operating procedures for this project.</p>
      </div>
      <div className="iq-row">
        <Refresh query={entries}/>
        <button className="iq-button primary" disabled={save.isPending} onClick={() => {
          save.reset(); setNotice(""); setAdding(!adding);
        }}>{adding ? "Cancel" : <><Plus size={15}/> Add entry</>}</button>
      </div>
    </header>

    {adding && <form className="iq-panel grid gap-4 p-5" onSubmit={e => {
      e.preventDefault(); save.mutate(new FormData(e.currentTarget));
    }}>
      <h2>New knowledge entry</h2>
      <label className="grid gap-1">Title<input name="title" required maxLength={500}/></label>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1">Category<select name="category">{options}</select></label>
        <label className="grid gap-1">Service<select name="service">
          <option value="">Entire project</option>
          {services.data?.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select></label>
      </div>
      {services.isError && <p className="iq-error" role="alert">Services unavailable. <button type="button" onClick={() => services.refetch()}>Retry</button></p>}
      <label className="grid gap-1">Description
        <textarea className="rounded-md border border-slate-700 bg-[#0b121d] p-3" name="summary" rows={5} required/>
      </label>
      <div className="iq-row">
        <span className="iq-muted">Saving marks this entry verified under your account.</span>
        <button className="iq-button primary" disabled={save.isPending}>Save verified entry</button>
      </div>
    </form>}
    {save.error && <p className="iq-error" role="alert">{save.error.message}</p>}
    {notice && <p role="status">{notice}</p>}

    <section className="iq-panel">
      <header>
        <form className="flex flex-wrap gap-2" onSubmit={e => {
          e.preventDefault(); setQuery(text.trim()); setNotice("");
        }}>
          <input type="search" aria-label="Search verified knowledge" className="flex-[1_1_16rem]"
            placeholder="Search verified entries" value={text} onChange={e => setText(e.target.value)}/>
          <select aria-label="Category" value={category} onChange={e => setCategory(e.target.value)}>
            <option value="">All categories</option>{options}
          </select>
          <button className="iq-button"><Search size={15}/> Search</button>
          {(category || query || text) && <button type="button" className="iq-button" onClick={reset}>Clear</button>}
        </form>
        <p className="iq-muted mt-2">{query ? "Verified matches for “" + query + "”" : "Browse up to 30 recent entries, including drafts."}</p>
      </header>
      {entries.isError ? <p className="iq-error m-4" role="alert">Knowledge unavailable. {entries.error.message}</p>
        : entries.isPending ? <p className="p-5">Loading knowledge…</p>
        : !entries.data.length ? <p className="p-5">{query || category ? "No matching entries. Clear the filters to browse." : "Add a runbook or review a cause from an incident."}</p>
        : entries.data.map(k => <article key={k.id} className="space-y-3 border-b border-slate-800 p-5 [overflow-wrap:anywhere]">
          <div className="iq-row">
            <span className="inline-flex gap-2 items-center"><BookOpen size={15}/>{displayName(k.category)} {k.service_name && " · " + k.service_name}</span>
            <span className={k.verification_status === "verified" ? "text-emerald-300" : "text-amber-200"}>
              {displayName(k.verification_status)}
            </span>
          </div>
          <h2>{k.title}</h2>
          <p className="whitespace-pre-wrap text-slate-300">{k.summary}</p>
          {k.probable_root_cause && !k.summary.includes(k.probable_root_cause) && <p>{k.probable_root_cause}</p>}
          {k.solution && !k.summary.includes(k.solution) && <p>{k.solution}</p>}
          <div className="iq-row">
            <span className="iq-muted">{dateTime(k.created_at)}{k.similarity != null && " · Similarity " + k.similarity.toFixed(2)}</span>
            <div className="flex flex-wrap gap-2">
              {k.incident_id && <Link className="iq-button" href={"/incidents/" + k.incident_id}>{k.incident_code || "Open incident"} ↗</Link>}
              {k.incident_code && <button className="iq-button" onClick={() => copy(k.incident_code!)}>Copy ID</button>}
              <button className="iq-button" onClick={() => copy(k.solution || k.summary)}>{k.solution ? "Copy solution" : "Copy summary"}</button>
              {k.verification_status !== "verified" && <button disabled={save.isPending} className="iq-button primary" onClick={() => {
                setNotice(""); save.mutate(k.id);
              }}>Verify entry</button>}
            </div>
          </div>
        </article>)}
    </section>
    <Link className="w-fit text-teal-300" href="/incidents">Browse incidents →</Link>
  </div>;
}
