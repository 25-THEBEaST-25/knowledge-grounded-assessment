"use client";

import { useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ScanText, ShieldCheck, UserCheck } from "lucide-react";
import { PageTitle } from "./components/PageTitle";
import { homeFor, useAccount } from "./lib/session";

/** Signed in: go to the account's home. Otherwise: sign in, or register with an invitation. */
export default function Home() {
  const { me, loading } = useAccount();
  const router = useRouter();
  useEffect(() => {
    if (me) router.replace(homeFor(me.role));
  }, [me, router]);

  return (
    <div className="flex flex-1 flex-col bg-slate-50">
      <PageTitle of="Academic assessment" />
      <main className="flex flex-1 flex-col items-center justify-center px-6 py-20">
        <div className="mb-8 flex h-14 w-14 items-center justify-center rounded-2xl bg-indigo-600 text-lg font-bold text-white shadow-lg shadow-indigo-600/20">
          SX
        </div>
        <h1 className="max-w-xl text-center text-3xl font-semibold tracking-tight text-slate-900 sm:text-4xl">SNAPTIX</h1>
        <p className="mt-3 max-w-lg text-center text-base text-slate-600">
          AI-assisted academic assessment: handwritten answer sheets read by OCR, checked against faculty-approved rubrics,
          and marked by faculty, who review every answer before results are published.
        </p>

        <div className="mt-10 flex flex-col items-center gap-3 sm:flex-row">
          <Link href="/login" className="rounded-lg bg-indigo-600 px-6 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">
            {loading || me ? "Opening…" : "Sign in"}
          </Link>
          <Link href="/register" className="rounded-lg border border-slate-300 bg-white px-6 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">
            Create an account with an invitation
          </Link>
        </div>

        <div className="mt-12 flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-xs text-slate-500">
          <span className="flex items-center gap-1.5"><ScanText size={14} /> OCR with faculty confirmation</span>
          <span className="flex items-center gap-1.5"><ShieldCheck size={14} /> Marks from the approved rubric</span>
          <span className="flex items-center gap-1.5"><UserCheck size={14} /> Faculty approve every published mark</span>
          <Link href="/roadmap" className="underline hover:text-slate-700">What is implemented and what is planned</Link>
        </div>
      </main>
    </div>
  );
}
