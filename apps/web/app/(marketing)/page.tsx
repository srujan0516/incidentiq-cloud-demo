"use client";

import Link from "next/link";
import { useState } from "react";
import { Activity, ArrowRight, CircleAlert, CircleCheck, Globe2, RotateCcw } from "lucide-react";

const examples = [
  { label: "Healthy", icon: CircleCheck, title: "Checkout is responding", text: "Each green bar marks a successful check. No action needed.", tone: "#42dfc1" },
  { label: "Incident", icon: CircleAlert, title: "Checkout stopped responding", text: "Repeated failures open an incident. Acknowledge it and inspect recent changes.", tone: "#ff8a87" },
  { label: "Recovery", icon: RotateCcw, title: "Checkout is responding again", text: "New checks are passing. Verify that customers can check out before closing the incident.", tone: "#42dfc1" },
];

function ExampleMonitor() {
  const [stage, setStage] = useState(1);
  const { icon: Icon, title, text, tone } = examples[stage];
  const failed = (i: number) => stage !== 0 && i >= 24 && (stage === 1 || i < 33);

  return (
    <section aria-label="Interactive example" className="min-w-0 rounded-2xl border border-[#2c3c4e] bg-[#111a27] shadow-2xl shadow-black/25">
      <div className="flex items-center justify-between gap-3 border-b border-[#243143] px-5 py-4 sm:px-7">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><Globe2 size={17} className="text-[#97a8bc]" /> Checkout API</h2>
        <span className="rounded-md border border-[#34455c] px-2 py-1 text-xs text-[#b3c5db]">Example</span>
      </div>
      <div className="space-y-6 p-5 sm:p-7">
        <div role="group" aria-label="Choose an example state" className="grid grid-cols-3 rounded-lg border border-[#2b394c] bg-[#0b1019] p-1">
          {examples.map(({ label, tone }, index) => (
            <button key={label} type="button" aria-pressed={stage === index} onClick={() => setStage(index)}
              style={stage === index ? { color: tone } : undefined}
              className="cursor-pointer rounded-md py-2.5 text-xs font-semibold text-[#a6b7cb] transition-colors hover:text-white aria-pressed:bg-[#203044] sm:text-sm">
              {label}
            </button>
          ))}
        </div>
        <div>
          <div className="mb-3 flex items-center justify-between text-xs text-[#9badc4]">
            <span>Check history</span>
            <span className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-[#42dfc1]" /> Passed
              <span className="ml-2 size-2 rounded-full bg-[#ff8a87]" /> Failed</span>
          </div>
          <svg viewBox="0 0 430 110" className="w-full" aria-hidden="true">
            {[14, 55, 96].map((y) => <path key={y} d={"M0 " + y + "h430"} stroke="#324357" strokeDasharray="3 5" />)}
            {Array.from({ length: 43 }, (_, i) => {
              const bad = failed(i);
              const height = bad ? 28 : 62 + 10 * Math.sin(i * 0.8) + 17 * Math.cos(i * 2.5);
              return <rect key={i} x={i * 10 + 1} y={102 - height} width="7" height={height} rx="2"
                fill={bad ? "#ff8a87" : "#42dfc1"} opacity={0.7 + i / 145}
                className="motion-safe:transition-all motion-safe:duration-300" />;
            })}
          </svg>
          <div className="mt-1 flex justify-between font-mono text-[11px] text-[#97a8bc]"><span>Earlier</span><span>Latest</span></div>
        </div>
        <div className="flex min-h-28 items-start gap-3 border-t border-[#29364a] pt-5" aria-live="polite" aria-atomic="true">
          <Icon className="mt-0.5 shrink-0" size={20} style={{ color: tone }} />
          <div><h3 className="font-semibold">{title}</h3><p className="mt-1 text-sm leading-relaxed text-[#adbed2]">{text}</p></div>
        </div>
      </div>
    </section>
  );
}

export default function Home() {
  return (
    <div className="mx-auto flex min-h-svh max-w-[1230px] flex-col px-5 sm:px-10">
      <header className="flex items-center justify-between border-b border-[#243143] py-6">
        <span className="flex items-center gap-2 text-xl font-bold tracking-tight"><Activity size={26} className="text-[#42dfc1]" /> IncidentIQ</span>
        <Link href="/login" className="rounded-lg border border-[#334257] px-4 py-2 text-sm font-semibold transition-colors hover:bg-[#1a2737]">Sign in</Link>
      </header>
      <main className="grid flex-1 items-center gap-10 py-12 sm:py-16 lg:grid-cols-[1.04fr_1fr] lg:gap-16 lg:pb-28">
        <div>
          <p className="mb-5 font-mono text-xs font-medium uppercase tracking-[.16em] text-[#42dfc1]">Website &amp; API monitoring</p>
          <h1 className="text-[clamp(2.45rem,5.3vw,4.65rem)] leading-[1.04] font-semibold tracking-[-.06em]">
            Know what’s down.<br /><span className="text-[#42dfc1]">See what changed.</span>
          </h1>
          <p className="mt-6 max-w-[450px] text-base leading-relaxed text-[#adbed2] sm:text-lg">
            Add a URL to start checking your service. When a check fails, follow the incident timeline and compare recent deployments.
          </p>
          <Link href="/register" className="mt-8 inline-flex items-center gap-4 rounded-lg bg-[#42dfc1] px-5 py-3.5 text-sm font-bold text-[#071c1e] transition-colors hover:bg-[#7af1da]">
            Get started <ArrowRight size={17} />
          </Link>
        </div>
        <ExampleMonitor />
      </main>
    </div>
  );
}
