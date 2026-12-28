"use client";

import Link from "next/link";
import { LogIn, RefreshCw, UserCheck } from "lucide-react";
import { Card, CardBody } from "./ui/Card";
import { loadMe, useAccount } from "../lib/session";

/** The server did not say who is signed in. Not "signed out": the session is probably still open. */
export function NoAnswer() {
  return (
    <p role="alert" className="flex flex-wrap items-center gap-2 text-sm text-slate-700" data-testid="no-answer">
      SNAPTIX cannot be reached right now. You may still be signed in.
      <button type="button" className="inline-flex items-center gap-1 font-semibold text-indigo-700 hover:underline" onClick={() => void loadMe(true)}>
        <RefreshCw size={14} aria-hidden="true" /> Try again
      </button>
    </p>
  );
}

/** Who is signed in on a workflow page, or a way to sign in. The server decides what the account may do; this only
 * says so. */
export function SessionBar({ role }: { role: "faculty" | "student" }) {
  const { me, loading, unreachable } = useAccount();
  if (loading) return null;
  if (unreachable) return <Card className="mb-6"><CardBody><NoAnswer /></CardBody></Card>;
  if (!me) {
    return (
      <Card className="mb-6">
        <CardBody>
          <p role="alert" className="flex flex-wrap items-center gap-2 text-sm text-slate-700" data-testid="signed-out">
            <LogIn size={18} className="text-indigo-600" />
            Not signed in. Sign in with your {role} account to continue.
            <Link href="/login" className="font-semibold text-indigo-600 hover:underline">Sign in</Link>
          </p>
        </CardBody>
      </Card>
    );
  }
  const fits = role === "student" ? me.role === "student" : me.role === "faculty";
  return (
    <Card className="mb-6">
      <CardBody>
        <p className="flex items-center gap-2 text-sm text-slate-700" data-testid="signed-in-as">
          <UserCheck size={18} className="text-emerald-600" />
          Signed in as <b>{me.name}</b> ({me.role}{me.roll_no ? `, ${me.roll_no}` : ""}).
        </p>
        {!fits && (
          <p role="alert" className="mt-2 text-xs text-amber-800">
            This page is for {role} accounts; the server will refuse what your account may not do.
          </p>
        )}
      </CardBody>
    </Card>
  );
}
