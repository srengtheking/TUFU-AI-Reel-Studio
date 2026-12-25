// Both editors keep their native draft shape. Only the shared, typed movie document crosses this boundary.
const uid = () => crypto.randomUUID().replaceAll("-", "");
const edge = { male: "Piseth", female: "Sreymom" };
const gender = { Piseth: "male", Sreymom: "female" };
// The editors name the same two online voices differently.
const canonical = (voice) => edge[voice] || voice || "";

function linkVoices(c, more) {
  const known = [...(c.links || [])];
  for (const x of more) {
    if (!x.analysis_id || !x.group) continue;
    if (!c.analysis_id) {
      c.analysis_id = x.analysis_id;
      c.group = x.group;
    } else if (
      ![c, ...known].some(
        (k) => k.analysis_id === x.analysis_id && k.group === x.group,
      )
    )
      known.push({ analysis_id: x.analysis_id, group: x.group });
  }
  c.links = known.slice(-16);
}

export function movieDocument(draft, anime) {
  const { id, ...meta } = draft.movie || {};
  const actors = new Map(
    (meta.characters || []).map((c) => [c.name, { ...c }]),
  );
  const byId = new Map([...actors.values()].map((c) => [c.id, c]));
  const heard = new Map(); // detected voice -> lines per character
  const lines = (anime ? draft.lines : draft.segments).map((x, i) => {
    let name = x.speaker?.trim() || "?" + (i + 1);
    if (
      !x.character_id &&
      x.analysis_id &&
      byId.has(actors.get(name)?.id) &&
      actors.get(name).analysis_id !== x.analysis_id
    )
      name = name.slice(0, 70) + "-" + x.analysis_id.slice(0, 8);
    const assigned = anime ? x.preset || x.voice || "" : x.cast || "";
    let c = actors.get(name);
    if (!c) {
      c = {
        id: uid(),
        name,
        voice: x.fromVideo || x.recording ? "" : assigned,
        generation: 0,
      };
      if (x.analysis_id && x.group) {
        const turn = x.turns?.find((t) => t.pitch_hz);
        c.characteristics = turn ? Math.round(turn.pitch_hz) + " Hz" : "";
      }
      actors.set(name, c);
    }
    if (!c.voice && assigned && !x.fromVideo && !x.recording)
      c.voice = assigned;
    const changed = byId.has(x.character_id) && x.character_id !== c.id;
    if (x.analysis_id && x.group && !changed) {
      const key = x.analysis_id + ":" + x.group;
      if (!heard.has(key)) heard.set(key, new Map());
      heard.get(key).set(c, (heard.get(key).get(c) || 0) + 1);
    }
    const override = x.fromVideo
      ? x.preset
      : changed || canonical(assigned) === canonical(c.voice)
        ? ""
        : assigned;
    return {
      id: x.cue_id || uid(),
      character: c.id,
      start: x.start,
      end: x.end,
      source: x.source || "",
      text: x.text || "",
      emotion: x.emotion || "",
      rate: x.rate || 0,
      delivery: x.delivery || null,
      override: override || "",
      recording: x.recording || null,
      fromVideo: !!x.fromVideo,
      generation: x.generation || 0,
      confidence: x.confidence ?? null,
      review: x.review ?? true,
      unchecked: x.unchecked || "",
      turns: x.turns || [],
    };
  });
  // One detected voice belongs to one character: the one with most of its lines.
  for (const [key, counts] of heard) {
    const [analysis_id, group] = key.split(":");
    const c = [...counts].sort((a, b) => b[1] - a[1])[0][0];
    linkVoices(c, [{ analysis_id, group: +group }]);
  }
  const scenes = meta.scenes?.length ? [...meta.scenes] : [];
  if (!scenes.length) {
    let end = 0;
    for (const x of [...lines].sort((a, b) => a.start - b.start)) {
      if (
        !scenes.length ||
        x.start - end >= 2 ||
        x.start - scenes.at(-1).start >= 30
      )
        scenes.push({ id: uid(), start: x.start, summary: "" });
      end = Math.max(end, x.end);
    }
  }
  const profiles = new Map();
  for (const x of lines) {
    if (x.fromVideo || x.recording) continue;
    if (!profiles.has(x.character)) profiles.set(x.character, new Set());
    profiles.get(x.character).add(x.override);
  }
  for (const c of actors.values()) {
    const values = profiles.get(c.id);
    if (values?.size === 1 && !values.has("")) c.voice = [...values][0];
  }
  const voices = new Map([...actors.values()].map((c) => [c.id, c.voice]));
  for (const x of lines)
    if (
      !x.fromVideo &&
      canonical(x.override) === canonical(voices.get(x.character))
    )
      x.override = "";
  return {
    ...meta,
    title: draft.title || meta.title || "",
    asset_id: anime ? draft.asset_id : draft.asset,
    audio_index: draft.audio_index || 0,
    bed: draft.bed || null,
    target: anime ? "km" : draft.target,
    characters: [...actors.values()].map((c) => ({
      ...c,
      relationships:
        draft.characterNotes?.["@" + c.name] ?? c.relationships ?? "",
    })),
    lines,
    scenes,
  };
}

export function editorPatch(movie, anime, projectId) {
  const { lines, asset_id, target, ...meta } = movie;
  const actors = new Map(movie.characters.map((c) => [c.id, c]));
  const rows = lines.map((x) => {
    const c = actors.get(x.character);
    const voice = x.override || c.voice || "";
    const row = {
      cue_id: x.id,
      character_id: c.id,
      speaker: c.name,
      source: x.source,
      text: x.text,
      start: x.start,
      end: x.end,
      generation: x.generation,
      character_generation: c.generation || 0,
      emotion: x.emotion || c.emotion || "",
      rate: x.rate,
      delivery: x.delivery || null,
      recording: x.recording,
      fromVideo: x.fromVideo,
      confidence: x.confidence,
      review: x.review,
      unchecked: x.unchecked || "",
      turns: x.turns,
    };
    return anime
      ? {
          ...row,
          preset: voice.length === 32 ? voice : null,
          voice: voice.length === 32 ? null : edge[voice] || voice || null,
        }
      : { ...row, cast: gender[voice] || voice };
  });
  const common = {
    movie: { ...meta, id: projectId },
    title: movie.title,
    audio_index: movie.audio_index,
    bed: movie.bed,
  };
  return anime
    ? {
        ...common,
        asset_id,
        lines: rows,
        characterNotes: Object.fromEntries(
          movie.characters.map((c) => ["@" + c.name, c.relationships || ""]),
        ),
      }
    : {
        ...common,
        from: "upload",
        asset: asset_id,
        target,
        segments: rows,
        edited: true,
      };
}

export function recast(movie, source, target, cueId = null) {
  if (source === target || !movie.characters.some((c) => c.id === target))
    return movie;
  const lines = movie.lines.map((x) =>
    x.character === source && (!cueId || x.id === cueId)
      ? {
          ...x,
          character: target,
          override: "",
          fromVideo: false,
          confidence: null,
          review: true,
        }
      : x,
  );
  return {
    ...movie,
    lines,
    characters: cueId
      ? movie.characters
      : mergeVoices(movie.characters, source, target),
  };
}

/** The merged character keeps the detected voices of both, so a later analysis recognises either. */
function mergeVoices(characters, source, target) {
  const gone = characters.find((c) => c.id === source);
  return characters
    .filter((c) => c.id !== source)
    .map((c) => {
      if (c.id !== target || !gone) return c;
      const merged = { ...c };
      linkVoices(merged, [gone, ...(gone.links || [])]);
      return merged;
    });
}

/** Character voice; lines with their own voice, recordings and linked performances stay as they are. */
export function castCharacter(movie, id, voice) {
  return {
    ...movie,
    characters: movie.characters.map((c) =>
      c.id === id ? { ...c, voice } : c,
    ),
  };
}

export function setDelivery(movie, changes) {
  return {
    ...movie,
    lines: movie.lines.map((x) =>
      x.id in changes ? { ...x, delivery: changes[x.id] } : x,
    ),
  };
}

/** Which settings the voice engine of a line really uses. Same table as CONTROLS in app/assistant/voice_director.py. */
export function engineOf(row) {
  if (row.recording) return "recording";
  return (row.preset || row.cast || "").length === 32 ? "voxcpm" : "edge";
}

/** Fill only what is still empty. The owner's own words are never replaced. Returns the new document and what changed. */
export function applyDirection(movie, result) {
  let count = 0;
  const fill = (old, next) => {
    if (old?.trim() || !next?.trim()) return old || "";
    count++;
    return next;
  };
  if (result.task === "review") {
    // The second model found nothing wrong with exactly this text.
    const lines = movie.lines.map((x) => {
      if (!x.unchecked || result.clean?.[x.id] !== x.text) return x;
      count++;
      return { ...x, unchecked: "" };
    });
    return { count, movie: count ? { ...movie, lines } : movie };
  }
  if (result.task === "fit") return { count: 0, movie };
  if (result.task === "act") {
    // A delivery the owner has set stays. The guessed mood of the old analysis is replaced.
    const lines = movie.lines.map((x) => {
      const next = result.deliveries?.[x.id];
      if (!next || x.delivery) return x;
      count++;
      return { ...x, delivery: next, emotion: "" };
    });
    return { count, movie: count ? { ...movie, lines } : movie };
  }
  if (result.task === "speakers") {
    const known = new Set(movie.characters.map((x) => x.id));
    const agreed = new Set(result.confirmed || []); // the voice and both models named the same person
    const sure = new Set(result.sure || []); // the sound of the line and the dialogue name the same person
    const open = new Set(result.open || []); // the name in the project has no good support: a person listens
    const lines = movie.lines.map((x) => {
      if (open.has(x.id) && !x.review) {
        count++;
        return { ...x, review: true };
      }
      if (agreed.has(x.id) && x.review) {
        count++;
        return { ...x, review: false };
      }
      const move = result.speakers[x.id];
      if (!move || x.character !== move.from || !known.has(move.to)) return x; // the owner has decided meanwhile
      count++;
      return { ...x, character: move.to, review: !sure.has(x.id) };
    });
    return { count, movie: { ...movie, lines } };
  }
  // New names and film terms get one spelling for the whole film. A spelling the owner has saved stays.
  const glossary = { ...movie.glossary };
  const saved = new Set(Object.keys(glossary).map((k) => k.toLowerCase()));
  for (const [name, khmer] of Object.entries(result.glossary || {}))
    if (!saved.has(name.toLowerCase())) {
      glossary[name] = khmer;
      count++;
    }
  if (result.task === "translate") {
    const lines = movie.lines.map((x) =>
      result.texts[x.id] ? { ...x, text: fill(x.text, result.texts[x.id]) } : x,
    );
    return { count, movie: { ...movie, glossary, lines } };
  }
  const next = { ...movie, glossary };
  for (const key of ["plot", "genre", "tone"])
    next[key] = fill(movie[key], result[key]);
  next.scenes = movie.scenes.map((x) => ({
    ...x,
    summary: fill(x.summary, result.scenes[x.id]),
  }));
  next.characters = movie.characters.map((c) => {
    const notes = result.characters[c.id];
    if (!notes) return c;
    const row = { ...c };
    for (const key of ["personality", "relationships", "style", "pronouns"])
      row[key] = fill(c[key], notes[key]);
    return row;
  });
  return { count, movie: next };
}

/** Findings of the film review that still belong to the present text, in film order. */
export function openFindings(movie, result) {
  if (!["review", "fit"].includes(result?.task)) return [];
  return movie.lines
    .filter((x) => result.issues[x.id]?.text === x.text)
    .map((x) => ({ ...result.issues[x.id], id: x.id, start: x.start, source: x.source }))
    .sort((a, b) => a.start - b.start);
}

/** Take over one correction. Only this line changes, so only its voice take becomes outdated. */
export function correctLine(movie, finding) {
  return {
    ...movie,
    lines: movie.lines.map((x) =>
      x.id === finding.id && x.text === finding.text && finding.better ? { ...x, text: finding.better } : x,
    ),
  };
}

export function splitCharacter(movie, cueId, name) {
  const cue = movie.lines.find((x) => x.id === cueId);
  if (
    !cue ||
    !name.trim() ||
    movie.characters.some((c) => c.name === name.trim())
  )
    return movie;
  const actor = { id: uid(), name: name.trim(), voice: "", generation: 0 };
  return recast(
    { ...movie, characters: [...movie.characters, actor] },
    cue.character,
    actor.id,
    cueId,
  );
}

export function regenerate(movie, actor, cueId) {
  return cueId
    ? {
        ...movie,
        lines: movie.lines.map((x) =>
          x.id === cueId ? { ...x, generation: (x.generation || 0) + 1 } : x,
        ),
      }
    : {
        ...movie,
        characters: movie.characters.map((c) =>
          c.id === actor ? { ...c, generation: (c.generation || 0) + 1 } : c,
        ),
      };
}

export function divideCue(doc, index, at) {
  const cue = doc.lines[index];
  if (
    !cue ||
    cue.recording ||
    !(cue.start < at && at < cue.end) ||
    doc.lines.length >= 5000
  )
    return doc;
  // A speaker transition gives a time, never word alignment. Keep all text on the first part for human distribution.
  const actor = {
    id: uid(),
    name: "?" + uid().slice(0, 8),
    voice: "",
    generation: 0,
  };
  const first = {
    ...cue,
    end: at,
    review: true,
    turns: cue.turns.filter((t) => t.start < at),
  };
  const second = {
    ...cue,
    id: uid(),
    character: actor.id,
    start: at,
    source: "",
    text: "",
    override: "",
    emotion: "",
    delivery: null,
    generation: 0,
    confidence: null,
    fromVideo: false,
    review: true,
    turns: cue.turns.filter((t) => t.end > at),
  };
  return {
    ...doc,
    characters: [...doc.characters, actor],
    lines: [
      ...doc.lines.slice(0, index),
      first,
      second,
      ...doc.lines.slice(index + 1),
    ],
  };
}

/** "written = spoken", one per line. Lines without both sides are left out. */
export function readings(text) {
  return Object.fromEntries(
    text
      .split("\n")
      .map((x) => x.split("=").map((y) => y.trim().slice(0, 80)))
      .filter((x) => x.length === 2 && x[0] && x[1])
      .slice(0, 100),
  );
}
