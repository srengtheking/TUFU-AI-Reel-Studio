import { FiZap } from "react-icons/fi";
import { useEffect, useState } from "react";
import { api, loadLocal, saveLocal } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import { JobPanel } from "../components/JobPanel.jsx";
import {
  RenderSettings,
  defaultOptions,
} from "../components/RenderSettings.jsx";
import {
  ErrorBox,
  Field,
  Select,
  Spinner,
  Toggle,
  useAssets,
  useToast,
} from "../components/ui.jsx";
import { openInEditor } from "./Projects.jsx";

const KEY = "tufu.draft.auto";
const SOURCES = ["auto", "openverse", "wikimedia", "pexels", "pixabay", "library", "ai", "template"];

/** One-click reel: topic -> script -> storyboard -> visuals -> voice -> captions -> music -> MP4. */
export default function CreateAuto() {
  const { t } = useI18n();
  const toast = useToast();
  const { byId: assets } = useAssets();
  const draft = loadLocal(KEY, {});
  const [topic, setTopic] = useState(draft.topic || "");
  const [lang, setLang] = useState(draft.lang || "en");
  const [seconds, setSeconds] = useState(draft.seconds || 30);
  const [template, setTemplate] = useState(draft.template ?? "cinematic");
  const [provider, setProvider] = useState(draft.provider || "auto");
  const [ownScript, setOwnScript] = useState(!!draft.ownScript);
  const [script, setScript] = useState(draft.script || "");
  const [source, setSource] = useState(draft.source || "auto");
  const [media, setMedia] = useState(draft.media || "mixed");
  const [music, setMusic] = useState(draft.music || "auto");
  const [options, setOptions] = useState(draft.options || defaultOptions());
  const [jobId, setJobId] = useState(draft.jobId || null);
  // visual mode: classic (stock/AI images/uploads) or generative AI video clips
  const [aiVideo, setAiVideo] = useState(draft.aiVideo || "off");
  const [i2v, setI2v] = useState(!!draft.i2v);
  const [aiScenes, setAiScenes] = useState(draft.aiScenes || 4);
  const [caps, setCaps] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    api("/api/capabilities").then(setCaps).catch(() => {});
  }, []);
  useEffect(() => {
    saveLocal(KEY, {
      topic, lang, seconds, template, provider, ownScript, script,
      source, media, music, options, jobId, aiVideo, i2v, aiScenes,
    });
  }, [topic, lang, seconds, template, provider, ownScript, script, source, media, music, options, jobId, aiVideo, i2v, aiScenes]);

  const stock = Object.fromEntries((caps?.stock || []).map((p) => [p.name, p]));
  const sourceOk = (s) =>
    s === "ai"
      ? !!caps?.ai_image?.ready
      : ["pexels", "pixabay", "openverse", "wikimedia"].includes(s)
        ? !!stock[s]?.enabled
        : true;
  const ollamaReady = caps?.text_ai ? caps.text_ai.available : caps?.ollama?.reachable && caps?.ollama?.model_available;

  async function generate() {
    setBusy(true);
    setError(null);
    try {
      const opts = { ...options };
      // music chosen in the detailed settings (an audio asset) wins over the auto/none switch
      const musicChoice = opts.music?.asset_id || music;
      opts.music = { ...opts.music, asset_id: null };
      if (opts.voice?.provider === "upload") opts.voice = { ...opts.voice, provider: "edge" };
      const job = await api("/api/generate", {
        method: "POST",
        json: {
          topic: topic.trim(),
          lang,
          seconds: Number(seconds),
          script_provider: provider,
          script: ownScript ? script : "",
          visuals: { source, media },
          music: musicChoice,
          template,
          options: { ...opts, quality: "final" },
          ai_video: aiVideo,
          image_to_video: aiVideo !== "off" && i2v,
          ai_video_scenes: Number(aiScenes),
        },
      });
      setJobId(job.id);
      toast(`${t("queued")}: ${job.title || job.id.slice(0, 8)}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const can = topic.trim().length >= 2 && (!ownScript || script.trim());
  return (
    <div className="page">
      <header className="page-head">
        <h1>
          <FiZap className="inline-icon" aria-hidden="true" /> {t("mode_auto")}
        </h1>
        <p className="muted">{t("mode_auto_d")}</p>
      </header>
      <ErrorBox error={error} />
      <section className="card">
        <Field label={t("topic")}>
          <textarea
            rows={3}
            value={topic}
            maxLength={2000}
            lang={lang}
            onChange={(e) => setTopic(e.target.value)}
            placeholder={
              lang === "km"
                ? "ឧ. គន្លឹះសន្សំលុយសម្រាប់និស្សិត"
                : "e.g. 5 quick tips for better sleep"
            }
          />
        </Field>
        <div className="grid-3">
          <Field label={t("language")}>
            <Select
              value={lang}
              onChange={setLang}
              options={[
                { value: "en", label: "English" },
                { value: "km", label: "ភាសាខ្មែរ (Khmer)" },
              ]}
            />
          </Field>
          <Field label={t("duration")}>
            <Select
              value={String(seconds)}
              onChange={(v) => setSeconds(Number(v))}
              options={["15", "30", "45", "60", "90"].map((v) => ({ value: v, label: `${v}s` }))}
            />
          </Field>
          <Field label={t("video_template")}>
            <Select
              value={template}
              onChange={setTemplate}
              options={[
                { value: "", label: t("none") },
                ...(caps?.presets || []).map((p) => ({ value: p.id, label: p.name })),
              ]}
            />
          </Field>
          <Field label={t("script_source")}>
            <Select
              value={provider}
              onChange={setProvider}
              disabled={ownScript}
              options={[
                { value: "auto", label: t("src_auto") },
                {
                  value: "ollama",
                  label: `${t("src_ollama")}${caps && !ollamaReady ? ` — ${t("unavailable")}` : ""}`,
                },
                { value: "template", label: t("src_template") },
              ]}
            />
          </Field>
          <Field label={t("visual_source")}>
            <Select
              value={source}
              onChange={setSource}
              options={SOURCES.map((s) => ({
                value: s,
                label: `${t(`vs_${s}`)}${caps && !sourceOk(s) ? ` — ${t("unavailable")}` : ""}`,
              }))}
            />
          </Field>
          <Field label={t("media_type")}>
            <Select
              value={media}
              onChange={setMedia}
              options={["mixed", "image", "video"].map((m) => ({ value: m, label: t(`mt_${m}`) }))}
            />
          </Field>
          <Field label={t("music")}>
            <Select
              value={music}
              onChange={setMusic}
              options={[
                { value: "auto", label: t("music_auto") },
                { value: "none", label: t("none") },
              ]}
            />
          </Field>
          <Field label={t("ai_video_mode")} hint={caps && !caps.ai_video?.ready ? t("no_video_provider_short") : t("ai_video_mode_hint")}>
            <Select
              value={aiVideo}
              onChange={setAiVideo}
              options={["off", "prefer", "only"].map((v) => ({ value: v, label: t(`aiv_${v}`) }))}
            />
          </Field>
          {aiVideo !== "off" && (
            <Field label={t("ai_video_scenes")}>
              <Select value={String(aiScenes)} onChange={setAiScenes} options={["1", "2", "3", "4", "6", "8", "12"]} />
            </Field>
          )}
        </div>
        {aiVideo !== "off" && (
          <Toggle checked={i2v} onChange={setI2v} label={t("ai_i2v_scenes")} />
        )}
        <Toggle checked={ownScript} onChange={setOwnScript} label={t("own_script")} />
        {lang === "km" && !ownScript && <p className="warn">{t("own_script_hint")}</p>}
        {ownScript && (
          <Field label={t("narration")}>
            <textarea
              rows={7}
              value={script}
              maxLength={10000}
              lang={lang}
              onChange={(e) => setScript(e.target.value)}
            />
          </Field>
        )}
        <details>
          <summary>{t("more_settings")}</summary>
          <RenderSettings
            options={options}
            onChange={setOptions}
            lang={lang}
            assets={assets}
            sampleText={ownScript ? script.slice(0, 200) : topic}
            onApplyPreset={(p) => setTemplate(p.id)}
          />
        </details>
        <p className="muted small">{t("ai_label_hint")}</p>
        <div className="row end gap">
          <button onClick={generate} disabled={!can || busy}>
            {busy ? <Spinner /> : <FiZap aria-hidden="true" />} {t("generate_reel")}
          </button>
        </div>
      </section>
      {jobId && <JobPanel key={jobId} id={jobId} onOpenEditor={openInEditor} />}
    </div>
  );
}
