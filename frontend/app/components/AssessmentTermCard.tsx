"use client";

import { useState } from "react";
import { coursePlans, termText, type Term } from "../lib/coursePlans";
import { TermForm } from "./TermForm";
import { Card, CardBody, CardHeader } from "./ui/Card";

/** The term of one assessment. It decides which course plans count it, and nothing else. */
export function AssessmentTermCard({ assessmentId, term, owner, onSaved }: { assessmentId: string; term: Term; owner: boolean; onSaved: () => void }) {
  const [message, setMessage] = useState<{ text: string; refused: boolean } | null>(null);
  return (
    <Card className="mb-6">
      <CardHeader title="Term" subtitle="Which course plans count this assessment. Marks, questions and results do not depend on it." />
      <CardBody>
        {owner ? (
          <TermForm key={JSON.stringify([term.academic_year, term.semester])} term={term} label="Term of this assessment" onSave={async (next) => {
            setMessage(null);
            try {
              const saved = await coursePlans.setAssessmentTerm(assessmentId, next);
              setMessage({ text: `Saved: ${termText(saved)}.`, refused: false });
              onSaved();
            } catch (e) {
              setMessage({ text: e instanceof Error ? e.message : "The term was not saved.", refused: true });
            }
          }} />
        ) : <p className="text-sm text-slate-700">{termText(term)}</p>}
        <p role={message?.refused ? "alert" : "status"} className={`text-sm ${message ? "mt-2" : ""} ${message?.refused ? "text-rose-700" : "text-emerald-800"}`}>{message?.text}</p>
      </CardBody>
    </Card>
  );
}
