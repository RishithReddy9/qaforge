"use client";
import { useEffect, useState } from "react";
import { get } from "./api";

/** GET a JSON endpoint once (and again on demand via `load`). */
export function useLoad<T = any>(path: string, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => get<T>(path).then((d) => { setData(d); setError(null); }).catch((e) => setError(String(e.message || e)));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, deps);
  return { data, error, load };
}
