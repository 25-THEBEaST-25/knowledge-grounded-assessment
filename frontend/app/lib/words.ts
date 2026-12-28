/** "66.7%", at most one decimal. For display only: the server has compared before it rounded. */
export const percentText = (percent: number) => `${Math.round(percent * 10) / 10}%`;

/** "1 question", "3 questions". */
export const counted = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
