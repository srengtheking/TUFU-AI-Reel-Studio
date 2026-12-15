// Shared polling stores. Each address is fetched once however many components show it, stops while the tab is hidden and
// stops completely when nothing on screen uses it.
import { useSyncExternalStore } from "react";
import { api, isActive } from "../api.js";

const stores = new Map();

function createStore(path, interval, reduce) {
  let state = { data: null, error: null, at: 0 };
  let timer;
  let busy = false;
  let again = false;
  const subs = new Set();
  const emit = (next) => {
    state = next;
    subs.forEach((f) => f());
  };
  const wait = () =>
    typeof interval === "function" ? interval(state.data) : interval;
  const plan = () => {
    clearTimeout(timer);
    if (subs.size && !document.hidden)
      timer = setTimeout(load, state.error ? Math.max(wait(), 5000) : wait());
  };
  async function load() {
    if (busy) {
      again = true; // something changed while the answer was on its way: ask once more
      return;
    }
    busy = true;
    try {
      const d = await api(path);
      emit({
        data: reduce ? reduce(state.data, d) : d,
        error: null,
        at: Date.now(),
      });
    } catch (error) {
      emit({ ...state, error });
    } finally {
      busy = false;
      if (again) {
        again = false;
        load();
      } else plan();
    }
  }
  const onVisible = () => (document.hidden ? clearTimeout(timer) : load());
  return {
    subscribe(f) {
      subs.add(f);
      if (subs.size === 1) {
        document.addEventListener("visibilitychange", onVisible);
        load();
      }
      return () => {
        subs.delete(f);
        if (!subs.size) {
          clearTimeout(timer);
          document.removeEventListener("visibilitychange", onVisible);
        }
      };
    },
    get: () => state,
    refresh: load,
  };
}

/** {data, error, at, refresh} of a GET address, refreshed every ``interval`` ms (a number, or a function of the data). */
export function useLive(path, interval = 10000, reduce) {
  let s = stores.get(path);
  if (!s) stores.set(path, (s = createStore(path, interval, reduce)));
  const state = useSyncExternalStore(s.subscribe, s.get);
  return { ...state, refresh: s.refresh };
}
export const refreshLive = (path) => stores.get(path)?.refresh();

const HISTORY = 60;
const push = (list, v) => [...(list || []), v].slice(-HISTORY);
export const useMetrics = () =>
  useLive("/api/system/metrics", 3000, (prev, d) => ({
    ...d,
    history: {
      cpu: push(prev?.history.cpu, d.cpu.load_pct),
      memory: push(prev?.history.memory, d.memory.used_pct),
      gpu: push(prev?.history.gpu, d.gpu?.load_pct ?? null),
      disk: push(prev?.history.disk, d.disk.used_pct),
    },
  }));
export const useOverview = () => useLive("/api/overview", 15000);
export const useRecentJobs = () =>
  useLive("/api/jobs?limit=30", (d) => (d?.items.some(isActive) ? 2000 : 8000));
export const useCapabilities = () => useLive("/api/capabilities", 60000);
