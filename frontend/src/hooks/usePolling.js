import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";

/**
 * Load an API path and refresh it every `every` ms (0 = load once).
 * Polling pauses while the browser tab is hidden and refreshes once when it becomes visible again,
 * so background tabs do not keep the API and SQLite busy.
 * Returns { data, error, reload }.
 */
export function usePolling(path, every = 0) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const alive = useRef(true);
  const reload = useCallback(
    () =>
      api(path)
        .then((d) => {
          if (alive.current) {
            setData(d);
            setError(null);
          }
          return d;
        })
        .catch((e) => {
          if (alive.current) setError(e);
        }),
    [path],
  );
  useEffect(() => {
    alive.current = true;
    reload();
    if (!every) {
      return () => {
        alive.current = false;
      };
    }
    const refresh = () => {
      if (!document.hidden) reload();
    };
    const h = setInterval(refresh, every);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      alive.current = false;
      clearInterval(h);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [reload, every]);
  return { data, error, reload };
}
