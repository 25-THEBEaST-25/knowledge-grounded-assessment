"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { LogIn, LogOut, ShieldCheck, UserRound } from "lucide-react";
import { logout, useAccount } from "../lib/session";

/** Header control: who is signed in, with Account, Admin and Sign out; or a Sign in link. */
export function AccountMenu() {
  const { me, loading } = useAccount();
  const router = useRouter();
  if (loading) return null;
  const link = "flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50";
  if (!me) {
    return (
      <Link href="/login" className={link}>
        <LogIn size={14} /> Sign in
      </Link>
    );
  }
  return (
    <div className="flex items-center gap-2" data-testid="account-menu">
      <span className="hidden text-xs text-slate-500 sm:inline">
        <span className="font-medium text-slate-700">{me.name}</span> · {me.role}
      </span>
      {me.role === "admin" && (
        <Link href="/admin" className={link}>
          <ShieldCheck size={14} /> Admin
        </Link>
      )}
      <Link href="/account" className={link}>
        <UserRound size={14} /> Account
      </Link>
      <button
        type="button"
        className={link}
        onClick={async () => {
          await logout();
          router.push("/login");
        }}
      >
        <LogOut size={14} /> Sign out
      </button>
    </div>
  );
}
