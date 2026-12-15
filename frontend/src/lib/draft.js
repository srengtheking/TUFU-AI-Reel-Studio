// The storyboard being edited. The Video Editor, the step-by-step storyboard page and "open in editor" share it.
import { loadLocal, saveLocal } from "../api.js";
import { defaultOptions } from "../components/RenderSettings.jsx";

export const DRAFT = "tufu.draft.text";

export function loadDraft() {
  const d = loadLocal(DRAFT, null);
  return d?.storyboard?.scenes?.length ? d : null;
}

const PREVIOUS = "tufu.draft.previous";
/** The project that is about to be replaced stays available, so starting something new never loses it. */
export function keepPrevious() {
  const d = loadDraft();
  if (d) saveLocal(PREVIOUS, d);
}
export const loadPrevious = () => loadLocal(PREVIOUS, null);

/** Keep a storyboard as the open project and go to the editor. */
export function openStoryboard(storyboard, { options, title } = {}) {
  keepPrevious();
  saveLocal(DRAFT, {
    lang: storyboard.lang,
    storyboard,
    options: options || defaultOptions(),
    title: title || storyboard.title || "",
    seconds: 30,
    topic: "",
    provider: "manual",
    images: [],
    scheduled_for: "",
  });
  location.hash = "#/editor";
}
