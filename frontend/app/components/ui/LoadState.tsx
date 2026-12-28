import { Loader2 } from "lucide-react";

/** In place of a part of a page that is still being read, or could not be. */
export function LoadState({ what, error, retry }: { what: string; error: string; retry: () => void }) {
  if (!error) return <p role="status" className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading {what}…</p>;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
      <p role="alert">{error}</p>
      <button type="button" onClick={retry} className="font-semibold text-indigo-700 underline">Try again</button>
    </div>
  );
}
