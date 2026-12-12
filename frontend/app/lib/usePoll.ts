"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { get } from "./api";

/** Fetch a JSON endpoint; re-fetch every `ms` while `active(data)` is true. */
export function usePoll<T = any>(path: string | null, ms = 2500, active: (d: T | null) => boolean = () => false) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const activeRef = useRef(active);
  activeRef.current = active;

  const load = useCallback(async () => {
    if (!path) return;
    try {
      setData(await get<T>(path));
      setError(null);
    } catch (e: any) {
      setError(String(e.message || e));
    }
  }, [path]);

  useEffect(() => {
    if (!path) return;
    load();
    const t = setInterval(() => {
      if (activeRef.current(dataRef.current)) load();
    }, ms);
    return () => clearInterval(t);
  }, [load, ms, path]);

  const dataRef = useRef<T | null>(null);
  dataRef.current = data;
  return { data, error, reload: load };
}
