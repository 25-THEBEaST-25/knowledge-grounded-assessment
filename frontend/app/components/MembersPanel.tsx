/* eslint-disable react-hooks/set-state-in-effect -- the list is fetched after mount */
"use client";

import { useCallback, useEffect, useState } from "react";
import { accounts, type Member } from "../lib/session";

/**
 * Who works on one assessment. Admins assign owners and graders; owners add graders and grant or revoke their right to
 * publish; graders only see the list. The server enforces each of these; this only offers what it would allow.
 */
export function MembersPanel({ assessmentId, as }: { assessmentId: string; as: "admin" | "owner" | "member" }) {
  const [rows, setRows] = useState<Member[] | null>(null);
  const [error, setError] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"owner" | "grader">(as === "admin" ? "owner" : "grader");
  const [publish, setPublish] = useState(false);

  const load = useCallback(async () => {
    try {
      setRows(await accounts.members(assessmentId));
      setError("");
    } catch (e) {
      setRows([]);
      setError(e instanceof Error ? e.message : "Could not load the members.");
    }
  }, [assessmentId]);
  useEffect(() => {
    void load();
  }, [load]);

  async function run(action: () => Promise<unknown>) {
    setError("");
    try {
      await action();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The change was refused.");
    }
  }

  const canEdit = (m: Member) => as === "admin" || (as === "owner" && m.role === "grader");
  const small = "rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50";
  return (
    <div className="space-y-3" data-testid={`members-${assessmentId}`}>
      {error && <p role="alert" className="rounded-lg bg-rose-50 p-2 text-xs text-rose-700">{error}</p>}
      <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label="Members, can be scrolled sideways">
      <table className="w-full min-w-md text-left text-sm">
        <thead className="text-xs text-slate-500">
          <tr><th className="py-1">Member</th><th>Role</th><th>May publish</th><th><span className="sr-only">Actions</span></th></tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {(rows ?? []).map((m) => (
            <tr key={m.user_id}>
              <td className="py-1.5">{m.name} <span className="text-xs text-slate-500">{m.email}{m.is_active ? "" : " (deactivated)"}</span></td>
              <td>{m.role}</td>
              <td>
                {m.role === "grader" && canEdit(m) && (as === "owner" || m.can_publish) ? (
                  <label className="flex items-center gap-1 text-xs">
                    <input type="checkbox" checked={m.can_publish} aria-label={`${m.name} may publish`}
                      onChange={(e) => {
                        const can_publish = e.target.checked;
                        // Shown at once; the reload after the call puts back what the server holds if it refused.
                        setRows((r) => r?.map((x) => (x.user_id === m.user_id ? { ...x, can_publish } : x)) ?? r);
                        void run(() => accounts.setMember(assessmentId, { email: m.email, role: "grader", can_publish }));
                      }} />
                    {m.can_publish ? "yes" : "no"}
                  </label>
                ) : m.can_publish ? "yes" : "no"}
              </td>
              <td className="text-right">
                {canEdit(m) && (
                  <button type="button" className={small} onClick={() => run(() => accounts.removeMember(assessmentId, m.user_id))}>
                    Remove {m.name}
                  </button>
                )}
              </td>
            </tr>
          ))}
          {rows?.length === 0 && <tr><td colSpan={4} className="py-2 text-xs text-slate-500">No members yet: no faculty account can open this assessment.</td></tr>}
        </tbody>
      </table>
      </div>
      {as !== "member" && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void run(async () => {
              await accounts.setMember(assessmentId, { email, role, ...(role === "grader" && as === "owner" ? { can_publish: publish } : {}) });
              setEmail("");
              setPublish(false);
            });
          }}
        >
          <label className="text-xs text-slate-500">Faculty email
            <input className="mt-1 block w-60 rounded-md border border-slate-300 px-2 py-1 text-sm" type="email" required
              value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          {as === "admin" && (
            <label className="text-xs text-slate-500">Role
              <select className="mt-1 block rounded-md border border-slate-300 px-2 py-1 text-sm" value={role}
                onChange={(e) => setRole(e.target.value as "owner" | "grader")}>
                <option value="owner">Owner</option>
                <option value="grader">Grader</option>
              </select>
            </label>
          )}
          {as === "owner" && (
            <label className="flex items-center gap-1 pb-1 text-xs text-slate-600">
              <input type="checkbox" checked={publish} onChange={(e) => setPublish(e.target.checked)} /> may publish results
            </label>
          )}
          <button type="submit" className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700">
            {as === "admin" ? "Add member" : "Add grader"}
          </button>
        </form>
      )}
      {as === "admin" && (
        <p className="text-xs text-slate-500">Only an owner of the assessment can let a grader publish; you can revoke it.</p>
      )}
    </div>
  );
}
