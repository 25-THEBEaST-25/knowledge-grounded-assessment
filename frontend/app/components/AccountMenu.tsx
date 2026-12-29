"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LogIn, LogOut, ShieldCheck, UserRound } from "lucide-react";
import { logout, useAccount } from "../lib/session";

/** Header control: who is signed in, with Account, Admin and Sign out; or a Sign in link. */
export function AccountMenu() {
  const { me, loading, unreachable } = useAccount();
  const router = useRouter();
  const [error, setError] = useState("");
  if (loading || unreachable) return null; // SessionBar says it
  const link = "flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50";
  if (!me) {
    return (
      <Link href="/login" className={link}>
        <LogIn size={14} /> Sign in
      </Link>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="account-menu">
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
          setError("");
          try {
            await logout();
            router.push("/login");
          } catch (e) {
            setError(`You are still signed in. ${e instanceof Error ? e.message : ""}`);
          }
        }}
      >
        <LogOut size={14} /> Sign out
      </button>
      {error && <p role="alert" className="w-full text-xs text-rose-700">{error}</p>}
    </div>
  );
}
