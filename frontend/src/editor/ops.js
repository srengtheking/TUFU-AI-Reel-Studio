// Video Editor logic without any UI: pure functions on a project {title, lang, scenes, options}.
// Scenes play one after another; a transition covers the end of the previous scene and does not shorten the film
// (the renderer works the same way), so a scene starts at the sum of the lengths before it.

export const MIN_SCENE = 1;
export const MAX_SCENE = 120;
export const MAX_SCENES = 60;
export const MAX_SFX = 40;
const STEP = 0.1;

export const round = (v) => Math.round(v * 1000) / 1000;
export const snap = (v) => round(Math.round(v / STEP) * STEP);
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
let counter = 0;
export const newId = () =>
  `s${Date.now().toString(36)}${(counter += 1).toString(36)}`;

export function layout(scenes) {
  let at = 0;
  const starts = scenes.map((s) => {
    const x = at;
    at = round(at + Number(s.duration || 0));
    return x;
  });
  return { starts, total: at };
}

/** Which scene is on screen at ``time`` and how far into it. */
export function sceneAt(scenes, time) {
  const { starts, total } = layout(scenes);
  const t = clamp(time, 0, Math.max(0, total - 0.001));
  let i = 0;
  while (i + 1 < starts.length && starts[i + 1] <= t) i += 1;
  return { index: i, offset: round(t - (starts[i] || 0)) };
}

const withScenes = (p, scenes) => ({ ...p, scenes });

export const updateScene = (p, i, patch) =>
  withScenes(
    p,
    p.scenes.map((s, j) => (j === i ? { ...s, ...patch } : s)),
  );

/** Split a text near a share of its length, at the end of a sentence or word. Works for Khmer, which has no spaces. */
export function splitText(text, share, lang = "en") {
  const s = text.trim();
  if (!s) return ["", ""];
  const target = s.length * share;
  let best = null;
  const offer = (at, cost) => {
    if (
      at > 0 &&
      at < s.length &&
      (!best || Math.abs(at - target) + cost < best.score)
    )
      best = { at, score: Math.abs(at - target) + cost };
  };
  for (const m of s.matchAll(/[.!?។៕…]["”’)]*\s*/g))
    offer(m.index + m[0].length, 0);
  if (typeof Intl !== "undefined" && Intl.Segmenter)
    for (const w of new Intl.Segmenter(lang, { granularity: "word" }).segment(
      s,
    ))
      offer(w.index, s.length * 0.15);
  else
    for (const m of s.matchAll(/\s+/g))
      offer(m.index + m[0].length, s.length * 0.15);
  if (!best) return [s, ""];
  return [s.slice(0, best.at).trim(), s.slice(best.at).trim()];
}

/** Cut the scene under ``time`` in two. Returns the same project when the cut would leave less than a second. */
export function splitAt(p, time) {
  const { index: i, offset } = sceneAt(p.scenes, time);
  const s = p.scenes[i];
  const a = snap(offset);
  const b = round(s.duration - a);
  if (a < MIN_SCENE || b < MIN_SCENE || p.scenes.length >= MAX_SCENES) return p;
  const [first, rest] = splitText(s.narration || "", a / s.duration, p.lang);
  const cues = s.caption_cues || [];
  const left = {
    ...s,
    duration: a,
    narration: first,
    caption_cues: cues
      .filter((c) => c.start < a)
      .map((c) => ({ ...c, end: Math.min(c.end, a) })),
  };
  const right = {
    ...s,
    id: newId(),
    duration: b,
    narration: rest,
    overlay_text: "",
    transition: "cut",
    trim_start: round((s.trim_start || 0) + a * (s.speed || 1)),
    caption_cues: cues
      .filter((c) => c.end > a)
      .map((c) => ({
        ...c,
        start: round(Math.max(0, c.start - a)),
        end: round(c.end - a),
      })),
  };
  return withScenes(p, [
    ...p.scenes.slice(0, i),
    left,
    right,
    ...p.scenes.slice(i + 1),
  ]);
}

/** Move one edge of a scene by ``delta`` seconds. The start edge also moves where a video clip begins. */
export function trim(p, i, edge, delta, isVideo = false) {
  const s = p.scenes[i];
  if (edge === "end")
    return updateScene(p, i, {
      duration: snap(clamp(s.duration + delta, MIN_SCENE, MAX_SCENE)),
    });
  let d = clamp(delta, s.duration - MAX_SCENE, s.duration - MIN_SCENE);
  const speed = s.speed || 1;
  if (isVideo) d = Math.max(d, -(s.trim_start || 0) / speed);
  const duration = snap(s.duration - d);
  const moved = s.duration - duration;
  return updateScene(p, i, {
    duration,
    ...(isVideo
      ? { trim_start: round(Math.max(0, (s.trim_start || 0) + moved * speed)) }
      : {}),
  });
}

export function moveScene(p, from, to) {
  const j = clamp(to, 0, p.scenes.length - 1);
  if (from === j) return p;
  const scenes = [...p.scenes];
  const [x] = scenes.splice(from, 1);
  scenes.splice(j, 0, x);
  return withScenes(p, scenes);
}

export const removeScene = (p, i) =>
  p.scenes.length <= 1
    ? p
    : withScenes(
        p,
        p.scenes.filter((_, j) => j !== i),
      );

export function duplicateScene(p, i) {
  if (p.scenes.length >= MAX_SCENES) return p;
  const copy = {
    ...p.scenes[i],
    id: newId(),
    caption_cues: (p.scenes[i].caption_cues || []).map((c) => ({ ...c })),
  };
  return withScenes(p, [
    ...p.scenes.slice(0, i + 1),
    copy,
    ...p.scenes.slice(i + 1),
  ]);
}

export function insertScene(p, scene, at = p.scenes.length) {
  if (p.scenes.length >= MAX_SCENES) return p;
  return withScenes(p, [
    ...p.scenes.slice(0, at),
    scene,
    ...p.scenes.slice(at),
  ]);
}

const withSfx = (p, sfx) => ({ ...p, options: { ...p.options, sfx } });
export const sfxOf = (p) => p.options?.sfx || [];
export const addSfx = (p, assetId, start) =>
  sfxOf(p).length >= MAX_SFX
    ? p
    : withSfx(p, [
        ...sfxOf(p),
        { asset_id: assetId, start: snap(Math.max(0, start)), volume: 0.8 },
      ]);
export const updateSfx = (p, k, patch) =>
  withSfx(
    p,
    sfxOf(p).map((x, j) =>
      j === k
        ? { ...x, ...patch, start: snap(clamp(patch.start ?? x.start, 0, 900)) }
        : x,
    ),
  );
export const removeSfx = (p, k) =>
  withSfx(
    p,
    sfxOf(p).filter((_, j) => j !== k),
  );

/** Caption pieces of a scene for the live preview. Their real timing comes from the voice when the reel is rendered. */
export function captionsOf(
  scene,
  lang = "en",
  width = lang === "km" ? 34 : 42,
) {
  if (scene.caption_cues?.length) return scene.caption_cues;
  const text = (scene.narration || "").trim();
  if (!text) return [];
  const words =
    typeof Intl !== "undefined" && Intl.Segmenter
      ? Array.from(
          new Intl.Segmenter(lang, { granularity: "word" }).segment(text),
          (x) => x.segment,
        )
      : text.split(/(?<=\s)/);
  const parts = [];
  let cur = "";
  for (const w of words) {
    if (cur && cur.length + w.length > width && /[\p{L}\p{N}]/u.test(w)) {
      parts.push(cur.trim());
      cur = "";
    }
    cur += w;
    if (/[.!?។៕…]\s*$/.test(cur) && cur.trim().length > width / 3) {
      parts.push(cur.trim());
      cur = "";
    }
  }
  if (cur.trim()) parts.push(cur.trim());
  const size = parts.reduce((n, x) => n + x.length, 0) || 1;
  let at = 0;
  return parts.map((x) => {
    const start = at;
    at += (scene.duration * x.length) / size;
    return { start: round(start), end: round(at), text: x };
  });
}

// ------------------------------------------------------------------ undo / redo
const LIMIT = 100;
export const createHistory = (present) => ({
  past: [],
  present,
  future: [],
  tag: null,
});

/** Record a change. Changes with the same ``tag`` right after each other (typing, dragging) are one undo step. */
export function commit(h, present, tag = null) {
  if (present === h.present) return h;
  if (tag && tag === h.tag) return { ...h, present, future: [] };
  return {
    past: [...h.past, h.present].slice(-LIMIT),
    present,
    future: [],
    tag,
  };
}
export function undo(h) {
  if (!h.past.length) return h;
  return {
    past: h.past.slice(0, -1),
    present: h.past[h.past.length - 1],
    future: [h.present, ...h.future],
    tag: null,
  };
}
export function redo(h) {
  if (!h.future.length) return h;
  return {
    past: [...h.past, h.present],
    present: h.future[0],
    future: h.future.slice(1),
    tag: null,
  };
}
