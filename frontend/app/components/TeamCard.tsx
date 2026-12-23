"use client";

import { useState } from "react";
import { Card, CardBody, CardHeader } from "./ui/Card";
import { MembersPanel } from "./MembersPanel";
import { OneTimeCode } from "./OneTimeCode";
import { accounts, type Delivery } from "../lib/session";

/** On an assessment page, for accounts: your role, the members, and (owners) inviting a student whose answer sheet is
 * in this assessment to register. The server decides each of these again. */
export function TeamCard({ assessmentId, owner, canPublish }: { assessmentId: string; owner: boolean; canPublish: boolean }) {
  const [roll, setRoll] = useState("");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState<{ code: string; label: string; delivery?: Delivery } | null>(null);
  const [error, setError] = useState("");

  return (
    <Card className="mb-6">
      <CardHeader
        title="Team"
        subtitle={owner
          ? "You own this assessment: add graders, choose who may publish, and invite your students."
          : `You grade this assessment${canPublish ? " and may publish results" : "; publishing is for the owner and graders they allow"}.`}
      />
      <CardBody>
        <MembersPanel assessmentId={assessmentId} as={owner ? "owner" : "member"} />
        {owner && (
          <form
            className="mt-4 flex flex-wrap items-end gap-2 border-t border-slate-100 pt-4"
            onSubmit={async (e) => {
              e.preventDefault();
              setError("");
              setCode(null);
              try {
                const inv = await accounts.createInvite({
                  role: "student", roll_no: roll.trim(), assessment_id: assessmentId,
                  ...(email.trim() ? { email: email.trim() } : {}),
                });
                setCode({ code: inv.code ?? "", label: `Invitation for roll number ${inv.roll_no}`, delivery: inv.delivery });
                setRoll("");
                setEmail("");
              } catch (err) {
                setError(err instanceof Error ? err.message : "The invitation was refused.");
              }
            }}
          >
            <label className="text-xs text-slate-500">Invite a student: roll number
              <input aria-label="Student invitation roll number" className="mt-1 block rounded-md border border-slate-300 px-2 py-1 text-sm"
                required value={roll} onChange={(e) => setRoll(e.target.value)} />
            </label>
            <label className="text-xs text-slate-500">Their email (recommended)
              <input aria-label="Student invitation email" className="mt-1 block w-60 rounded-md border border-slate-300 px-2 py-1 text-sm"
                type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            </label>
            <button type="submit" className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700">
              Create student invitation
            </button>
            <p className="w-full text-xs text-slate-500">For a roll number on this assessment&apos;s roster or with an answer sheet here, and in no course you do not own; an administrator can invite anyone.</p>
          </form>
        )}
        {error && <p role="alert" className="mt-2 rounded-lg bg-rose-50 p-2 text-xs text-rose-700">{error}</p>}
        {code && <div className="mt-3"><OneTimeCode code={code.code} page="register" label={code.label} delivery={code.delivery} /></div>}
      </CardBody>
    </Card>
  );
}
