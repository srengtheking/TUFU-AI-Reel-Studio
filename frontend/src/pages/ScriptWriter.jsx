import { LuArrowRight, LuCopy, LuDownload, LuPenLine, LuPlus, LuScissors, LuSparkles, LuTrash2 } from "react-icons/lu";
import { useEffect, useState } from "react";
import { api, loadLocal, saveLocal } from "../api.js";
import { Button, Card, EmptyState, PageHead } from "../components/kit.jsx";
import { newScene } from "../components/StoryboardEditor.jsx";
import { ErrorBox, Field, Select, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { openStoryboard } from "../lib/draft.js";
import { useCapabilities } from "../lib/live.js";

const KEY = "tufu.draft.script";
// Reading speed used for the estimate: English words, Khmer characters (no spaces between words).
export const speakSeconds = (text, lang) =>
  lang === "km" ? text.replace(/\s/g, "").length / 14 : text.split(/\s+/).filter(Boolean).length / 2.5;

/** Write and edit a script on its own, then send it to the reel studio or the editor. */
export default function ScriptWriter() {
  const { t } = useI18n();
  const toast = useToast();
  const { data: caps } = useCapabilities();
  const [d, setD] = useState(() => ({ topic: "", lang: "en", seconds: 30, provider: "ollama", sb: null, ...loadLocal(KEY, {}) }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => saveLocal(KEY, d), [d]);
  const set = (patch) => setD((x) => ({ ...x, ...patch }));
  const scenes = d.sb?.scenes || [];
  const setScenes = (s) => set({ sb: { ...d.sb, scenes: s } });
  const full = scenes.map((s) => s.narration.trim()).filter(Boolean).join("\n\n");
  const aiReady = !!caps?.text_ai?.available;

  async function write() {
    setBusy(true);
    setError(null);
    try {
      const sb = await api("/api/storyboard", { method: "POST", json: { topic: d.topic, lang: d.lang, seconds: Number(d.seconds), provider: d.provider, asset_ids: [] } });
      saveLocal(KEY, { ...loadLocal(KEY, d), sb }); // writing takes a minute: keep the script when this page was left meanwhile
      set({ sb });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(full);
      toast(t("w_copied"));
    } catch {
      toast(t("w_copy_failed"), "error");
    }
  }
  function download() {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([full], { type: "text/plain;charset=utf-8" }));
    a.download = `${(d.sb.title || "script").replace(/[\\/:*?"<>|]/g, " ").slice(0, 60)}.txt`;
    a.click();
    URL.revokeObjectURL(a.href);
  }
  function toStudio() {
    saveLocal("tufu.draft.auto", { ...loadLocal("tufu.draft.auto", {}), topic: d.sb.title || d.topic.slice(0, 200), script: full, ownScript: true, lang: d.lang, seconds: d.seconds, jobId: null });
    location.hash = "#/create/auto";
  }
  return (
    <div className="page">
      <PageHead title={t("n_script")} text={t("w_intro")} />
      <div className="two-col">
        <Card title={t("w_brief")} icon={LuPenLine}>
          <Field label={t("topic")}>
            <textarea rows={6} maxLength={10000} lang={d.lang} value={d.topic} placeholder={t("r_topic_ph")} onChange={(e) => set({ topic: e.target.value })} />
          </Field>
          <div className="grid-2">
            <Field label={t("language")}><Select value={d.lang} onChange={(v) => set({ lang: v })} options={[{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ (Khmer)" }]} /></Field>
            <Field label={t("e_length")}><Select value={String(d.seconds)} onChange={(v) => set({ seconds: Number(v) })} options={["15", "30", "45", "60", "90", "120", "180"].map((v) => ({ value: v, label: `${v} s` }))} /></Field>
          </div>
          <Field label={t("script_source")} hint={d.provider === "ollama" && caps ? (aiReady ? `${caps.text_ai.model || ""}` : caps.text_ai?.reason) : undefined}>
            <Select value={d.provider} onChange={(v) => set({ provider: v })} options={[
              { value: "ollama", label: t("src_ollama") + (caps && !aiReady ? ` — ${t("unavailable")}` : "") }, { value: "template", label: t("src_template") }, { value: "manual", label: t("src_manual") }]} />
          </Field>
          <ErrorBox error={error} />
          <Button icon={LuSparkles} busy={busy} disabled={!d.topic.trim()} onClick={write}>{t(scenes.length ? "w_write_again" : "w_write")}</Button>
          {d.lang === "km" && <p className="muted small">{t("own_script_hint")}</p>}
        </Card>
        <Card title={t("r_script")} icon={LuPenLine} actions={scenes.length > 0 && <span className="muted small">{t("w_estimate", { s: Math.round(speakSeconds(full, d.lang)), t: d.seconds })}</span>}>
          {!scenes.length ? <EmptyState icon={LuPenLine} title={t("w_empty")} text={t("w_empty_d")} /> : (
            <>
              {(d.sb.warnings || []).map((w) => <p key={w} className="warn small">{w}</p>)}
              <Field label={t("title")}><input value={d.sb.title || ""} maxLength={200} onChange={(e) => set({ sb: { ...d.sb, title: e.target.value } })} /></Field>
              <ol className="script-scenes">
                {scenes.map((s, i) => (
                  <li key={s.id}>
                    <span className="sc-badge">{i + 1}</span>
                    <textarea rows={3} lang={d.lang} maxLength={3000} value={s.narration} aria-label={t("e_scene_n", { n: i + 1 })}
                      onChange={(e) => setScenes(scenes.map((x, j) => (j === i ? { ...x, narration: e.target.value } : x)))} />
                    <Button variant="ghost" small icon={LuTrash2} disabled={scenes.length < 2} aria-label={t("remove")} title={t("remove")} onClick={() => setScenes(scenes.filter((_, j) => j !== i))} />
                  </li>
                ))}
              </ol>
              <div className="row gap wrap">
                <Button variant="ghost" small icon={LuPlus} disabled={scenes.length >= 60} onClick={() => setScenes([...scenes, newScene(scenes.length)])}>{t("add_scene")}</Button>
                <Button variant="ghost" small icon={LuCopy} disabled={!full} onClick={copy}>{t("w_copy")}</Button>
                <Button variant="ghost" small icon={LuDownload} disabled={!full} onClick={download}>{t("w_download")}</Button>
              </div>
              <div className="row gap wrap end">
                <Button variant="secondary" icon={LuScissors} onClick={() => openStoryboard({ ...d.sb, lang: d.lang })}>{t("open_editor")}</Button>
                <Button icon={LuArrowRight} disabled={!full} onClick={toStudio}>{t("w_make_reel")}</Button>
              </div>
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
