"use client";

import { useEffect, useRef, useState } from "react";
import { codeLink, type Delivery } from "../lib/session";

/** A code the server shows once: with a link that fills it in, and a copy button. Hand it over privately. */
const DELIVERY: Partial<Record<Delivery, string>> = {
  emailed: "It was also emailed to the address on the invitation.",
  failed: "Emailing it failed: hand it over yourself.",
};

export function OneTimeCode({ code, page, label, delivery, focus = false }: {
  code: string; page: "register" | "reset-password"; label: string; delivery?: Delivery;
  /** Move there: it can appear far above the button that made it, and is shown only once. */ focus?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const link = codeLink(page, code);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (focus) box.current?.focus(); }, [focus]);
  return (
    <div ref={box} tabIndex={-1} role="group" aria-label={label} className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm" data-testid="one-time-code">
      <p className="font-medium text-amber-900">{label}: shown only now</p>
      {delivery && DELIVERY[delivery] && <p className="mt-1 text-xs font-medium text-amber-900" data-testid="code-delivery">{DELIVERY[delivery]}</p>}
      <p className="mt-1 text-xs text-amber-800">
        Give it to the person privately. It is stored only as a hash, so it cannot be shown again; revoke it and make a
        new one if it is lost.
      </p>
      <code className="mt-2 block break-all rounded bg-white px-2 py-1 font-mono text-xs text-slate-800" data-testid="code-value">{code}</code>
      <p className="mt-2 break-all text-xs text-slate-600">Link: <span data-testid="code-link">{link}</span></p>
      <button
        type="button"
        className="mt-2 rounded-lg border border-amber-300 bg-white px-3 py-1 text-xs font-medium text-amber-900 hover:bg-amber-100"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(link);
            setCopied(true);
          } catch {
            setCopied(false);
          }
        }}
      >
        {copied ? "Copied" : "Copy link"}
      </button>
    </div>
  );
}
