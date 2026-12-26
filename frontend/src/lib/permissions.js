import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "./confirm.jsx";
import { refreshLive, useLive } from "./live.js";

const root = "/api/assistant/dubbing-projects";
export const ALL_PERMISSIONS = root + "/all/permissions";
export const KINDS = ["media", "cloud", "speech"];

/** Saves or takes back one permission of a film and shows it everywhere at once. */
export async function setPermission(project, kind, on) {
  const path = `${root}/${project}/permissions`;
  const out = await api(`${path}/${kind}`, on ? { method: "PUT", json: { confirmed: true } } : { method: "DELETE" });
  await Promise.all([refreshLive(path), refreshLive(ALL_PERMISSIONS)]);
  return out;
}

/**
 * What the owner allowed for a film project: {media, cloud, speech, items, need}. All false without a project.
 * ``need(kind)`` is true when it is allowed; otherwise it asks once, saves the answer and is true after a yes.
 */
export function usePermissions(project) {
  const { t } = useI18n();
  const { data } = useLive(project ? `${root}/${project}/permissions` : ALL_PERMISSIONS, 20000);
  const items = (project && data?.items) || null;
  const has = (kind) => items?.[kind]?.state === "granted";
  async function need(kind) {
    if (has(kind)) return true;
    if (!project || !(await ask(t(`perm_ask_${kind}`)))) return false;
    await setPermission(project, kind, true);
    return true;
  }
  return { items, need, media: has("media"), cloud: has("cloud"), speech: has("speech") };
}
