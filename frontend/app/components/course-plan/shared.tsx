"use client";

import { useId, useRef } from "react";
import type { Judged } from "../../lib/coursePlans";

export const input =
  "mt-1 block w-full min-w-0 rounded-lg border border-slate-400 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-100 disabled:text-slate-500";
export const primary = "rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50";
const smallShape = "rounded-md border bg-white px-2.5 py-1.5 text-xs font-medium disabled:opacity-50";
export const small = `${smallShape} border-slate-300 text-slate-700 hover:bg-slate-50`;

/** Beside a figure, only when faculty entered a target level. The words say it; the colour repeats them. */
export function AgainstTarget({ of, target }: { of: Judged; target: number | null }) {
  if (target === null || of.gap === null) return null;
  return <span className={`block text-xs ${of.met ? "text-slate-600" : "font-medium text-rose-800"}`}>{of.met ? `Target ${target} reached` : `${of.gap} below the target of ${target}`}</span>;
}

/** Send one change; the page then reads the plan again. `now` shows the change at once. False if it was refused: the page
 * says why. */
export type Save = (write: () => Promise<unknown>, done: string, now?: () => void) => Promise<boolean>;

/** A button that first says what will be lost. The browser's own modal dialog keeps the focus and closes with Escape. */
export function ConfirmButton({ label, name, title, confirm, children, onConfirm }: {
  label: string; /** For screen readers, when several buttons have the same label. */ name?: string;
  title: string; confirm: string; children: React.ReactNode; onConfirm: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useId();
  return (
    <>
      <button type="button" className={`${smallShape} border-rose-200 text-rose-700 hover:bg-rose-50`} aria-label={name} onClick={() => dialog.current?.showModal()}>{label}</button>
      <dialog ref={dialog} aria-labelledby={heading}
        className="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-slate-200 bg-white p-6 text-left text-sm font-normal text-slate-700 shadow-xl backdrop:bg-slate-900/50">
        <h3 id={heading} className="break-words text-base font-semibold text-slate-900">{title}</h3>
        <div className="mt-2 space-y-2 leading-6">{children}</div>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <button type="button" autoFocus className="rounded-lg border border-slate-300 px-4 py-2 font-medium text-slate-700 hover:bg-slate-50"
            onClick={() => dialog.current?.close()}>Cancel</button>
          <button type="button" className="rounded-lg bg-rose-600 px-4 py-2 font-medium text-white hover:bg-rose-700"
            onClick={() => { dialog.current?.close(); onConfirm(); }}>{confirm}</button>
        </div>
      </dialog>
    </>
  );
}
