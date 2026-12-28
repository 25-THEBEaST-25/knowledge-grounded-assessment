import { BellRing } from "lucide-react";
import { Card, CardBody, CardHeader } from "./ui/Card";
import type { StudentNotice } from "../lib/workflowApi";

/** What happened, in the student's words. The reason below it is the faculty's own text. */
function describe(n: StudentNotice): string {
  switch (n.kind) {
    case "questions_hidden":
      return "Your faculty has hidden the questions you could see. Answer sheets, marks and results you already have are not affected."
        + (n.details.deadline_moves ? " Your deadline will be moved by the time they are hidden." : "");
    case "instructions_corrected":
      return "Your faculty has corrected the instructions. An answer sheet you have already submitted is kept as it is.";
    case "uploads_paused":
      return "Uploads are paused while your faculty updates the marking material. An answer sheet you have already submitted is safe."
        + (n.details.deadline ? " Your deadline will be moved by the time lost." : "");
    case "uploads_resumed":
      return "Uploads are open again."
        + (n.details.deadline ? ` ${n.details.moved ? "Your new deadline" : "The deadline"} is ${new Date(n.details.deadline).toLocaleString()}.` : "");
    case "replacement_permitted":
      return (n.details.requested ? "Your faculty asks you to send a new answer sheet." : "You may send a new answer sheet.")
        + ` You can upload it once, until ${new Date(n.details.deadline ?? "").toLocaleString()}. It then counts instead of your`
        + " earlier one, which is kept. If you send none, the earlier one counts.";
    case "replacement_withdrawn":
      return "You can no longer send a new answer sheet. The one you submitted counts.";
    case "replacement_paused":
      return "You cannot send your new answer sheet at the moment, because your faculty is changing the assessment. Your deadline will be moved by the time lost.";
    case "replacement_resumed":
      return `You can send your new answer sheet again, until ${new Date(n.details.deadline ?? "").toLocaleString()}.`;
    case "result_unpublished":
      return "Your faculty has taken your result back to correct it. Your answer sheet and its marks are kept. You will see your result"
        + " again when your faculty publishes it.";
    case "removed":
      return n.details.submitted
        ? "Your faculty has removed you from the student list. Your answer sheet, its marks and your result are kept, and you can still see them."
          + (n.details.replacement_withdrawn ? " You can no longer send a new answer sheet." : "")
        : "Your faculty has removed you from the student list. You can no longer open this assessment or upload an answer sheet.";
    default:
      return "Your faculty has changed this assessment.";
  }
}

export function StudentNotices({ notices, withTitle = true }: { notices: StudentNotice[]; withTitle?: boolean }) {
  if (notices.length === 0) return null;
  return (
    <Card className={withTitle ? "mb-6" : ""}>
      <CardHeader title={<span className="inline-flex items-center gap-2"><BellRing size={16} aria-hidden /> Messages from your faculty</span>} />
      <CardBody>
        <ul className="divide-y divide-slate-100 text-sm" data-testid="notices">
          {notices.map((n) => (
            <li key={n.id} className="py-3">
              {withTitle && <p className="font-medium text-slate-800">{n.assessment}</p>}
              <p className="text-slate-700">{describe(n)}</p>
              {n.kind === "instructions_corrected" && (
                <dl className="mt-1 space-y-1 break-words text-slate-700">
                  <div><dt className="inline font-semibold">Before: </dt><dd className="inline whitespace-pre-line">{n.details.from || "No instructions"}</dd></div>
                  <div><dt className="inline font-semibold">Now: </dt><dd className="inline whitespace-pre-line">{n.details.to}</dd></div>
                </dl>
              )}
              {n.reason && <p className="mt-1 whitespace-pre-line break-words text-slate-700"><b>{n.kind === "result_unpublished" ? "Message" : "Reason"}:</b> {n.reason}</p>}
              <p className="mt-1 text-xs text-slate-500">{new Date(n.at).toLocaleString()}</p>
            </li>
          ))}
        </ul>
      </CardBody>
    </Card>
  );
}
