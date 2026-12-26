"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { login, registerUser } from "../lib/api";

const input = "mt-2 block w-full rounded-lg border border-[#32445b] bg-[#0b1019] px-3 py-3 text-base font-normal text-white outline-none focus:border-[#42dfc1] focus:ring-2 focus:ring-[#42dfc1]/20";

export function AccountForm({ register = false }: { register?: boolean }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState("");
  const action = register ? "Create account" : "Sign in";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const email = String(data.get("email")).trim();
    const password = String(data.get("password"));
    const name = String(data.get("name") ?? "").trim();
    if (register && name.length < 2) return setError("Your name must have at least two characters.");
    setError("");
    setPending(true);
    try {
      if (register) await registerUser(email, password, name, "");
      else await login(email, password);
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof Error && !err.message.includes("[object Object]") ? err.message : "Check your details and try again.");
      setPending(false);
    }
  }

  return (
    <>
      <h1 className="text-2xl font-semibold tracking-tight">{register ? "Create your account" : "Welcome back"}</h1>
      <p className="mt-2 text-sm text-[#aabbd0]">{register ? "You can add your first monitor after signing up." : "Sign in to your workspace."}</p>
      <form onSubmit={submit} className="mt-7 space-y-5 text-sm font-medium text-[#dde6f2]">
        {register && <label className="block">Full name<input className={input} name="name" autoComplete="name" required minLength={2} /></label>}
        <label className="block">{register ? "Email" : "Email or username"}
          <input className={input} name="email" type={register ? "email" : "text"} required autoCapitalize="none" autoComplete={register ? "email" : "username"} />
        </label>
        <div>
          <label htmlFor="password">Password</label>
          <div className="relative">
            <input id="password" className={input + " pr-12"} name="password" type={visible ? "text" : "password"} required
              minLength={register ? 8 : undefined} autoComplete={register ? "new-password" : "current-password"}
              aria-describedby={register ? "password-hint" : undefined} />
            <button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? "Hide password" : "Show password"}
              className="absolute inset-y-0 right-0 grid w-12 cursor-pointer place-items-center text-[#aabbd0] hover:text-white">
              {visible ? <EyeOff size={17} /> : <Eye size={17} />}
            </button>
          </div>
          {register && <p id="password-hint" className="mt-2 text-xs font-normal text-[#aabbd0]">Use at least 8 characters.</p>}
        </div>
        {error && <p role="alert" className="text-[#ffa5a0]">{error}</p>}
        <button disabled={pending} className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-lg bg-[#42dfc1] py-3.5 font-bold text-[#071c1e] hover:bg-[#7af1da] disabled:cursor-wait disabled:opacity-60">
          {pending ? (register ? "Creating account…" : "Signing in…") : action}<ArrowRight size={16} />
        </button>
      </form>
      {process.env.NEXT_PUBLIC_PRIVATE_DEMO === "true" ?
        <p className="mt-6 text-center text-sm text-[#aabbd0]">Private demo · Use the account supplied by the project owner.</p> :
      <p className="mt-6 text-center text-sm text-[#aabbd0]">
        {register ? "Already have an account?" : "New to IncidentIQ?"}{" "}
        <Link className="font-semibold text-[#42dfc1] hover:underline" href={register ? "/login" : "/register"}>
          {register ? "Sign in" : "Create account"}
        </Link>
      </p>}
    </>
  );
}
