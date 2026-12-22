/**
 * The older tools (answer evaluation, material ingestion and approval) take an assessment id. With the shared key any
 * text works; with an account the server requires a real assessment the account belongs to (owner, or grader for
 * evaluation). The chosen assessment is remembered for this browser tab only; the server checks it on every request.
 */
"use client";

const KEY = "snaptix.workspace.v1";

export function workspace(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}

export function setWorkspace(id: string): void {
  try {
    if (id) window.sessionStorage.setItem(KEY, id);
    else window.sessionStorage.removeItem(KEY);
  } catch {
    /* storage unavailable: the choice is not remembered */
  }
  window.dispatchEvent(new Event("snaptix-workspace"));
}

export const CHOOSE_WORKSPACE =
  "Signed in with an account: choose one of your assessments in “Assessment for this work” above first.";
