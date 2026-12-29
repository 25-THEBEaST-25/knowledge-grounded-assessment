/** The name of the page in the browser's tab and history (React moves it to the head). No student's name or roll number: the
 * history of a shared computer keeps it. Every page has exactly one; app/layout.tsx sets none, which would win over it. */
export function PageTitle({ of }: { of: string }) {
  return <title>{`${of} · SNAPTIX`}</title>;
}
