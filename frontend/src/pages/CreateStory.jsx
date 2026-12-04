import { FiAlertTriangle } from "react-icons/fi";
import { useEffect, useState } from "react";
import { api, loadLocal, saveLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { JobPanel } from "../components/JobPanel.jsx";
import {
  RenderSettings,
  defaultOptions,
} from "../components/RenderSettings.jsx";
import { StoryboardEditor } from "../components/StoryboardEditor.jsx";
import {
  AssetPicker,
  AssetThumb,
  ErrorBox,
  Field,
  Select,
  Spinner,
  useAssets,
  useToast,
} from "../components/ui.jsx";

const DRAFT_KEY = (mode) => `tufu.draft.${mode}`;

export default function CreateStory({ mode, initial }) {
  const { t } = useI18n();
  const toast = useToast();
  const { byId: assets, reload } = useAssets();
  const draft = initial || loadLocal(DRAFT_KEY(mode), null);
  const [step, setStep] = useState(draft?.storyboard ? 1 : 0);
  const [lang, setLang] = useState(draft?.lang || "en");
  const [seconds, setSeconds] = useState(draft?.seconds || 30);
  const [topic, setTopic] = useState(draft?.topic || "");
  const [provider, setProvider] = useState(
    draft?.provider || (mode === "text" ? "manual" : "manual"),
  );
  const [images, setImages] = useState(draft?.images || []);
  const [storyboard, setStoryboard] = useState(draft?.storyboard || null);
  const [options, setOptions] = useState(draft?.options || defaultOptions());
  const [title, setTitle] = useState(draft?.title || "");
  const [schedule, setSchedule] = useState(draft?.scheduled_for || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [jobId, setJobId] = useState(null);
  const [picker, setPicker] = useState(false);
  const [caps, setCaps] = useState(null);

  useEffect(() => {
    api("/api/capabilities")
      .then(setCaps)
      .catch(() => {});
  }, []);
  useEffect(() => {
    // keep an unsent draft per mode in this browser
    saveLocal(DRAFT_KEY(mode), {
      lang,
      seconds,
      topic,
      provider,
      images,
      storyboard,
      options,
      title,
      scheduled_for: schedule,
    });
  }, [
    mode,
    lang,
    seconds,
    topic,
    provider,
    images,
    storyboard,
    options,
    title,
    schedule,
  ]);

  async function buildStoryboard() {
    setBusy(true);
    setError(null);
    try {
      const sb = await api("/api/storyboard", {
        method: "POST",
        json: {
          topic,
          lang,
          seconds: Number(seconds),
          provider,
          asset_ids: mode === "image" ? images : [],
        },
      });
      setStoryboard(sb);
      setTitle(sb.title || title);
      setStep(1);
      setOptions((o) => ({ ...o, voice: { ...o.voice, voice: "" } }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function render(quality) {
    setBusy(true);
    setError(null);
    try {
      const sb = {
        ...storyboard,
        lang,
        scenes: storyboard.scenes.map((s) => ({
          ...s,
          duration: Number(s.duration),
        })),
      };
      const job = await api("/api/render/story", {
        method: "POST",
        json: {
          mode,
          title: title || sb.title,
          storyboard: sb,
          options: { ...options, quality },
          scheduled_for: schedule,
        },
      });
      setJobId(job.id);
      setStep(3);
      toast(`${t("queued")}: ${job.title || job.id.slice(0, 8)}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const ollamaReady = caps?.ollama?.reachable && caps?.ollama?.model_available;
  const canBuild =
    mode === "image" ? images.length > 0 : topic.trim().length > 0;
  const steps = [
    t("topic"),
    t("storyboard"),
    `${t("voice")} · ${t("captions")}`,
    t("outputs"),
  ];

  return (
    <div className="page">
      <header className="page-head">
        <h1>{mode === "image" ? t("mode_image") : t("mode_text")}</h1>
        <ol className="stepper">
          {steps.map((s, i) => (
            <li
              key={s}
              className={i === step ? "current" : i < step ? "done" : ""}
            >
              <button
                type="button"
                className="ghost"
                disabled={i > 0 && !storyboard}
                onClick={() => setStep(i)}
                aria-current={i === step ? "step" : undefined}
              >
                {i + 1}. {s}
              </button>
            </li>
          ))}
        </ol>
      </header>
      <ErrorBox error={error} />

      {step === 0 && (
        <section className="card">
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
                options={["15", "30", "45", "60", "90"].map((v) => ({
                  value: v,
                  label: `${v}s`,
                }))}
              />
            </Field>
            <Field label={t("script_source")}>
              <Select
                value={provider}
                onChange={setProvider}
                options={[
                  { value: "manual", label: t("src_manual") },
                  { value: "template", label: t("src_template") },
                  {
                    value: "ollama",
                    label: `${t("src_ollama")}${caps && !ollamaReady ? ` — ${t("unavailable")}` : ""}`,
                  },
                ]}
              />
            </Field>
          </div>
          {provider === "ollama" && caps && !ollamaReady && (
            <p className="warn">
              {caps.ollama.reachable
                ? `${t("pull_model")} ${caps.ollama.model}`
                : `Ollama: ${t("unavailable")} (${caps.ollama.url})`}
            </p>
          )}
          <Field
            label={
              mode === "image" ? `${t("narration")} (optional)` : t("topic")
            }
          >
            <textarea
              rows={7}
              value={topic}
              maxLength={10000}
              onChange={(e) => setTopic(e.target.value)}
              lang={lang}
              placeholder={
                lang === "km"
                  ? "សរសេរប្រធានបទ ឬស្គ្រីបរបស់អ្នកនៅទីនេះ…"
                  : "Write your topic (for AI/template) or your full narration script…"
              }
            />
          </Field>
          <Field
            label={`${t("images")} ${mode === "image" ? "" : "(optional)"}`}
          >
            <div className="thumb-row">
              {images.map(
                (id) =>
                  assets[id] && (
                    <AssetThumb
                      key={id}
                      asset={assets[id]}
                      small
                      onClick={() => setPicker(true)}
                    />
                  ),
              )}
              <button
                type="button"
                className="ghost"
                onClick={() => setPicker(true)}
              >
                + {t("choose_media")}
              </button>
            </div>
          </Field>
          {mode === "text" && images.length > 0 && (
            <p className="muted small">
              Images will be assigned to scenes in order after building the
              storyboard.
            </p>
          )}
          <div className="row end gap">
            <button onClick={buildStoryboard} disabled={!canBuild || busy}>
              {busy ? <Spinner /> : null} {t("build_storyboard")}
            </button>
          </div>
          <p className="muted small">{t("disclaimer_media")}</p>
          {picker && (
            <AssetPicker
              kind="image"
              multiple
              initial={images}
              onClose={() => setPicker(false)}
              onDone={(ids) => {
                setImages(ids);
                setPicker(false);
                reload();
              }}
            />
          )}
        </section>
      )}

      {step === 1 && storyboard && (
        <section className="card">
          {(storyboard.warnings || []).map((w) => (
            <p key={w} className="warn" role="status">
              <FiAlertTriangle className="inline-icon" aria-hidden="true" /> {w}
            </p>
          ))}
          <StoryboardEditor
            storyboard={storyboard}
            assets={assets}
            onAssetsChanged={reload}
            aspect={options.aspect}
            onChange={(sb) => {
              setStoryboard(sb);
              if (sb.title !== undefined) setTitle(sb.title);
              if (mode === "text" && images.length) {
                /* keep */
              }
            }}
          />
          {mode === "text" &&
            images.length > 0 &&
            !storyboard.scenes.some((s) => s.asset_id) && (
              <button
                type="button"
                className="ghost small"
                onClick={() =>
                  setStoryboard({
                    ...storyboard,
                    scenes: storyboard.scenes.map((s, i) => ({
                      ...s,
                      asset_id: images[i % images.length],
                      template: null,
                    })),
                  })
                }
              >
                Use my {images.length} image(s) for scenes
              </button>
            )}
          <div className="row end gap">
            <button className="ghost" onClick={() => setStep(0)}>
              {t("back")}
            </button>
            <button onClick={() => setStep(2)}>{t("next")}</button>
          </div>
        </section>
      )}

      {step === 2 && storyboard && (
        <section className="card">
          <RenderSettings
            options={options}
            onChange={setOptions}
            lang={lang}
            assets={assets}
            sampleText={storyboard.scenes.find((s) => s.narration)?.narration}
            onApplyPreset={(p) =>
              setStoryboard((sb) => ({
                ...sb,
                scenes: sb.scenes.map((sc, i) => ({
                  ...sc,
                  transition: i > 0 && p.settings.transition ? p.settings.transition : sc.transition,
                  motion: p.settings.motion || sc.motion,
                })),
              }))
            }
          />
          <div className="grid-2">
            <Field label={t("title")}>
              <input
                value={title}
                maxLength={200}
                onChange={(e) => setTitle(e.target.value)}
              />
            </Field>
            <Field label={t("schedule")}>
              <input
                type="date"
                value={schedule}
                onChange={(e) => setSchedule(e.target.value)}
              />
            </Field>
          </div>
          <div className="row end gap wrap">
            <button className="ghost" onClick={() => setStep(1)}>
              {t("back")}
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => render("preview")}
            >
              {t("render_preview")}
            </button>
            <button disabled={busy} onClick={() => render("final")}>
              {t("render_final")}
            </button>
          </div>
        </section>
      )}

      {step === 3 &&
        (jobId ? (
          <JobPanel id={jobId} />
        ) : (
          <p className="muted">{t("empty_storyboard")}</p>
        ))}
      {step === 3 && (
        <div className="row end">
          <button className="ghost" onClick={() => setStep(2)}>
            {t("back")}
          </button>
        </div>
      )}
    </div>
  );
}
