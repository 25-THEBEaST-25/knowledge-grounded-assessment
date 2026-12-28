import { useEffect } from "react";

/** The name of the page in the browser's tab and history. No student's name or roll number: the history of a shared computer keeps it. */
export function useTitle(title: string) {
  useEffect(() => { document.title = `${title} · SNAPTIX`; }, [title]);
}
