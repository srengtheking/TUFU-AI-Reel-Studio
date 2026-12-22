export function takeKey(line) {
  return JSON.stringify(line.recording ? [line.recording] : [line.text, line.preset, line.voice, line.rate, line.emotion, line.delivery || null]);
}

export function checkLines(lines, duration, online, measured) {
  const rows = lines.map((x, i) => {
    const errors = [];
    const window = x.end - x.start;
    const seconds = measured.get(takeKey(x));
    const speed = seconds && window > 0 ? Math.max(1, seconds / window) : null;
    if (!x.speaker?.trim()) errors.push("an_speaker");
    if (!/[ក-អ]/u.test(x.text || "") ||
        [...(x.text || "")].some(c => /\p{L}/u.test(c) && !/[\p{Script=Khmer}\p{Script=Latin}]/u.test(c))) errors.push("an_km");
    if (x.start < 0 || !(window > 0) || x.end > 10800 || (duration && (x.start >= duration || x.end > duration + 0.01))) errors.push("an_timing");
    if (!x.recording && !x.preset && (!online || x.voice === null)) errors.push("an_voice");
    return { i, errors, speed, seconds, overlap: false };
  });
  let end = 0;
  for (const row of [...rows].sort((a, b) => lines[a.i].start - lines[b.i].start)) {
    const line = lines[row.i];
    if (row.errors.includes("an_timing")) continue;
    row.overlap = line.start < end;
    end = Math.max(end, line.end);
  }
  return rows;
}

function editableCharacter(line) {
  const name = line.speaker?.trim();
  return name && !name.startsWith("?") && !line.recording && !line.fromVideo ? name : null;
}

export function characterVoices(lines) {
  const cast = new Map();
  for (const line of lines) {
    const name = editableCharacter(line);
    if (!name) continue;
    const voice = line.preset || line.voice || "";
    cast.set(name, cast.has(name) && cast.get(name) !== voice ? "" : voice);
  }
  return cast;
}

export function assignVoice(lines, name, value) {
  const preset = value.length === 32 ? value : null;
  return lines.map(x => name && editableCharacter(x) === name
    ? { ...x, preset, voice: preset ? null : value } : x);
}
