"use client";

import { useState } from "react";
import { useAccount } from "./session";

/** What was typed for one answer and not sent yet. `textOf`: the answer text a correction was started from; it is dropped when
 * the sheet was read again since. */
export interface Draft { marks: string | null; comment: string; text: string | null; textOf: string }
export const NO_DRAFT: Draft = { marks: null, comment: "", text: null, textOf: "" };
export const isDraft = (d?: Draft) => !!d && (d.marks !== null || !!d.comment.trim() || d.text !== null);

type Drafts = Record<string, Draft>; // by answer
/** By account and sheet, in memory only: opening another page of the site and coming back keeps them, and nothing of a
 * student's work stays in the browser once the tab is closed. Another account in the same tab never sees them. */
const kept = new Map<string, Drafts>();

const ask = (e: BeforeUnloadEvent) => e.preventDefault(); // closing or reloading the tab would lose them

function keep(key: string, drafts: Drafts) {
  if (Object.values(drafts).some(isDraft)) kept.set(key, drafts);
  else kept.delete(key);
  window.removeEventListener("beforeunload", ask);
  if (kept.size > 0) window.addEventListener("beforeunload", ask);
}

/** The unsent marks, comments and corrections of one answer sheet, and a way to change those of one answer. */
export function useDrafts(sheet: string): [Drafts, (answer: string, change: Partial<Draft>) => void] {
  const { me } = useAccount();
  const key = me ? `${me.id} ${sheet}` : "";
  const [, redraw] = useState(0);
  const drafts = kept.get(key) ?? {};
  return [drafts, (answer, change) => {
    if (!key) return;
    const now = kept.get(key) ?? {};
    keep(key, { ...now, [answer]: { ...(now[answer] ?? NO_DRAFT), ...change } });
    redraw((n) => n + 1);
  }];
}
