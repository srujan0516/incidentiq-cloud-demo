"use client";

import React, { useState } from "react";
import Link from "next/link";
import { 
  Network, 
  FileText, 
  ShieldAlert, 
  Cpu, 
  BookOpen, 
  GitPullRequest, 
  ArrowRight, 
  ChevronDown, 
  ChevronUp, 
  Sparkles,
  HelpCircle,
  ExternalLink,
  Layers
} from "lucide-react";

interface ProjectLifecycleFlowProps {
  currentStage?: "services" | "logs" | "incidents" | "ai-rca" | "knowledge" | "changes";
}

export default function ProjectLifecycleFlow({ currentStage = "changes" }: ProjectLifecycleFlowProps) {
  const [isOpen, setIsOpen] = useState(true);

  const stages = [
    {
      id: "services",
      step: 1,
      title: "Services & Endpoints",
      subtitle: "Setup & Health Probes",
      description: "Define microservices, live endpoints, and health check thresholds for continuous uptime monitoring.",
      icon: Network,
      href: "/services",
      color: "from-blue-500/20 to-cyan-500/20 text-cyan-400 border-cyan-500/30",
      accent: "text-cyan-400 bg-cyan-500/10 border-cyan-500/30",
    },
    {
      id: "logs",
      step: 2,
      title: "Telemetry & Logs",
      subtitle: "Real-time Stream",
      description: "Ingest structured application logs, error traces, and anomaly spikes from running production services.",
      icon: FileText,
      href: "/logs",
      color: "from-sky-500/20 to-blue-500/20 text-sky-400 border-sky-500/30",
      accent: "text-sky-400 bg-sky-500/10 border-sky-500/30",
    },
    {
      id: "incidents",
      step: 3,
      title: "Outage Detection",
      subtitle: "Alerts & Timeline",
      description: "Automatic incident triggers when health checks fail or errors spike, alerting via email and tracking timeline.",
      icon: ShieldAlert,
      href: "/incidents",
      color: "from-rose-500/20 to-amber-500/20 text-rose-400 border-rose-500/30",
      accent: "text-rose-400 bg-rose-500/10 border-rose-500/30",
    },
    {
      id: "ai-rca",
      step: 4,
      title: "AI RAG Investigation",
      subtitle: "Mistral 7B Diagnosis",
      description: "Synthesize collected health logs, git commits, and engineering memory to generate automated Root Cause Analysis.",
      icon: Cpu,
      href: "/incidents",
      color: "from-purple-500/20 to-indigo-500/20 text-purple-400 border-purple-500/30",
      accent: "text-purple-400 bg-purple-500/10 border-purple-500/30",
    },
    {
      id: "knowledge",
      step: 5,
      title: "Engineering Memory",
      subtitle: "Knowledge & Solutions",
      description: "Store resolved incidents, architecture learnings, and verified runbooks so future outages solve instantly.",
      icon: BookOpen,
      href: "/knowledge",
      color: "from-emerald-500/20 to-teal-500/20 text-emerald-400 border-emerald-500/30",
      accent: "text-emerald-400 bg-emerald-500/10 border-emerald-500/30",
    },
    {
      id: "changes",
      step: 6,
      title: "Pre-Merge Risk & Blast Radius",
      subtitle: "Prevent Regressions",
      description: "Inspect pull requests before deployment. Calculate systemic blast radius, DB locks, and downstream microservice ripple.",
      icon: GitPullRequest,
      href: "/changes",
      color: "from-amber-500/20 to-orange-500/20 text-amber-400 border-amber-500/30",
      accent: "text-amber-400 bg-amber-500/10 border-amber-500/30",
    },
  ];

  return (
    <div className="glass-card rounded-3xl border border-white/10 overflow-hidden mb-8 transition-all">
      {/* Top Banner Header */}
      <div className="px-6 py-4 bg-gradient-to-r from-blue-900/30 via-purple-900/20 to-slate-900/40 border-b border-white/5 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-blue-500/20 border border-blue-500/30 flex items-center justify-center text-blue-400">
            <Sparkles className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-bold text-white tracking-wide">
                IncidentIQ Connected Project Lifecycle
              </h3>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-500/20 text-blue-300 border border-blue-500/30">
                End-to-End Flow
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              How health probes, logs, AI RCA, engineering memory, and pre-deployment blast radius connect to prevent outages.
            </p>
          </div>
        </div>

        <button
          onClick={() => setIsOpen(!isOpen)}
          className="p-2 rounded-xl glass-button text-slate-400 hover:text-white flex items-center gap-1.5 text-xs font-medium"
        >
          <span>{isOpen ? "Collapse Flow" : "Expand Flow"}</span>
          {isOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
        </button>
      </div>

      {/* Expandable Content */}
      {isOpen && (
        <div className="p-6 space-y-6">
          {/* Horizontal Step Sequence */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-6 gap-3 relative">
            {stages.map((stage, idx) => {
              const Icon = stage.icon;
              const isCurrent = currentStage === stage.id;

              return (
                <div key={stage.id} className="flex flex-col relative group">
                  <Link
                    href={stage.href}
                    className={`h-full p-4 rounded-2xl border transition-all flex flex-col justify-between relative overflow-hidden ${
                      isCurrent
                        ? `bg-white/[0.08] ${stage.accent} ring-1 ring-white/20 shadow-lg`
                        : "bg-white/[0.02] border-white/5 hover:bg-white/[0.05] hover:border-white/10"
                    }`}
                  >
                    <div>
                      <div className="flex items-center justify-between mb-3">
                        <span className={`w-6 h-6 rounded-full flex items-center justify-center text-[11px] font-bold ${
                          isCurrent ? stage.accent : "bg-white/5 text-slate-400 border border-white/10"
                        }`}>
                          {stage.step}
                        </span>
                        {isCurrent && (
                          <span className="px-1.5 py-0.5 rounded text-[9px] font-extrabold uppercase tracking-wider bg-white/20 text-white">
                            Current
                          </span>
                        )}
                        <Icon className={`w-4 h-4 ${isCurrent ? "" : "text-slate-500 group-hover:text-slate-300"}`} />
                      </div>

                      <h4 className="text-xs font-bold text-white leading-tight mb-1 group-hover:text-blue-300 transition-colors">
                        {stage.title}
                      </h4>
                      <p className="text-[10px] font-medium text-slate-400 uppercase tracking-wider mb-2">
                        {stage.subtitle}
                      </p>
                      <p className="text-[11px] text-slate-400 line-clamp-3 leading-relaxed">
                        {stage.description}
                      </p>
                    </div>

                    <div className="pt-3 mt-2 border-t border-white/5 flex items-center justify-between text-[10px] text-slate-400 group-hover:text-white transition-colors">
                      <span>View Stage</span>
                      <ArrowRight className="w-3 h-3 group-hover:translate-x-0.5 transition-transform" />
                    </div>
                  </Link>
                </div>
              );
            })}
          </div>

          {/* Connected Lifecycle Summary Banner */}
          <div className="p-4 rounded-2xl bg-gradient-to-r from-blue-950/40 via-purple-950/20 to-slate-900/40 border border-white/5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 text-xs">
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-xl bg-blue-500/10 text-blue-400 border border-blue-500/20 shrink-0">
                <Layers className="w-4 h-4" />
              </div>
              <p className="text-slate-300 leading-relaxed">
                <strong className="text-white">Continuous Feedback Loop: </strong>
                Incident resolutions automatically index into <span className="text-emerald-400 font-medium">Engineering Knowledge</span>. When new PRs are submitted, the <span className="text-amber-400 font-medium">Blast Radius Analyzer</span> correlates past incident causes to warn reviewers before code reaches production!
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Link
                href="/knowledge"
                className="px-3 py-1.5 rounded-xl glass-button text-slate-300 hover:text-white flex items-center gap-1.5 text-xs font-semibold"
              >
                <span>Browse Memory</span>
                <ExternalLink className="w-3 h-3" />
              </Link>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
