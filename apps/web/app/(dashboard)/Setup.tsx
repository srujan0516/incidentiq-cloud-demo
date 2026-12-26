"use client";

import { useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  Bell,
  Check,
  ChevronDown,
  Globe2,
  Plus,
  Radar,
  X,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import {
  createFirstMonitor,
  createService,
  getNotificationConfig,
  setActiveProjectId,
} from "../lib/api";
import Link from "next/link";

type Props = { project?: string; done?: () => void; close?: () => void };

function MonitorForm({ project, done, close }: Props) {
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [address, setAddress] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const config = useQuery<{ notification_enabled: boolean; dry_run: boolean }>({
    queryKey: ["notification-config"],
    queryFn: getNotificationConfig,
    enabled: !project,
  });
  const transportReady =
    config.data?.notification_enabled && !config.data?.dry_run;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (key: string) => String(form.get(key) || "").trim();
    setError("");
    let url: URL;
    try {
      const raw = address.trim();
      url = new URL(raw.includes("://") ? raw : "https://" + raw);
      if (
        !["https:", "http:"].includes(url.protocol) ||
        url.username ||
        url.password ||
        url.hash ||
        url.hostname.length < 2
      )
        throw Error();
    } catch {
      setError(
        "Enter a website address without sign-in details or a # fragment.",
      );
      return;
    }
    const input = {
      name: value("name") || url.hostname,
      health_check_url: url.href,
      check_interval_seconds: Number(value("interval") || 30),
    };
    setSaving(true);
    try {
      if (project) {
        await createService({ ...input, project_id: project, tier: "tier-1" });
        setSubmitted(true);
        done?.();
      } else {
        const created = await createFirstMonitor({
          ...input,
          project_name: value("project") || undefined,
          alert_email: value("email") || undefined,
        });
        setActiveProjectId(created.id, created.name);
      }
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : "Could not save this monitor. Try again.",
      );
    } finally {
      setSaving(false);
    }
  }
  if (submitted)
    return (
      <div className="iq-empty" role="status">
        <Check color="#42dfc1" />
        Monitor added. The first check will appear shortly.
      </div>
    );
  return (
    <form className="iq-setup-form" onSubmit={submit}>
      <div className="iq-row">
        <h2 id="monitor-title">
          {project ? "Add a monitor" : "What should we check?"}
        </h2>
        {close && (
          <button type="button" aria-label="Close" onClick={close}>
            <X size={20} />
          </button>
        )}
      </div>
      <label>
        Website or API address
        <div className="iq-address">
          <Globe2 size={18} />
          <input
            type="text"
            inputMode="url"
            value={address}
            autoComplete="url"
            onChange={(e) => setAddress(e.target.value)}
            placeholder="https://example.com"
            required
            maxLength={500}
          />
        </div>
      </label>
      <p>
        Use a public address that responds directly, without a sign-in or
        redirect. Leave out passwords and tokens.
      </p>
      {!project && (
        <>
          <label>
            Alert email (optional)
            <input
              type="email"
              name="email"
              autoComplete="email"
              placeholder="you@example.com"
            />
          </label>
          <p>
            {transportReady
              ? "We’ll use this for incident and recovery messages. Test delivery in Settings."
              : "Email delivery is unavailable. You can save an address for later and follow incidents here."}
          </p>
        </>
      )}
      <details>
        <summary>
          Customize name and timing <ChevronDown size={15} />
        </summary>
        <label>
          Monitor name
          <input
            name="name"
            minLength={2}
            maxLength={255}
            placeholder="Use the website name"
          />
        </label>
        {!project && (
          <label>
            Project name
            <input
              name="project"
              placeholder="My first project"
              minLength={2}
              maxLength={255}
            />
          </label>
        )}
        <label>
          Check frequency
          <select name="interval" defaultValue="30">
            {[
              [15, "15 seconds"],
              [30, "30 seconds"],
              [60, "1 minute"],
              [300, "5 minutes"],
            ].map(([value, label]) => (
              <option key={value} value={value}>
                Every {label}
              </option>
            ))}
          </select>
        </label>
      </details>
      {error && (
        <p role="alert" className="iq-error">
          {error}
        </p>
      )}
      <button type="submit" className="iq-button primary" disabled={saving}>
        {saving ? "Saving…" : "Start monitoring"}
        <ArrowRight size={17} />
      </button>
    </form>
  );
}

export function FirstSteps({ project, done }: Props) {
  return (
    <div className="iq-guide">
      <div className="iq-intro">
        <span className="iq-eyebrow">Getting started</span>
        <h1>
          {project ? <>Add a <em>website or API.</em></> : <>Keep an eye on your <em>first website.</em></>}
        </h1>
        <p>
          Enter one address and we’ll check it in the background, even after you
          close this tab.
        </p>
        <div className="iq-step">
          <Radar />
          <div>
            <strong>Checks every 30 seconds by default</strong>
            <p>See when your site is slow or stops responding.</p>
          </div>
        </div>
        <div className="iq-step">
          <Bell />
          <div>
            <strong>One place to follow a problem</strong>
            <p>
              Three failed checks in a row open an incident. Two normal checks
              confirm recovery.
            </p>
          </div>
        </div>
        {!project && (
          <Link href="/projects">I only want to set up a project →</Link>
        )}
      </div>
      <MonitorForm project={project} done={done} />
    </div>
  );
}

export function NewMonitor({
  project,
  done,
}: Required<Pick<Props, "project" | "done">>) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [key, reset] = useState(0);
  const close = () => dialog.current?.close();
  return (
    <>
      <button
        className="iq-button primary"
        onClick={() => {
          reset((k) => k + 1);
          dialog.current?.showModal();
        }}
      >
        <Plus size={17} />
        Add monitor
      </button>
      <dialog className="iq-modal" ref={dialog} aria-labelledby="monitor-title">
        <MonitorForm
          key={key}
          project={project}
          close={close}
          done={() => {
            done();
            close();
          }}
        />
      </dialog>
    </>
  );
}
