import { useEffect, useRef, useState } from "react";
import { FiPlay, FiTrash2 } from "react-icons/fi";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import VoiceCleaner from "../components/VoiceCleaner.jsx";
import {
  AssetPicker,
  Empty,
  ErrorBox,
  Field,
  Select,
  Spinner,
  useAssets,
  useToast,
} from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

const EMPTY = {
  name: "",
  engine: "voxcpm",
  lang: "any",
  edge_voice: "",
  rate: 0,
  design: "",
  emotion: "",
  ref_asset_id: null,
  ref_text: "",
  consent: false,
  consent_statement: "",
  cfg: 2.0,
  steps: 10,
  seed: null,
};

/** VoxCPM2 engine status line (shared with RenderSettings). */
export function VoxStatus({ status }) {
  const { t } = useI18n();
  if (!status) return null;
  if (status.ready)
    return (
      <p className="muted small">
        VoxCPM2 ✓ {status.loaded ? t("vox_loaded") : t("vox_lazy")}
      </p>
    );
  return <p className="warn small">{status.reason || t("vox_unavailable")}</p>;
}

/** Piper: local CPU voices downloaded on request from the official voice list (licence per voice). */
function PiperCard() {
  const { t } = useI18n();
  const toast = useToast();
  const [data, setData] = useState(null);
  const [lang, setLang] = useState("en");
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState(false);
  const load = (l = lang) => api(`/api/voices/piper?lang=${l}`).then(setData).catch((e) => toast(e.message, "error"));
  useEffect(() => {
    load(lang);
  }, [lang]);
  const download = async () => {
    setBusy(true);
    try {
      await api("/api/voices/piper/download", { method: "POST", json: { key: pick } });
      toast(t("piper_downloaded"));
      load();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="card">
      <h2>Piper TTS</h2>
      <p className="muted small">{t("piper_note")}</p>
      {data && !data.installed && <p className="warn small">{data.reason}</p>}
      <p className="warn small">{t("piper_no_khmer")}</p>
      {data?.installed_voices?.length ? (
        <ul className="small">
          {data.installed_voices.map((v) => (
            <li key={v.key}>
              <strong>{v.key}</strong> · {v.language} · {v.size_mb} MB
              {v.model_card && (
                <details><summary>{t("licence_card")}</summary><pre className="small">{v.model_card}</pre></details>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">{t("piper_none")}</p>
      )}
      <div className="grid-3 align-end">
        <Field label={t("language")}>
          <Select value={lang} onChange={setLang} options={["en", "fr", "de", "es", "vi", "zh"].map((v) => ({ value: v, label: v }))} />
        </Field>
        <Field label={t("voice_name")}>
          <Select value={pick} onChange={setPick} options={[{ value: "", label: "–" },
            ...(data?.catalog || []).map((v) => ({ value: v.key, label: `${v.key} (${v.quality}, ${v.size_mb} MB)${v.installed ? " ✓" : ""}` }))]} />
        </Field>
        <button onClick={download} disabled={!pick || busy}>{busy ? <Spinner /> : null} {t("download")}</button>
      </div>
      {data?.catalog_error && <p className="danger-text small">{data.catalog_error}</p>}
    </section>
  );
}

export default function Voices() {
  const { t } = useI18n();
  const toast = useToast();
  const { byId } = useAssets("audio");
  const [presets, setPresets] = useState(null);
  const [caps, setCaps] = useState(null);
  const [status, setStatus] = useState(null);
  const [form, setForm] = useState(EMPTY);
  const [picker, setPicker] = useState(false);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState("");
  const audioRef = useRef(null);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const reload = () =>
    api("/api/voices/presets")
      .then(setPresets)
      .catch((e) => setError(e));
  useEffect(() => {
    reload();
    api("/api/capabilities").then(setCaps).catch(() => {});
    api("/api/voices/status")
      .then((s) => setStatus(s.voxcpm))
      .catch(() => {});
  }, []);
  const emotions = [].concat(caps?.tts?.voxcpm?.emotions || []);
  const edgeVoices = [...(caps?.voices?.en || []), ...(caps?.voices?.km || [])];

  async function save() {
    setBusy("save");
    setError(null);
    try {
      const body = { ...form, seed: form.seed === "" ? null : form.seed };
      if (!body.ref_asset_id) {
        delete body.consent_statement;
        body.consent = false;
      }
      await api("/api/voices/presets", { method: "POST", json: body });
      toast(t("saved"));
      setForm(EMPTY);
      reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }
  async function remove(p) {
    if (!(await ask(`${t("delete")} “${p.name}”?`, { danger: true }))) return;
    try {
      await api(`/api/voices/presets/${p.id}`, { method: "DELETE" });
      reload();
    } catch (e) {
      toast(e.message, "error");
    }
  }
  async function preview(p) {
    setBusy(p.id);
    try {
      const lang = p.lang === "km" ? "km" : "en";
      const res = await api("/api/tts/preview", {
        method: "POST",
        json: {
          text: lang === "km" ? "សួស្តី នេះជាការសាកល្បងសំឡេង។" : "Hello, this is a voice preview.",
          lang,
          provider: p.engine,
          preset_id: p.id,
        },
      });
      audioRef.current.src = URL.createObjectURL(await res.blob());
      await audioRef.current.play();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy("");
    }
  }
  async function unload() {
    await api("/api/voices/voxcpm/unload", { method: "POST" }).catch(() => {});
    api("/api/voices/status").then((s) => setStatus(s.voxcpm)).catch(() => {});
    toast(t("vox_unloaded"));
  }

  const ref = form.ref_asset_id && byId[form.ref_asset_id];
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("nav_voices")}</h1>
        <p className="muted">{t("voices_intro")}</p>
      </header>
      <VoiceCleaner onSaved={reload} />
      <PiperCard />
      <section className="card">
        <h2>VoxCPM2</h2>
        <VoxStatus status={status} />
        {status?.reachable && (
          <p className="muted small">
            RAM {Math.round(status.rss_mb || 0)} MB · torch {status.torch} · voxcpm{" "}
            {status.voxcpm}{" "}
            {status.loaded && (
              <button className="ghost small" onClick={unload}>
                {t("vox_unload")}
              </button>
            )}
          </p>
        )}
      </section>
      <section className="card">
        <h2>{t("voice_presets")}</h2>
        <ErrorBox error={error} />
        {presets && presets.length === 0 && <Empty>{t("no_voice_presets")}</Empty>}
        <ul className="list">
          {(presets || []).map((p) => (
            <li key={p.id} className="row gap">
              <b>{p.name}</b>
              <span className="chip">{p.engine === "edge" ? "Edge" : "VoxCPM2"}</span>
              {p.cloned && <span className="chip">{t("cloned_voice")}</span>}
              <span className="muted small">
                {p.engine === "edge" ? p.edge_voice : [p.design, p.emotion].filter(Boolean).join(" · ")}
              </span>
              <span className="spacer" />
              <button
                className="ghost small"
                onClick={() => preview(p)}
                disabled={busy === p.id}
                aria-label={`${t("preview_voice")} ${p.name}`}
              >
                <FiPlay aria-hidden="true" /> {busy === p.id ? "…" : t("preview_voice")}
              </button>
              <button className="ghost small" onClick={() => remove(p)} aria-label={`${t("delete")} ${p.name}`}>
                <FiTrash2 aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
        <audio ref={audioRef} hidden />
      </section>
      <section className="card">
        <h2>{t("new_voice_preset")}</h2>
        <div className="grid-3">
          <Field label={t("name")}>
            <input value={form.name} maxLength={80} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label={t("engine")}>
            <Select
              value={form.engine}
              onChange={(v) => set("engine", v)}
              options={[
                { value: "voxcpm", label: `VoxCPM2 (${t("x_local")})` },
                { value: "edge", label: `Edge TTS (${t("x_online")})` },
              ]}
            />
          </Field>
          <Field label={t("language")}>
            <Select
              value={form.lang}
              onChange={(v) => set("lang", v)}
              options={[
                { value: "any", label: "EN + ខ្មែរ" },
                { value: "en", label: "English" },
                { value: "km", label: "ខ្មែរ" },
              ]}
            />
          </Field>
        </div>
        {form.engine === "edge" ? (
          <Field label={t("voice_name")}>
            <Select
              value={form.edge_voice}
              onChange={(v) => set("edge_voice", v)}
              options={[{ value: "", label: "–" }, ...edgeVoices.map((v) => ({ value: v.id, label: v.label }))]}
            />
          </Field>
        ) : (
          <>
            <div className="grid-2">
              <Field label={t("voice_design")} hint={t("voice_design_hint")}>
                <input
                  value={form.design}
                  maxLength={300}
                  placeholder="young woman, gentle and clear"
                  onChange={(e) => set("design", e.target.value)}
                />
              </Field>
              <Field label={t("emotion")}>
                <Select
                  value={form.emotion}
                  onChange={(v) => set("emotion", v)}
                  options={[{ value: "", label: "–" }, ...emotions.map((e) => ({ value: e, label: t(`emo_${e}`) }))]}
                />
              </Field>
            </div>
            <fieldset>
              <legend>{t("clone_voice")}</legend>
              <p className="muted small">{t("clone_hint")}</p>
              <div className="row gap">
                {ref && <span className="chip">{ref.filename}</span>}
                <button className="ghost" type="button" onClick={() => setPicker(true)}>
                  {t("choose_media")}
                </button>
                {form.ref_asset_id && (
                  <button className="ghost" type="button" onClick={() => set("ref_asset_id", null)}>
                    {t("remove")}
                  </button>
                )}
              </div>
              {form.ref_asset_id && (
                <>
                  <Field label={t("ref_transcript")} hint={t("ref_transcript_hint")}>
                    <textarea rows={2} maxLength={2000} value={form.ref_text} onChange={(e) => set("ref_text", e.target.value)} />
                  </Field>
                  <label className="row gap">
                    <input type="checkbox" checked={form.consent} onChange={(e) => set("consent", e.target.checked)} />
                    <span>{t("consent_check")}</span>
                  </label>
                  <Field label={t("consent_statement")} hint={t("consent_hint")}>
                    <textarea
                      rows={2}
                      maxLength={500}
                      value={form.consent_statement}
                      onChange={(e) => set("consent_statement", e.target.value)}
                    />
                  </Field>
                </>
              )}
            </fieldset>
            <details>
              <summary>{t("advanced")}</summary>
              <div className="grid-3">
                <Field label="CFG">
                  <input type="number" min="0.5" max="5" step="0.1" value={form.cfg} onChange={(e) => set("cfg", Number(e.target.value))} />
                </Field>
                <Field label={t("steps")}>
                  <input type="number" min="4" max="50" value={form.steps} onChange={(e) => set("steps", Number(e.target.value))} />
                </Field>
                <Field label="Seed">
                  <input
                    type="number"
                    min="0"
                    value={form.seed ?? ""}
                    onChange={(e) => set("seed", e.target.value === "" ? null : Number(e.target.value))}
                  />
                </Field>
              </div>
            </details>
          </>
        )}
        <button onClick={save} disabled={!form.name.trim() || busy === "save"}>
          {t("save")}
        </button>
        {picker && (
          <AssetPicker
            kind="audio"
            multiple={false}
            onClose={() => setPicker(false)}
            onDone={(ids) => {
              set("ref_asset_id", ids[0] || null);
              setPicker(false);
            }}
          />
        )}
      </section>
    </div>
  );
}
