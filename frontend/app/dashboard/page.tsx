import { redirect } from "next/navigation";

// An older address: the home page sends each account to its own portal.
export default function DashboardRedirect() {
  redirect("/");
}
