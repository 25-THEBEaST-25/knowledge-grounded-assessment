"use client";

import { useState } from "react";
import { Menu, X } from "lucide-react";
import { AccountMenu } from "./AccountMenu";
import { AppSidebar } from "./AppSidebar";
import type { Role } from "../lib/session";

/** The page frame: the sidebar (a drawer below the md breakpoint), a header with the title, and the content. */
export function AppShell({
  role,
  title,
  subtitle,
  action,
  children,
}: {
  role: Role;
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);

  return (
    <div className="flex min-h-screen bg-slate-50">
      <div className="sticky top-0 hidden h-screen md:block">
        <AppSidebar role={role} />
      </div>
      {open && (
        <div className="fixed inset-0 z-40 flex md:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="h-full">
            <AppSidebar role={role} onNavigate={() => setOpen(false)} />
          </div>
          <button
            type="button"
            aria-label="Close menu"
            className="flex-1 bg-slate-900/50"
            onClick={() => setOpen(false)}
          >
            <X className="ml-auto mr-4 mt-4 text-white" size={22} />
          </button>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-4 sm:px-8 sm:py-5">
          <div className="flex min-w-0 items-start gap-3">
            <button
              type="button"
              aria-label="Open menu"
              className="mt-0.5 rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50 md:hidden"
              onClick={() => setOpen(true)}
            >
              <Menu size={18} />
            </button>
            <div className="min-w-0">
              <h1 className="text-xl font-semibold tracking-tight text-slate-900 sm:text-2xl">{title}</h1>
              {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {action}
            <AccountMenu />
          </div>
        </header>
        <main className="flex-1 overflow-y-auto px-4 py-6 sm:px-8 sm:py-8">{children}</main>
      </div>
    </div>
  );
}
