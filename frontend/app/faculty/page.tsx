import { redirect } from "next/navigation";

/** The faculty home is the list of the account's assessments. */
export default function FacultyHome() {
  redirect("/faculty/workflow");
}
