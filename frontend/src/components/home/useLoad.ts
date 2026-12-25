"use client";

import { useCallback, useEffect, useState } from "react";

export interface Load<T> {
  data: T | null;
  /** Set when the last try failed; `data` keeps what was there before it. */
  failed: boolean;
  reload: () => void;
}

/**
 * V55: one card's data. Waits for `key` (the household), loads again when it
 * changes or on reload(), and ignores an answer that comes too late.
 * `fetcher` must be a stable function.
 */
export function useLoad<T>(fetcher: () => Promise<T>, key: unknown): Load<T> {
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  const [round, setRound] = useState(0);
  useEffect(() => {
    if (!key) return;
    let cancelled = false;
    fetcher().then(
      (x) => {
        if (cancelled) return;
        setData(x);
        setFailed(false);
      },
      () => {
        if (!cancelled) setFailed(true);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [fetcher, key, round]);
  const reload = useCallback(() => {
    setFailed(false); // so a card that didn't load shows that it is trying again
    setRound((n) => n + 1);
  }, []);
  return { data, failed, reload };
}
