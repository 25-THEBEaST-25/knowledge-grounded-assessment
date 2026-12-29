/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AppShell } from "../components/AppShell";
import { MembersPanel } from "../components/MembersPanel";
import { OneTimeCode } from "../components/OneTimeCode";
import { PageTitle } from "../components/PageTitle";
import { NoAnswer } from "../components/SessionBar";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { accounts, useAccount, type AssessmentRow, type Delivery, type Invite, type UserRow } from "../lib/session";

const input = "mt-1 block rounded-md border border-slate-400 px-2 py-1.5 text-sm";
const small = "rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50";

/** Accounts, invitations and assessment members. Admins see no answer sheet or mark: they are members of nothing. */
export default function AdminPage() {
  const { me, loading, unreachable } = useAccount();
  const [users, setUsers] = useState<UserRow[]>([]);
  const [invites, setInvites] = useState<Invite[]>([]);
  const [assessments, setAssessments] = useState<AssessmentRow[]>([]);
  const [open, setOpen] = useState<string>("");
  const [error, setError] = useState("");
  const [shown, setShown] = useState<{ code: string; page: "register" | "reset-password"; label: string; delivery?: Delivery } | null>(null);
  const [form, setForm] = useState({ role: "faculty" as "faculty" | "student", email: "", roll_no: "", hours: 72 });

  const load = useCallback(async () => {
    try {
      const [u, i, a] = await Promise.all([accounts.users(), accounts.invites(), accounts.assessments()]);
      setUsers(u);
      setInvites(i);
      setAssessments(a);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load.");
    }
  }, []);
  useEffect(() => {
    if (me?.role === "admin") void load();
  }, [me, load]);

  async function run(action: () => Promise<unknown>) {
    setError("");
    try {
      await action();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Refused.");
    }
  }

  if (loading) return null;
  if (unreachable) return <main className="p-10"><PageTitle of="Administration" /><NoAnswer /></main>;
  if (me?.role !== "admin") {
    return (
      <main className="p-10 text-sm text-slate-700">
        <PageTitle of="Administration" />
        <p role="alert">This page is for administrators. {me ? "Your account is not one." : "Sign in first."}</p>
        <Link href="/login" className="font-medium text-indigo-600 hover:underline">Sign in</Link>
      </main>
    );
  }

  return (
    <AppShell role="admin" title="Administration" subtitle="Accounts, invitations and who works on which assessment. Every change is in the audit log.">
      <div className="mx-auto max-w-6xl space-y-6">
        {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
        {shown && <OneTimeCode key={shown.code} focus code={shown.code} page={shown.page} label={shown.label} delivery={shown.delivery} />}

        <Card>
          <CardHeader title="Invite someone" subtitle="Nobody can register without an invitation. Students are invited for one roll number." />
          <CardBody>
            <form
              className="flex flex-wrap items-end gap-3"
              onSubmit={(e) => {
                e.preventDefault();
                void run(async () => {
                  const inv = await accounts.createInvite({
                    role: form.role,
                    expires_in_hours: form.hours,
                    ...(form.email.trim() ? { email: form.email.trim() } : {}),
                    ...(form.role === "student" ? { roll_no: form.roll_no.trim() } : {}),
                  });
                  setShown({ code: inv.code ?? "", page: "register", label: `Invitation for ${inv.email ?? inv.roll_no ?? inv.role}`, delivery: inv.delivery });
                  setForm({ ...form, email: "", roll_no: "" });
                });
              }}
            >
              <label className="text-xs text-slate-500">Role
                <select aria-label="Invitation role" className={input} value={form.role}
                  onChange={(e) => setForm({ ...form, role: e.target.value as "faculty" | "student" })}>
                  <option value="faculty">Faculty</option>
                  <option value="student">Student</option>
                </select>
              </label>
              {form.role === "student" && (
                <label className="text-xs text-slate-500">Roll number
                  <input aria-label="Invitation roll number" className={input} required value={form.roll_no}
                    onChange={(e) => setForm({ ...form, roll_no: e.target.value })} />
                </label>
              )}
              <label className="text-xs text-slate-500">Only for this email (recommended)
                <input aria-label="Invitation email" className={`${input} w-64 max-w-full`} type="email" value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })} />
              </label>
              <label className="text-xs text-slate-500">Valid for (hours)
                <input aria-label="Invitation hours" className={`${input} w-24`} type="number" min={1} max={720} value={form.hours}
                  onChange={(e) => setForm({ ...form, hours: Number(e.target.value) })} />
              </label>
              <button type="submit" className="rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700">Create invitation</button>
            </form>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Invitations" />
          <CardBody>
            <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label="Invitations, can be scrolled sideways">
            <table className="w-full min-w-lg text-left text-sm">
              <thead className="text-xs text-slate-500"><tr><th>For</th><th>Role</th><th>State</th><th>Expires</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {invites.map((i) => (
                  <tr key={i.id}>
                    <td className="py-1.5">{i.email ?? "anyone with the code"}{i.roll_no ? ` · ${i.roll_no}` : ""}</td>
                    <td>{i.role}</td><td>{i.state}</td><td className="text-xs">{new Date(i.expires_at).toLocaleString()}</td>
                    <td className="text-right">{i.state === "open" && (
                      <button type="button" className={small} aria-label={`Revoke the invitation for ${i.email ?? i.roll_no ?? i.role}`} onClick={() => run(() => accounts.revokeInvite(i.id))}>Revoke</button>)}</td>
                  </tr>
                ))}
                {invites.length === 0 && <tr><td colSpan={5} className="py-2 text-xs text-slate-500">None yet.</td></tr>}
              </tbody>
            </table>
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Accounts" subtitle="Deactivation ends every session at once. Accounts are never deleted." />
          <CardBody>
            <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label="Accounts, can be scrolled sideways">
            <table className="w-full min-w-2xl text-left text-sm">
              <thead className="text-xs text-slate-500"><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {users.map((u) => (
                  <tr key={u.id} data-testid={`user-${u.email}`}>
                    <td className="py-1.5">{u.name}{u.roll_no ? <span className="text-xs text-slate-500"> · {u.roll_no}</span> : null}</td>
                    <td>{u.email}</td><td>{u.role}</td><td>{u.is_active ? "active" : "deactivated"}</td>
                    <td className="space-x-1 text-right">
                      {u.id !== me.id && (u.is_active ? (
                        <button type="button" className={small} onClick={() => run(() => accounts.deactivate(u.id))}>Deactivate</button>
                      ) : (
                        <button type="button" className={small} onClick={() => run(() => accounts.activate(u.id))}>Activate</button>
                      ))}
                      {u.is_active && (
                        <button type="button" className={small} onClick={() => run(async () => {
                          const r = await accounts.resetCode(u.id);
                          setShown({ code: r.code, page: "reset-password", label: `Password reset code for ${u.email}`, delivery: r.delivery });
                        })}>Reset code</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Assessments and members" subtitle="An assessment from before accounts has no owner until you assign one. You see titles and members, not answer sheets or marks." />
          <CardBody>
            <ul className="divide-y divide-slate-100">
              {assessments.map((a) => (
                <li key={a.id} className="py-2">
                  <button type="button" className="text-left text-sm font-medium text-slate-800 hover:underline"
                    onClick={() => setOpen(open === a.id ? "" : a.id)} aria-expanded={open === a.id}>
                    {a.title} <span className="text-xs font-normal text-slate-500">· {a.subject} · {a.status}</span>
                  </button>
                  {open === a.id && <div className="mt-2"><MembersPanel assessmentId={a.id} as="admin" /></div>}
                </li>
              ))}
              {assessments.length === 0 && <li className="py-2 text-xs text-slate-500">No assessments.</li>}
            </ul>
          </CardBody>
        </Card>
      </div>
    </AppShell>
  );
}
