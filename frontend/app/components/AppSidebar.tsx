"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ChartColumn,
  ClipboardList,
  GraduationCap,
  LayoutDashboard,
  Map,
  ScanText,
  ShieldCheck,
  Target,
  UserRound,
} from "lucide-react";
import { useAccount, type Role } from "../lib/session";

interface NavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ size?: number; strokeWidth?: number }>;
}

/** Every link opens a page backed by the real API. The server decides what each account may do there. */
const NAV: Record<Role, NavItem[]> = {
  faculty: [
    { label: "Assessments", href: "/faculty/workflow", icon: ClipboardList },
    { label: "Course plans", href: "/faculty/course-plans", icon: Target },
    { label: "Analytics", href: "/faculty/analytics", icon: ChartColumn },
    { label: "Single-answer check", href: "/faculty/evaluate", icon: ScanText },
    { label: "Account", href: "/account", icon: UserRound },
  ],
  student: [
    { label: "Dashboard", href: "/student", icon: LayoutDashboard },
    { label: "My results", href: "/student/workflow", icon: GraduationCap },
    { label: "Account", href: "/account", icon: UserRound },
  ],
  admin: [
    { label: "Administration", href: "/admin", icon: ShieldCheck },
    { label: "Account", href: "/account", icon: UserRound },
  ],
};

const PORTAL: Record<Role, string> = { faculty: "Faculty", student: "Student", admin: "Administration" };

export function AppSidebar({ role, onNavigate }: { role: Role; onNavigate?: () => void }) {
  const pathname = usePathname();
  const { me } = useAccount();
  // Signed in, the account's own role decides the menu; signed out, the page's role (its links lead to sign-in).
  const shownRole: Role = me?.role ?? role;
  const items = NAV[shownRole];
  const detail = me
    ? me.roll_no ? `Roll No. ${me.roll_no}` : me.role === "admin" ? "Administrator" : "Faculty account"
    : "Not signed in";
  const initials = (me?.name ?? "?")
    .split(/\s+/)
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();

  const isActive = (href: string) =>
    href === "/student" ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-slate-800/60 bg-slate-900 text-slate-200">
      <div className="flex items-center gap-2.5 px-5 py-5">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500 text-sm font-bold text-white">
          SX
        </div>
        <div>
          <p className="text-sm font-semibold leading-tight text-white">SNAPTIX</p>
          <p className="text-[11px] leading-tight text-slate-400">{PORTAL[shownRole]} portal</p>
        </div>
      </div>

      <nav aria-label="Main" className="flex-1 space-y-1 px-3 py-2">
        {items.map((item) => {
          const active = isActive(item.href);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                active ? "bg-indigo-500/15 text-white" : "text-slate-400 hover:bg-slate-800/70 hover:text-slate-100"
              }`}
            >
              <Icon size={18} strokeWidth={2} />
              {item.label}
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-slate-800/60 px-3 py-3">
        <Link
          href="/roadmap"
          onClick={onNavigate}
          className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-slate-400 hover:bg-slate-800/70 hover:text-slate-100"
        >
          <Map size={18} strokeWidth={2} />
          Roadmap &amp; status
        </Link>
      </div>

      <div className="flex items-center gap-3 border-t border-slate-800/60 px-4 py-4" data-testid="sidebar-account">
        <div className="flex h-9 w-9 items-center justify-center rounded-full bg-slate-700 text-sm font-semibold text-white">
          {initials}
        </div>
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-white">{me?.name ?? "Signed out"}</p>
          <p className="truncate text-xs text-slate-400">{detail}</p>
        </div>
      </div>
    </aside>
  );
}
