import type { MyAssessment } from "./workflowApi";

/** What a student is told about uploading to one assessment. */
export function uploadsLabel(a: Pick<MyAssessment, "uploads" | "uploads_close_at" | "submissions">): string {
  if (a.submissions.length) return "Received";
  switch (a.uploads) {
    case "open":
      return a.uploads_close_at ? `Open until ${new Date(a.uploads_close_at).toLocaleString()}` : "Open";
    case "deadline_passed":
      return "The deadline has passed";
    case "paused":
      return "Paused";
    case "not_ready":
      return "Not open yet";
    default:
      return "Uploads are not open";
  }
}

/** The explanation of a pause, for the student. */
export function pauseText(a: Pick<MyAssessment, "uploads_close_at" | "uploads_wait_for_questions">): string {
  const why = a.uploads_wait_for_questions
    ? "Uploads are paused while the questions are hidden."
    : "Uploads are paused while your faculty updates the marking material.";
  return a.uploads_close_at ? `${why} Your deadline will be moved by the time lost.` : why;
}
