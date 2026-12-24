/** Day and time without seconds, in the reader's own time zone. */
export function when(ts) {
  return ts
    ? new Date(ts * 1000).toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
}

/** Which sentence explains Gemini's state: [locale key, values]. */
export function quotaText(quota, autoResume) {
  if (quota.open) return ["dp_q_open", { at: when(quota.resets_at) }];
  if (quota.why === "no_key") return ["dp_q_no_key", {}];
  const at = { at: when(quota.until) };
  if (quota.why === "own_limit") return ["dp_q_own", at];
  return [autoResume ? "dp_q_google" : "dp_q_google_hand", at];
}

/** A typed number of episodes, kept within what the studio accepts. */
export function perDay(text) {
  return Math.min(20, Math.max(1, Math.round(Number(text)) || 1));
}
