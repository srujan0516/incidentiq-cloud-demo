import Link from "next/link";
import { Activity } from "lucide-react";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-svh flex-col items-center justify-center gap-8 px-5 py-10">
      <Link href="/" className="flex items-center gap-2 text-xl font-bold tracking-tight">
        <Activity size={27} className="text-[#42dfc1]" /> IncidentIQ
      </Link>
      <section className="w-full max-w-[420px] rounded-2xl border border-[#28384c] bg-[#111925] p-6 shadow-xl shadow-black/20 sm:p-9">
        {children}
      </section>
    </main>
  );
}
