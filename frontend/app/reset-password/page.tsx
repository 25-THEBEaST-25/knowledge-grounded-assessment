/* eslint-disable react-hooks/set-state-in-effect -- the code is read from the address once, after mount */
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AuthCard, field, FormError, PASSWORD_HINT, primary } from "../components/AuthCard";
import { resetPassword, takeCodeFromUrl } from "../lib/session";

export default function ResetPasswordPage() {
  const [form, setForm] = useState({ code: "", password: "", confirm: "" });
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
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
      await resetPassword(form.code.trim(), form.password);
      setForm({ code: "", password: "", confirm: "" });
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The password could not be reset.");
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <AuthCard title="Password changed" subtitle="Every session of your account has ended.">
        <Link href="/login" className={`${primary} block text-center`}>Sign in with the new password</Link>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Set a new password" subtitle="With the single-use reset code an administrator gave you.">
      <form onSubmit={submit} className="space-y-4">
        <label className="block text-sm font-medium text-slate-700">
          Reset code
          <input className={field} required autoComplete="off" spellCheck={false} value={form.code}
            onChange={(e) => set({ code: e.target.value })} />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          New password
          <input className={field} type="password" autoComplete="new-password" required minLength={15} maxLength={128} aria-describedby="password-hint"
            value={form.password} onChange={(e) => set({ password: e.target.value })} />
        </label>
        <p id="password-hint" className="-mt-2 text-xs text-slate-500">{PASSWORD_HINT}</p>
        <label className="block text-sm font-medium text-slate-700">
          New password again
          <input className={field} type="password" autoComplete="new-password" required value={form.confirm}
            onChange={(e) => set({ confirm: e.target.value })} />
        </label>
        <FormError message={error} />
        <button type="submit" className={primary} disabled={busy}>{busy ? "Saving…" : "Set password"}</button>
      </form>
    </AuthCard>
  );
}
