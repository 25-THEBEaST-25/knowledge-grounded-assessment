/** "66.7%", at most one decimal. For display only: the server has compared before it rounded. Just below a `limit` it shows more
 * decimals: "70%, not reached" with a target of 70 would contradict itself. */
export function percentText(percent: number, ...limits: (number | null)[]): string {
  for (const digits of [1, 2, 3]) {
    const shown = Number(percent.toFixed(digits));
    if (!limits.some((limit) => limit !== null && percent < limit && shown >= limit)) return `${shown}%`;
  }
  return `${percent}%`;
}

/** "1 question", "3 questions". */
export const counted = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
