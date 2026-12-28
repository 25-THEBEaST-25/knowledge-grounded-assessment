"use client";

import Link from "next/link";
import { useTitle } from "../lib/useTitle";

/** Centered card for sign-in, registration and password reset: pages without the portal navigation. */
export function AuthCard({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  useTitle(title);
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-12">
      <div className="w-full max-w-md">
        <Link href="/" className="mb-6 flex items-center justify-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500 text-sm font-bold text-white">SX</span>
          <span className="text-sm font-semibold text-slate-900">SNAPTIX</span>
        </Link>
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
          {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
          <div className="mt-6">{children}</div>
        </div>
      </div>
    </main>
  );
}

export const field =
  "mt-1 w-full rounded-lg border border-slate-400 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100";
export const primary =
  "w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60";

export function FormError({ message }: { message: string }) {
  return message ? <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{message}</p> : null;
}

export const PASSWORD_HINT = "At least 15 characters; a few unrelated words work well. Not your name or email.";
