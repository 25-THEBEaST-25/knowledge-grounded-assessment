"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AuthCard, field, FormError, primary } from "../components/AuthCard";
import { homeFor, login } from "../lib/session";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const me = await login(email, password);
      setPassword("");
      router.push(homeFor(me.role));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title="Sign in" subtitle="With the account your college invited you to create.">
      <form onSubmit={submit} className="space-y-4">
        <label className="block text-sm font-medium text-slate-700">
          Email
          <input className={field} type="email" autoComplete="username" required value={email}
            onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          Password
          <input className={field} type="password" autoComplete="current-password" required value={password}
            onChange={(e) => setPassword(e.target.value)} />
        </label>
        <FormError message={error} />
        <button type="submit" className={primary} disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
      <div className="mt-6 space-y-1 text-sm text-slate-500">
        <p>Have an invitation? <Link href="/register" className="font-medium text-indigo-600 hover:underline">Create your account</Link></p>
        <p>Forgotten your password? Ask an administrator for a reset code, then <Link href="/reset-password" className="font-medium text-indigo-600 hover:underline">set a new one</Link>.</p>
      </div>
    </AuthCard>
  );
}
