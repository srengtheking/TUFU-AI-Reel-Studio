function timestamp(seconds, separator) {
  const ms = Math.round(seconds * 1000);
  const two = n => String(n).padStart(2, "0");
  const time = [Math.floor(ms / 3600000), Math.floor(ms / 60000) % 60, Math.floor(ms / 1000) % 60];
  return time.map(two).join(":") + separator + String(ms % 1000).padStart(3, "0");
}

// Use the entire edited draft, independent of the current page or search.
export function subtitleText(lines, format) {
  const vtt = format === "vtt";
  const stamp = seconds => timestamp(seconds, vtt ? "." : ",");
  const cues = [];
  for (const line of lines) {
    const text = line.text.trim().replace(/\r\n?/g, "\n").replace(/\n(?:[ \t]*\n)+/g, "\n");
    if (!text) continue;
    const body = vtt ? text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;") : text;
    const end = Math.max(line.end, line.start + 0.001);
    cues.push((vtt ? "" : (cues.length + 1) + "\n") + stamp(line.start) + " --> " + stamp(end) + "\n" + body);
  }
  return (vtt ? "WEBVTT\n\n" : "") + cues.join("\n\n") + "\n";
}

export function downloadSubtitles(lines, target, format) {
  const mime = format === "vtt" ? "text/vtt" : "application/x-subrip";
  const file = new Blob([subtitleText(lines, format)], { type: mime + ";charset=utf-8" });
  const a = document.createElement("a");
  const url = URL.createObjectURL(file);
  a.href = url;
  a.download = "translation-" + target + "." + format;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
