// Which step of a film comes next. Only counted facts decide; nothing is guessed as finished.
export const STEPS = ["video", "save", "permission", "detect", "people", "translate", "voices", "speak", "episodes"];

/** Lines per state of the saved project, up to the end of Development Mode (``until`` null = the whole film). */
export function countStates(scenes = [], until = null) {
  const out = { total: 0 };
  for (const x of scenes) {
    if (until != null && x.start >= until) continue;
    out.total += x.lines;
    for (const [state, n] of Object.entries(x.counts)) out[state] = (out[state] || 0) + n;
  }
  return out;
}

/** {step, again}: ``again`` means found lines that are not in the saved project yet. ``counts`` is null while it loads. */
export function nextStep({ video, film, allowed, lines, counts }) {
  if (!video) return { step: "video" };
  if (!film) return { step: "save" };
  if (!allowed) return { step: "permission" };
  if (!lines) return { step: "detect" };
  if (!counts) return { step: null };
  if (!counts.total) return { step: "save", again: true };
  if (counts.untranslated) return { step: counts.untranslated === counts.total ? "people" : "translate" };
  if (counts.uncast) return { step: "voices" };
  return { step: (counts.ready || 0) < counts.total ? "speak" : "episodes" };
}
