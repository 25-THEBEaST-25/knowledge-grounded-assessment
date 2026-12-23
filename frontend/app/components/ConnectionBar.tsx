/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { KeyRound, UserCheck } from "lucide-react";
import { Card, CardBody } from "./ui/Card";
import { useAccount } from "../lib/session";
import { loadConn, saveConn, wf, type Conn } from "../lib/workflowApi";

/** Signed in with an account: who, and that no key is used. Otherwise the shared-key connection (until the keys are
 * removed), stored only in this browser. */
export function ConnectionBar({ role, onChange }: { role: "faculty" | "student"; onChange?: () => void }) {
  const [conn, setConn] = useState<Conn | null>(null);
  const [status, setStatus] = useState("");
  const { me, loading } = useAccount();

  useEffect(() => {
    setConn(loadConn());
  }, []);

  if (loading || !conn) return null;
  if (me) {
    const fits = role === "student" ? me.role === "student" : me.role === "faculty";
    return (
      <Card className="mb-6">
        <CardBody>
          <p className="flex items-center gap-2 text-sm text-slate-700" data-testid="signed-in-as">
            <UserCheck size={18} className="text-emerald-600" />
            Signed in as <b>{me.name}</b> ({me.role}{me.roll_no ? `, ${me.roll_no}` : ""}). No API key is used.
          </p>
          {!fits && (
            <p role="alert" className="mt-2 text-xs text-amber-700">
              This page is for {role} accounts; the server will refuse what your account may not do.
            </p>
          )}
        </CardBody>
      </Card>
    );
  }
  const set = (patch: Partial<Conn>) => setConn({ ...conn, ...patch });
  const input = "w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm";

  async function save() {
    if (!conn) return;
    saveConn(conn);
    setStatus("Checking…");
    try {
      if (role === "faculty") await wf.list();
      else await wf.myResults();
      setStatus("Connected ✓");
    } catch (e) {
      setStatus(e instanceof Error ? e.message : "Failed");
    }
    onChange?.(); // also after a refusal: the page must not keep showing the previous connection's data
  }

  return (
    <Card className="mb-6">
      <CardBody>
        <div className="flex flex-wrap items-end gap-3">
          <KeyRound size={18} className="mb-2 text-slate-500" />
          {role === "faculty" ? (
            <>
              <label className="min-w-48 flex-1 text-xs text-slate-500">Faculty API key
                <input type="password" className={input} value={conn.facultyKey} onChange={(e) => set({ facultyKey: e.target.value })} />
              </label>
              <label className="min-w-40 text-xs text-slate-500">Reviewer name (audit trail)
                <input className={input} value={conn.reviewer} onChange={(e) => set({ reviewer: e.target.value })} />
              </label>
            </>
          ) : (
            <>
              <label className="min-w-48 flex-1 text-xs text-slate-500">Student API key
                <input type="password" className={input} value={conn.studentKey} onChange={(e) => set({ studentKey: e.target.value })} />
              </label>
              <label className="min-w-40 text-xs text-slate-500">Roll number
                <input className={input} value={conn.roll} onChange={(e) => set({ roll: e.target.value })} />
              </label>
            </>
          )}
          <button onClick={save} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
            Connect
          </button>
          {status && <span className="pb-2 text-xs text-slate-600">{status}</span>}
        </div>
        <p className="mt-2 text-xs text-slate-400">
          Demo-grade auth: the key is kept in this browser only and sent as a Bearer token to your backend.{" "}
          <Link href="/login" className="font-medium text-indigo-600 hover:underline">Sign in with your account instead</Link>.
        </p>
      </CardBody>
    </Card>
  );
}
