import { FiFilm, FiPlus, FiTrash2, FiVideo } from "react-icons/fi";
import { useEffect, useState } from "react";
import { api, loadLocal, saveLocal } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import { JobPanel } from "../components/JobPanel.jsx";
import { RenderSettings, defaultOptions } from "../components/RenderSettings.jsx";
import { AssetPicker, AssetThumb, ErrorBox, Field, Select, Spinner, useAssets, useToast } from "../components/ui.jsx";
import { useVideoProviders } from "./AIVideo.jsx";
import { openInEditor } from "./Projects.jsx";

const KEY = "tufu.draft.movie";
const STYLES = ["cinematic", "realistic", "documentary", "animation", "historical", "fantasy", "nature", "educational"];

/** Short AI movie: premise -> characters + scenes -> free AI video clips or cinematic stills -> MP4. */
export default function Movie() {
  const { t } = useI18n();
  const toast = useToast();
  const { byId: assets, reload: reloadAssets } = useAssets();
  const { data: providers } = useVideoProviders();
  const d = loadLocal(KEY, {});
  const [premise, setPremise] = useState(d.premise || "");
  const [title, setTitle] = useState(d.title || "");
  const [lang, setLang] = useState(d.lang || "en");
  const [style, setStyle] = useState(d.style || "cinematic");
  const [seconds, setSeconds] = useState(d.seconds || 60);
  const [scenes, setScenes] = useState(d.scenes || 6);
  const [chars, setChars] = useState(d.chars || []);
  const [aiVideo, setAiVideo] = useState(d.aiVideo || "prefer");
  const [prodMode, setProdMode] = useState(d.prodMode || "");
  const [provider, setProvider] = useState(d.provider || "auto");
  const [aiScenes, setAiScenes] = useState(d.aiScenes || 6);
  const [onQuota, setOnQuota] = useState(d.onQuota || "fallback");
  const [seed, setSeed] = useState(d.seed ?? "");
  const [options, setOptions] = useState(d.options || { ...defaultOptions(), aspect: "16:9" });
  const [jobId, setJobId] = useState(d.jobId || null);
  const [picker, setPicker] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    saveLocal(KEY, { premise, title, lang, style, seconds, scenes, chars, aiVideo, prodMode, provider, aiScenes, onQuota, seed, options, jobId });
  }, [premise, title, lang, style, seconds, scenes, chars, aiVideo, prodMode, provider, aiScenes, onQuota, seed, options, jobId]);

  const setChar = (i, k, v) => setChars((cs) => cs.map((c, j) => (j === i ? { ...c, [k]: v } : c)));
  const ready = (providers?.providers || []).filter((p) => p.ready);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const opts = { ...options, quality: "final" };
      if (opts.voice?.provider === "upload") opts.voice = { ...opts.voice, provider: "edge" };
      const job = await api("/api/movies", {
        method: "POST",
        json: {
          premise: premise.trim(), title: title.trim(), lang, style, seconds: Number(seconds), scenes: Number(scenes),
          characters: chars.filter((c) => c.name.trim()).map((c) => ({ name: c.name.trim(), look: c.look.trim(), ref_asset_id: c.ref || null })),
          ai_video: aiVideo, ai_video_provider: provider, ai_video_scenes: Number(aiScenes), on_quota_exhausted: onQuota, production_mode: prodMode,
          seed: seed === "" ? null : Number(seed), music: opts.music?.asset_id || "auto",
          options: { ...opts, music: { ...opts.music, asset_id: null } },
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

  return (
    <div className="page">
      <header className="page-head">
        <h1><FiVideo className="inline-icon" aria-hidden="true" /> {t("nav_movie")}</h1>
        <p className="muted">{t("movie_d")}</p>
      </header>
      <ErrorBox error={error} />
      <section className="card">
        <Field label={t("movie_premise")}>
          <textarea rows={3} value={premise} maxLength={3000} lang={lang} onChange={(e) => setPremise(e.target.value)}
            placeholder={lang === "km" ? "ឧ. កូនស្រីអ្នកនេសាទនៅទន្លេសាប ស្វែងរកចង្កៀងដែលបាត់" : "e.g. A fisherman's daughter on the Tonle Sap searches for a lost lantern"} />
        </Field>
        <div className="grid-3">
          <Field label={t("title")}><input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} /></Field>
          <Field label={t("language")}>
            <Select value={lang} onChange={setLang} options={[{ value: "en", label: "English" }, { value: "km", label: "ភាសាខ្មែរ (Khmer)" }]} />
          </Field>
          <Field label={t("style")}>
            <Select value={style} onChange={setStyle} options={STYLES.map((s) => ({ value: s, label: t(`style_${s}`) }))} />
          </Field>
          <Field label={t("duration")}>
            <Select value={String(seconds)} onChange={(v) => setSeconds(Number(v))} options={["30", "45", "60", "90", "120", "180"].map((v) => ({ value: v, label: `${v}s` }))} />
          </Field>
          <Field label={t("movie_scenes")}>
            <Select value={String(scenes)} onChange={(v) => setScenes(Number(v))} options={["3", "4", "5", "6", "8", "10", "12"]} />
          </Field>
          <Field label={t("seed")} hint={t("movie_seed_hint")}>
            <input type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} placeholder={t("auto")} />
          </Field>
        </div>
      </section>

      <section className="card">
        <header className="row between wrap">
          <h2>{t("movie_characters")}</h2>
          <button className="ghost" onClick={() => setChars((c) => [...c, { name: "", look: "", ref: null }])} disabled={chars.length >= 6}>
            <FiPlus aria-hidden="true" /> {t("add")}
          </button>
        </header>
        <p className="muted small">{t("movie_characters_hint")}</p>
        {chars.map((c, i) => (
          <div key={i} className="grid-3 align-end">
            <Field label={t("name")}><input value={c.name} maxLength={40} onChange={(e) => setChar(i, "name", e.target.value)} /></Field>
            <Field label={t("movie_look")}>
              <input value={c.look} maxLength={300} onChange={(e) => setChar(i, "look", e.target.value)} placeholder="girl of 12, short black hair, red krama scarf" />
            </Field>
            <div className="row gap">
              {c.ref && assets[c.ref] ? <AssetThumb asset={assets[c.ref]} /> : null}
              <button className="ghost" onClick={() => setPicker(i)}>{t("movie_ref_image")}</button>
              {c.ref && <button className="ghost" onClick={() => setChar(i, "ref", null)}>{t("clear")}</button>}
              <button className="ghost danger-text" aria-label={t("delete")} onClick={() => setChars((cs) => cs.filter((_, j) => j !== i))}>
                <FiTrash2 aria-hidden="true" />
              </button>
            </div>
          </div>
        ))}
        {picker !== null && (
          <AssetPicker kind="image" initial={chars[picker]?.ref ? [chars[picker].ref] : []} onClose={() => setPicker(null)}
            onDone={(ids) => { setChar(picker, "ref", ids[0] || null); reloadAssets(); setPicker(null); }} />
        )}
      </section>

      <section className="card">
        <h2>{t("ai_video")}</h2>
        <div className="grid-3">
          <Field label={t("rv_mode")} hint={t("movie_mode_hint")}>
            <Select value={prodMode} onChange={setProdMode} options={[{ value: "", label: t("movie_mode_default") },
              ...["REALISTIC_VIDEO", "ANIMATED_VIDEO", "HYBRID_VIDEO", "IMAGE_MOTION"].map((v) => ({ value: v, label: t(`mode_${v}`) }))]} />
          </Field>
          <Field label={t("ai_video_mode")} hint={providers && !ready.length ? t("no_video_provider_short") : t("movie_ai_hint")}>
            <Select value={aiVideo} onChange={setAiVideo} options={["off", "prefer", "only"].map((v) => ({ value: v, label: t(`aiv_${v}`) }))} />
          </Field>
          {aiVideo !== "off" && (
            <>
              <Field label={t("provider")}>
                <Select value={provider} onChange={setProvider} options={[{ value: "auto", label: t("auto_fallback") },
                  ...(providers?.providers || []).map((p) => ({ value: p.name, label: `${p.label}${p.ready ? "" : ` — ${t("unavailable")}`}` }))]} />
              </Field>
              <Field label={t("ai_video_scenes")}>
                <Select value={String(aiScenes)} onChange={setAiScenes} options={["1", "2", "3", "4", "6", "8", "12"]} />
              </Field>
              <Field label={t("on_quota_exhausted")}>
                <Select value={onQuota} onChange={setOnQuota} options={[{ value: "fallback", label: t("quota_fallback") }, { value: "pause", label: t("quota_pause") }]} />
              </Field>
            </>
          )}
        </div>
        <p className="muted small">{t("movie_honesty")}</p>
      </section>

      <section className="card">
        <details>
          <summary>{t("more_settings")}</summary>
          <RenderSettings options={options} onChange={setOptions} lang={lang} assets={assets} sampleText={premise} />
        </details>
        <div className="row end gap">
          <button onClick={create} disabled={premise.trim().length < 5 || busy}>
            {busy ? <Spinner /> : <FiFilm aria-hidden="true" />} {t("movie_create")}
          </button>
        </div>
      </section>
      {jobId && <JobPanel key={jobId} id={jobId} onOpenEditor={openInEditor} />}
    </div>
  );
}
