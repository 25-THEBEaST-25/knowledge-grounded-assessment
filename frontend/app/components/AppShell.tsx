"use client";

import { useEffect, useRef, useState } from "react";
import { Menu, X } from "lucide-react";
import { AccountMenu } from "./AccountMenu";
import { AppSidebar } from "./AppSidebar";
import type { Role } from "../lib/session";
import { PageTitle } from "./PageTitle";

/** The page frame: the sidebar (a drawer below the md breakpoint), a header with the title, and the content. Printed, only the
 * title and the content are left, and nothing clips them at the end of a sheet of paper. */
export function AppShell({
  role,
  title,
  tabTitle,
  subtitle,
  action,
  children,
}: {
  role: Role;
  title: string;
  /** For the browser's tab, where the title names a person. */
  tabTitle?: string;
  subtitle?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDialogElement>(null);

  // A modal dialog keeps the focus inside, closes with Escape and gives the focus back to the button.
  useEffect(() => {
    if (!open) return;
    const dialog = menu.current;
    dialog?.showModal();
    const wide = window.matchMedia("(min-width: 768px)"); // there the sidebar is beside the page
    const close = () => setOpen(false);
    wide.addEventListener("change", close);
    return () => {
      wide.removeEventListener("change", close);
      dialog?.close();
    };
  }, [open]);

  return (
    <div className="flex min-h-screen bg-slate-50 print:block print:min-h-0 print:bg-white">
      <PageTitle of={tabTitle ?? title} />
      <div className="sticky top-0 hidden h-screen md:block print:hidden">
        <AppSidebar role={role} />
      </div>
      <dialog ref={menu} aria-label="Menu" onClose={() => setOpen(false)}
        className="fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none bg-transparent p-0 backdrop:bg-slate-900/50 open:flex">
        {open && (<>
          <div className="h-full">
            <AppSidebar role={role} onNavigate={() => setOpen(false)} />
          </div>
          <button
            type="button"
            aria-label="Close menu"
            className="flex flex-1 items-start justify-end"
            onClick={() => setOpen(false)}
          >
            <X className="mr-4 mt-4 text-white" size={22} aria-hidden="true" />
          </button>
        </>)}
      </dialog>
      <div className="flex min-w-0 flex-1 flex-col print:block">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-4 sm:px-8 sm:py-5 print:p-0 print:pb-3">
          <div className="flex min-w-0 items-start gap-3">
            <button
              type="button"
              aria-label="Open menu"
              className="mt-0.5 rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50 md:hidden print:hidden"
              onClick={() => setOpen(true)}
            >
              <Menu size={18} />
            </button>
            <div className="min-w-0">
              <h1 className="text-xl font-semibold tracking-tight text-slate-900 sm:text-2xl">{title}</h1>
              {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3 print:hidden">
            {action}
            <AccountMenu />
          </div>
        </header>
        <main className="flex-1 overflow-y-auto px-4 py-6 sm:px-8 sm:py-8 print:overflow-visible print:px-0 print:py-3">{children}</main>
      </div>
    </div>
  );
}
