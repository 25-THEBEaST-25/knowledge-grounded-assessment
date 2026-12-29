/** A bar beside its number, which is always written: the bar adds nothing a screen reader needs. One hue for magnitude; the
 * whole length of the track is the maximum. */
export function Bar({ value, max, className = "" }: { value: number; max: number; className?: string }) {
  const width = max > 0 ? Math.max(0, Math.min(100, (100 * value) / max)) : 0;
  return (
    <span aria-hidden="true" className={`block h-3 w-full min-w-8 rounded-r bg-slate-100 ${className}`}>
      {width > 0 && <span className="block h-full rounded-r bg-indigo-600 print:border print:border-indigo-600" style={{ width: `${width}%` }} />}
    </span>
  );
}
