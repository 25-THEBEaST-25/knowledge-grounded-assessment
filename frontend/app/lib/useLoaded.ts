/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/** What `read` answers, read again whenever it changes (keep it in useCallback). While a new answer is on its way the last one
 * stays, so a page does not jump; a slow earlier answer never replaces a later one. After a failure there is only the error. */
export function useLoaded<T>(read: () => Promise<T>) {
  const [state, setState] = useState<{ data: T | null; error: string; loading: boolean }>({ data: null, error: "", loading: true });
  const asked = useRef(0);
  const load = useCallback(async () => {
    const mine = ++asked.current;
    setState((s) => ({ ...s, loading: true }));
    let next: { data: T | null; error: string };
    try {
      next = { data: await read(), error: "" };
    } catch (e) {
      next = { data: null, error: e instanceof Error ? e.message : "This could not be loaded." };
    }
    if (mine === asked.current) setState({ ...next, loading: false });
  }, [read]);
  useEffect(() => { void load(); }, [load]);
  return { ...state, reload: load };
}
