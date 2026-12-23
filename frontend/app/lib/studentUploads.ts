import type { MyAssessment } from "./workflowApi";

/** What a student is told about uploading to one assessment. */
export function uploadsLabel(a: Pick<MyAssessment, "uploads" | "uploads_close_at" | "submissions">): string {
  if (a.submissions.length) return "Received";
  switch (a.uploads) {
    case "open":
      return a.uploads_close_at ? `Open until ${new Date(a.uploads_close_at).toLocaleString()}` : "Open";
    case "deadline_passed":
      return "The deadline has passed";
    case "not_ready":
      return "Not open yet";
    default:
      return "Uploads are not open";
  }
}
