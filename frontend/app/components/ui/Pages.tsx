export function Pages({ page, size, total, onPage, what }: { page: number; size: number; total: number; onPage: (page: number) => void; what: string }) {
  const last = Math.max(1, Math.ceil(total / size));
  if (last === 1 && page === 1) return null;
  const button = "rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50";
  return (
    <nav aria-label={`Pages of ${what}`} className="mt-3 flex flex-wrap items-center gap-3 text-sm text-slate-600">
      <button type="button" className={button} disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span role="status">Page {page} of {last}, {total} in all</span>
      <button type="button" className={button} disabled={page >= last} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  );
}
