"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AuthCard, field, FormError, PASSWORD_HINT, primary } from "../components/AuthCard";
import { NoAnswer } from "../components/SessionBar";
import { changePassword, homeFor, logout, useAccount } from "../lib/session";

export default function AccountPage() {
  const { me, loading, unreachable } = useAccount();
  const router = useRouter();
  const [form, setForm] = useState({ current: "", next: "", confirm: "" });
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  if (loading) return null;
  if (unreachable) return <AuthCard title="Your account"><NoAnswer /></AuthCard>;
  if (!me) {
    return (
      <AuthCard title="Not signed in">
        <Link href="/login" className={`${primary} block text-center`}>Sign in</Link>
      </AuthCard>
    );
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setSaved(false);
    if (form.next !== form.confirm) {
      setError("The two new passwords are different.");
      return;
    }
    setBusy(true);
    try {
      await changePassword(form.current, form.next);
      setForm({ current: "", next: "", confirm: "" });
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The password could not be changed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title="Your account">
      <dl className="mb-6 grid grid-cols-3 gap-y-1 text-sm">
        <dt className="text-slate-500">Name</dt><dd className="col-span-2">{me.name}</dd>
        <dt className="text-slate-500">Email</dt><dd className="col-span-2">{me.email}</dd>
        <dt className="text-slate-500">Role</dt><dd className="col-span-2">{me.role}</dd>
        {me.roll_no && (<><dt className="text-slate-500">Roll number</dt><dd className="col-span-2">{me.roll_no}</dd></>)}
      </dl>
      <h2 className="mb-3 text-sm font-semibold text-slate-900">Change password</h2>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm font-medium text-slate-700">Current password
          <input className={field} type="password" autoComplete="current-password" required value={form.current}
            onChange={(e) => setForm({ ...form, current: e.target.value })} />
        </label>
        <label className="block text-sm font-medium text-slate-700">New password
          <input className={field} type="password" autoComplete="new-password" required minLength={15} maxLength={128} aria-describedby="password-hint"
            value={form.next} onChange={(e) => setForm({ ...form, next: e.target.value })} />
        </label>
        <p id="password-hint" className="-mt-2 text-xs text-slate-500">{PASSWORD_HINT}</p>
        <label className="block text-sm font-medium text-slate-700">New password again
          <input className={field} type="password" autoComplete="new-password" required value={form.confirm}
            onChange={(e) => setForm({ ...form, confirm: e.target.value })} />
        </label>
        <FormError message={error} />
        {saved && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">Password changed. You were signed out everywhere else.</p>}
        <button type="submit" className={primary} disabled={busy}>{busy ? "Saving…" : "Change password"}</button>
      </form>
      <div className="mt-6 flex justify-between text-sm">
        <Link href={homeFor(me.role)} className="font-medium text-indigo-600 hover:underline">Back to the portal</Link>
        <button type="button" className="font-medium text-slate-600 hover:underline"
          onClick={async () => {
            try { await logout(); router.push("/login"); }
            catch (err) { setError(`You are still signed in. ${err instanceof Error ? err.message : ""}`); }
          }}>Sign out</button>
      </div>
    </AuthCard>
  );
}
