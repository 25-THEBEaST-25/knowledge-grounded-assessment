"use client";

import { useEffect, useState } from "react";
import { wf, type InstructionVersion } from "../lib/workflowApi";

/** Every version of the instructions, oldest first, for faculty. A change of `refresh` reloads it. */
export function InstructionHistory({ assessmentId, sheetVersion, refresh }: {
  assessmentId: string;
  /** The version an answer sheet was uploaded for: marked in the list. */
  sheetVersion?: string | null;
  refresh?: unknown;
}) {
  const [rows, setRows] = useState<InstructionVersion[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    wf.instructions(assessmentId)
      .then((r) => { if (alive) { setRows(r); setError(""); } })
      .catch((e) => { if (alive) setError(e instanceof Error ? e.message : "Could not load the earlier instructions."); });
    return () => { alive = false; };
  }, [assessmentId, refresh]);

  if (error) return <p role="alert" className="text-xs text-rose-700">{error}</p>;
  if (rows.length < 2) return null;
  return (
    <details className="text-xs text-slate-600" data-testid="instruction-history">
      <summary className="cursor-pointer font-medium">All {rows.length} versions of the instructions</summary>
      <ol className="mt-2 space-y-2">
        {rows.map((r) => (
          <li key={r.version} className="rounded-md border border-slate-200 bg-white p-2">
            <p className="font-semibold text-slate-800">
              Version {r.version}
              {r.version === 1 ? " (original)" : r.correction ? " (correction)" : ""}
              {r.version === rows.length ? " · current" : ""}
              {sheetVersion && r.version_id === sheetVersion ? " · this sheet" : ""}
            </p>
            <p className="whitespace-pre-line break-words text-slate-700">{r.text || "No instructions"}</p>
            {r.reason && <p className="whitespace-pre-line break-words">Reason: {r.reason}</p>}
            {r.at && <p>{new Date(r.at).toLocaleString()} · {r.by}</p>}
          </li>
        ))}
      </ol>
    </details>
  );
}
