// The script editor of one episode. Pure functions, so they can be tested without a browser.

/** Only what really differs from the saved line stays an edit. */
export function edit(edits, line, patch) {
  const next = { text: line.text, character: line.character, ...edits[line.id], ...patch };
  const rest = { ...edits };
  delete rest[line.id];
  if (next.text === line.text && next.character === line.character) return rest;
  return { ...rest, [line.id]: { ...next, was: edits[line.id]?.was || { text: line.text, character: line.character } } };
}

/** Lines that somebody else changed since they were opened here. Their edits are never written over the newer text. */
export const conflicts = (movie, edits) =>
  Object.entries(edits)
    .filter(([id, x]) => {
      const line = movie.lines.find((l) => l.id === id);
      return !line || line.text !== x.was.text || line.character !== x.was.character;
    })
    .map(([id]) => id);

/** The film document with the new words. Who speaks is saved separately, because that is a decision of a person. */
export const withTexts = (movie, edits) => ({
  ...movie,
  lines: movie.lines.map((x) => (edits[x.id] ? { ...x, text: edits[x.id].text.trim() } : x)),
});

export const FILTERS = {
  all: () => true,
  todo: (x) => (["failed", "review", "unverified"].includes(x.class) || x.flags.includes("unchecked")) && !x.decision,
  who: (x) => x.who_open,
  edited: (x, edits) => !!edits[x.id],
};

const stamp = (s) => {
  const ms = Math.max(0, Math.round(s * 1000));
  const two = (n) => String(n).padStart(2, "0");
  return `${two(Math.floor(ms / 3600000))}:${two(Math.floor(ms / 60000) % 60)}:${two(Math.floor(ms / 1000) % 60)},${String(ms % 1000).padStart(3, "0")}`;
};

/** Khmer subtitles of one episode; the times count from its own beginning. */
export const toSrt = (lines, begin) =>
  lines
    .filter((x) => x.text.trim())
    .map((x, i) => `${i + 1}\n${stamp(x.start - begin)} --> ${stamp(x.end - begin)}\n${x.text.trim()}\n`)
    .join("\n");
