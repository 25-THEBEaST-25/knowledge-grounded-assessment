/* eslint-disable react-hooks/set-state-in-effect -- the code is read from the address once, after mount */
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AuthCard, field, FormError, PASSWORD_HINT, primary } from "../components/AuthCard";
import { homeFor, register, takeCodeFromUrl } from "../lib/session";

export default function RegisterPage() {
  const router = useRouter();
  const [form, setForm] = useState({ code: "", email: "", name: "", password: "", confirm: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));

  useEffect(() => {
    const code = takeCodeFromUrl();
    if (code) setForm((f) => ({ ...f, code }));
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    if (form.password !== form.confirm) {
      setError("The two passwords are different.");
      return;
    }
    setBusy(true);
    try {
      const me = await register(form.code.trim(), form.email, form.name, form.password);
      setForm({ code: "", email: "", name: "", password: "", confirm: "" });
      router.push(homeFor(me.role));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title="Create your account" subtitle="You need the invitation code you were given. Your role, and your roll number if you are a student, come from the invitation.">
      <form onSubmit={submit} className="space-y-4">
        <label className="block text-sm font-medium text-slate-700">
          Invitation code
          <input className={field} required autoComplete="off" spellCheck={false} value={form.code}
            onChange={(e) => set({ code: e.target.value })} />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          Email
          <input className={field} type="email" autoComplete="username" required value={form.email}
            onChange={(e) => set({ email: e.target.value })} />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          Full name
          <input className={field} autoComplete="name" required maxLength={200} value={form.name}
            onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          Password
          <input className={field} type="password" autoComplete="new-password" required minLength={15} maxLength={128} aria-describedby="password-hint"
            value={form.password} onChange={(e) => set({ password: e.target.value })} />
        </label>
        <p id="password-hint" className="-mt-2 text-xs text-slate-500">{PASSWORD_HINT}</p>
        <label className="block text-sm font-medium text-slate-700">
          Password again
          <input className={field} type="password" autoComplete="new-password" required value={form.confirm}
            onChange={(e) => set({ confirm: e.target.value })} />
        </label>
        <FormError message={error} />
        <button type="submit" className={primary} disabled={busy}>{busy ? "Creating…" : "Create account"}</button>
      </form>
      <p className="mt-6 text-sm text-slate-500">Already registered? <Link href="/login" className="font-medium text-indigo-600 hover:underline">Sign in</Link></p>
    </AuthCard>
  );
}
