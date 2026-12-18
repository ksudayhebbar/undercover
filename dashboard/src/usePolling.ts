import { useEffect, useState } from "react";
import { getJson } from "./api";

export const POLL_MS = 2000;

export interface Polled<T> {
  data: T | undefined;
  error: string | undefined;
}

export function usePolling<T>(path: string): Polled<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    let live = true;
    const load = () => {
      getJson<T>(path)
        .then((found) => {
          if (live) {
            setData(found);
            setError(undefined);
          }
        })
        .catch((reason: unknown) => {
          if (live) setError(String(reason));
        });
    };
    load();
    const timer = setInterval(load, POLL_MS);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [path]);

  return { data, error };
}
