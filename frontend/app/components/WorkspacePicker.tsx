/* eslint-disable react-hooks/set-state-in-effect -- the list is fetched after mount */
"use client";

import { useEffect, useState } from "react";
import { FolderLock } from "lucide-react";
import { Card, CardBody } from "./ui/Card";
import { accounts, useAccount, type AssessmentRow } from "../lib/session";
import { setWorkspace, workspace } from "../lib/workspace";

/** With an account, the older tools work on one of the account's own assessments; the server checks it. Shown only to
 * a signed-in faculty account; with the shared key these tools work as before. */
export function WorkspacePicker({ need = "grade" }: { need?: "grade" | "manage" }) {
  const { me } = useAccount();
  const [rows, setRows] = useState<AssessmentRow[] | null>(null);
  const [chosen, setChosen] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (me?.role !== "faculty") return;
    setChosen(workspace());
    accounts.assessments().then(setRows, (e) => setError(e instanceof Error ? e.message : "Could not load your assessments."));
  }, [me]);

  if (me?.role !== "faculty") return null;
  const usable = (rows ?? []).filter((r) => need === "grade" || r.my_role === "owner");
  return (
    <Card className="mb-6">
      <CardBody>
        <label className="flex flex-wrap items-center gap-3 text-sm text-slate-700">
          <FolderLock size={18} className="text-slate-500" />
          <span className="font-medium">Assessment for this work</span>
          <select
            aria-label="Assessment for this work"
            className="min-w-64 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
            value={chosen}
            onChange={(e) => {
              setChosen(e.target.value);
              setWorkspace(e.target.value);
            }}
          >
            <option value="">Choose…</option>
            {usable.map((r) => (
              <option key={r.id} value={r.id}>
                {r.title} ({r.my_role})
              </option>
            ))}
          </select>
        </label>
        <p className="mt-2 text-xs text-slate-500">
          {need === "manage"
            ? "Material work needs an assessment you own."
            : "Evaluation needs an assessment you own or grade."}{" "}
          Results and approved material stay with that assessment and its members.
        </p>
        {error && <p role="alert" className="mt-2 text-xs text-rose-700">{error}</p>}
        {rows !== null && usable.length === 0 && (
          <p className="mt-2 text-xs text-amber-700">You have no assessment for this yet. Create one under Workflow (Live).</p>
        )}
      </CardBody>
    </Card>
  );
}
