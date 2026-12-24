/** "1:02:03", "62:03" or "95.5" in seconds; null when it is not a time. */
export function parseTime(text) {
  const parts = String(text).trim().split(":");
  if (parts.length > 3 || parts.some((x) => !/^\d+(\.\d+)?$/.test(x)))
    return null;
  return parts.reduce((sum, x) => sum * 60 + Number(x), 0);
}

/** All boundaries, with the end of one episode moved to ``at``. ``null`` joins it with the next one. */
export function cutsAfter(parts, id, at) {
  return parts
    .slice(0, -1)
    .map((x) => (x.id === id ? at : x.end))
    .filter((x) => x !== null);
}
