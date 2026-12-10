import { useEffect, useRef, useState } from "react";
import { api, uploadAsset, waitJob } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import AutoClone from "./AutoClone.jsx";
import { AssetPicker, ErrorBox, Field, Select, Spinner, useToast } from "./ui.jsx";

const OPTS = { auto: true, music: true, noise: true, echo: "auto", trim: true, normalize: true };
const ACCEPT = ".wav,.mp3,.m4a,.aac,.flac,.ogg,.mp4,.mov,.webm,audio/*,video/*";

function num(v, unit = "") {
  return v === null || v === undefined ? "–" : `${v}${unit}`;
}

function Measures({ before, after }) {
  const { t } = useI18n();
  const rows = [
    ["vc_m_duration", "duration", " s"],
    ["vc_m_speech", "speech_seconds", " s"],
    ["vc_m_speech_db", "speech_db", " dB"],
    ["vc_m_pause_db", "pause_db", " dB"],
    ["vc_m_snr", "snr_db", " dB"],
    ["vc_m_flat", "pause_flatness", ""],
    ["vc_m_clip", "clipped_samples", ""],
    ["vc_m_echo", "echo_decay_ms", " ms"],
  ];
  return (
    <table className="small">
      <thead>
        <tr>
          <th scope="col">{t("vc_measure")}</th>
          <th scope="col">{t("vc_original")}</th>
          <th scope="col">{t("vc_cleaned")}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, k, u]) => (
          <tr key={k}>
            <td>{t(label)}</td>
            <td>{num(before?.[k], u)}</td>
            <td>{num(after?.[k], u)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Player({ label, url, img }) {
  if (!url) return null;
  return (
    <div className="stack">
      <strong className="small">{label}</strong>
      {img && <img src={img} alt="" style={{ width: "100%", maxWidth: 900, height: 80, objectFit: "fill" }} />}
      <audio controls preload="none" src={url} style={{ width: "100%" }} aria-label={label} />
    </div>
  );
}

/** AI Voice Cleaner: upload / pick a recording, clean it (music, noise, silence, loudness), compare, save, clone. */
export default function VoiceCleaner({ onSaved }) {
  const { t: t0 } = useI18n();
  const t = (k, p) => Object.entries(p || {}).reduce((s, [a, b]) => s.replaceAll(`{${a}}`, String(b ?? "")), t0(k));
  const toast = useToast();
  const [st, setSt] = useState(null);
  const [asset, setAsset] = useState(null);
  const [opts, setOpts] = useState(OPTS);
  const [range, setRange] = useState(["", ""]);
  const [segment, setSegment] = useState(["", ""]);
  const [speaker, setSpeaker] = useState("");
  const [picker, setPicker] = useState(false);
  const [upPct, setUpPct] = useState(null);
  const [job, setJob] = useState(null);
  const [res, setRes] = useState(null);
  const [error, setError] = useState(null);
  const [save, setSave] = useState({ name: "", lang: "km", ref_text: "", consent: false, consent_statement: "", original: false });
  const [cmp, setCmp] = useState({ text: "", lang: "km" });
  const [busy, setBusy] = useState("");
  const abort = useRef(null);
  const so = (k, v) => setOpts((o) => ({ ...o, [k]: v }));

  useEffect(() => {
    api("/api/voice-cleaner/status").then(setSt).catch(() => {});
    return () => abort.current?.abort();
  }, []);

  const loadCleaning = (id) => api(`/api/voice-cleaner/cleanings/${id}`).then(setRes);

  async function onFile(e) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setError(null);
    setRes(null);
    try {
      setUpPct(0);
      const a = await uploadAsset(f, { license: "user-owned", source: "voice-cleaner upload", onProgress: setUpPct });
      setAsset(a);
    } catch (err) {
      setError(err);
    } finally {
      setUpPct(null);
    }
  }

  async function pick(ids) {
    setPicker(false);
    if (!ids[0]) return;
    setRes(null);
    try {
      setAsset(await api(`/api/assets/${ids[0]}`));
    } catch (err) {
      setError(err);
    }
  }

  async function clean(extra = {}) {
    if (!asset) return;
    setError(null);
    const body = { asset_id: asset.id, ...opts, echo: opts.echo };
    if (range[0] !== "" && range[1] !== "") body.range = [Number(range[0]), Number(range[1])];
    if (speaker !== "") body.speaker = Number(speaker);
    Object.assign(body, extra);
    try {
      const c = await api("/api/voice-cleaner/clean", { method: "POST", json: body });
      if (c.reused || !c.job) {
        setRes(c);
        toast(t("vc_reused"));
        return;
      }
      abort.current = new AbortController();
      setJob(c.job);
      await waitJob(c.job.id, { onProgress: setJob, signal: abort.current.signal });
      await loadCleaning(c.id);
    } catch (err) {
      if (err.name !== "AbortError") setError(err);
      if (res?.id) loadCleaning(res.id).catch(() => {});
    } finally {
      setJob(null);
    }
  }

  async function cancel() {
    if (!job) return;
    await api(`/api/jobs/${job.id}/cancel`, { method: "POST" }).catch(() => {});
    toast(t("vc_cancelled"));
  }

  async function saveVoice() {
    setBusy("save");
    setError(null);
    try {
      const p = await api("/api/voices/presets", {
        method: "POST",
        json: {
          name: save.name,
          engine: "voxcpm",
          lang: save.lang,
          ref_asset_id: asset.id,
          ref_text: save.ref_text,
          consent: save.consent,
          consent_statement: save.consent_statement,
          use_original_reference: save.original,
        },
      });
      toast(p.reference === "cleaned" ? t("vc_saved_clean") : t("vc_saved_original"));
      onSaved?.();
    } catch (err) {
      setError(err);
    } finally {
      setBusy("");
    }
  }

  async function compare() {
    setBusy("compare");
    setError(null);
    try {
      const j = await api(`/api/voice-cleaner/cleanings/${res.id}/compare`, {
        method: "POST",
        json: { ...cmp, ref_text: save.ref_text, consent: save.consent, consent_statement: save.consent_statement },
      });
      abort.current = new AbortController();
      setJob(j);
      await waitJob(j.id, { onProgress: setJob, signal: abort.current.signal });
      await loadCleaning(res.id);
    } catch (err) {
      if (err.name !== "AbortError") setError(err);
    } finally {
      setJob(null);
      setBusy("");
    }
  }

  const svc = st?.service;
  const r = res?.result || {};
  const u = res?.urls || {};
  const done = res?.status === "done";
  const speakers = r.speakers || 1;
  return (
    <section className="card" aria-labelledby="vc-title">
      <h2 id="vc-title">{t("vc_title")}</h2>
      <p className="muted small">{t("vc_intro")}</p>
      {st && (
        <p className={svc?.reachable ? "muted small" : "warn small"}>
          {svc?.reachable
            ? t("vc_service_ok", {
                dev: svc.device,
                demucs: svc.demucs?.present ? "✓" : t("vc_on_first_use"),
                df: svc.deepfilter?.present ? "✓" : "✗",
              })
            : `${t("vc_service_off")} ${svc?.reason || ""}`}
          {" · "}
          {t("vc_ref_rate", { sr: st.reference?.sample_rate, min: st.reference?.min_seconds, max: st.reference?.max_seconds })}
        </p>
      )}
      <ErrorBox error={error} />
      <div className="row gap wrap">
        <label className="button ghost">
          {t("vc_upload")}
          <input type="file" accept={ACCEPT} onChange={onFile} hidden />
        </label>
        <button className="ghost" type="button" onClick={() => setPicker(true)}>
          {t("choose_media")}
        </button>
        {upPct !== null && <span className="small">{Math.round(upPct)} %</span>}
        {asset && (
          <span className="chip">
            {asset.original_name || asset.filename} · {Math.round(asset.duration || 0)} s
          </span>
        )}
      </div>
      {asset && <AutoClone asset={asset} onSaved={onSaved} />}
      {asset && (
        <>
          <fieldset>
            <legend>{t("vc_settings")}</legend>
            <div className="row gap wrap">
              {["auto", "music", "noise", "trim", "normalize"].map((k) => (
                <label key={k} className="row gap">
                  <input type="checkbox" checked={!!opts[k]} onChange={(e) => so(k, e.target.checked)} />
                  <span>{t(`vc_opt_${k}`)}</span>
                </label>
              ))}
              <Field label={t("vc_opt_echo")}>
                <Select
                  value={opts.echo}
                  onChange={(v) => so("echo", v)}
                  options={[
                    { value: "auto", label: t("vc_auto") },
                    { value: "true", label: t("vc_on") },
                    { value: "false", label: t("vc_off") },
                  ]}
                />
              </Field>
            </div>
            <div className="row gap wrap">
              <Field label={t("vc_trim_from")}>
                <input type="number" min="0" step="0.1" value={range[0]} onChange={(e) => setRange([e.target.value, range[1]])} />
              </Field>
              <Field label={t("vc_trim_to")}>
                <input type="number" min="0" step="0.1" value={range[1]} onChange={(e) => setRange([range[0], e.target.value])} />
              </Field>
            </div>
          </fieldset>
          <div className="row gap">
            <button onClick={() => clean()} disabled={!!job}>
              {job ? <Spinner /> : null} {t("vc_clean")}
            </button>
            {job && (
              <>
                <span className="small" role="status">
                  {Math.round(job.progress || 0)} % · {job.message}
                </span>
                <button className="ghost small" onClick={cancel}>
                  {t("cancel")}
                </button>
              </>
            )}
          </div>
        </>
      )}
      {res && (
        <div className="stack">
          <p className={done ? "small" : "warn small"} role="status">
            <strong>{t(`vc_status_${res.status}`)}</strong>
            {r.recommended && done && <> · {t(r.recommended === "cleaned" ? "vc_rec_cleaned" : "vc_rec_original")}</>}
            {r.seconds !== undefined && <> · {t("vc_took", { s: r.seconds })}</>}
          </p>
          {(r.problems || []).map((p) => (
            <p key={p} className="warn small">
              {p}
            </p>
          ))}
          {r.error && <p className="warn small">{r.error}</p>}
          <ul className="small">
            {(r.steps || []).map((s) => (
              <li key={s.step} className={s.warning ? "warn" : ""}>
                {s.done ? "✓" : "–"} <strong>{t(`vc_step_${s.step}`)}</strong>: {s.detail}
              </li>
            ))}
            {(r.selection_notes || []).map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
          <Player label={t("vc_original")} url={u["original.wav"]} img={u["original.png"]} />
          <Player label={t("vc_cleaned")} url={u["cleaned.wav"]} img={u["cleaned.png"]} />
          <Player label={t("vc_removed")} url={u["rest.wav"] || u["removed-noise.wav"]} />
          <Player label={t("vc_reference")} url={u["reference.wav"]} />
          <Player label={t("vc_reference_orig")} url={u["reference-original.wav"]} />
          {r.before && <Measures before={r.before} after={r.after} />}
          {(r.before?.warnings || []).length > 0 && (
            <details>
              <summary className="small">{t("vc_warnings")}</summary>
              <ul className="small">
                {r.before.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </details>
          )}
          {r.selected?.length > 0 && (
            <p className="muted small">
              {t("vc_selected", { n: r.selected.length, s: r.reference_seconds })}{" "}
              {r.selected.map((s) => `${s.start}–${s.end}`).join(", ")}
            </p>
          )}
          <div className="row gap wrap">
            {speakers > 1 && (
              <Field label={t("vc_speaker", { n: speakers })} hint={r.speaker_method}>
                <Select
                  value={speaker}
                  onChange={setSpeaker}
                  options={[
                    { value: "", label: t("vc_auto") },
                    ...Array.from({ length: speakers }, (_, i) => ({ value: String(i), label: `${t("vc_speaker_n")} ${i + 1}` })),
                  ]}
                />
              </Field>
            )}
            <Field label={t("vc_segment_from")}>
              <input type="number" min="0" step="0.1" value={segment[0]} onChange={(e) => setSegment([e.target.value, segment[1]])} />
            </Field>
            <Field label={t("vc_segment_to")}>
              <input type="number" min="0" step="0.1" value={segment[1]} onChange={(e) => setSegment([segment[0], e.target.value])} />
            </Field>
            <button
              className="ghost"
              disabled={!!job}
              onClick={() =>
                clean(segment[0] !== "" && segment[1] !== "" ? { segment: [Number(segment[0]), Number(segment[1])] } : {})
              }
            >
              {t("vc_rebuild")}
            </button>
            {u["reference.wav"] && (
              <a className="button ghost" href={`${u["reference.wav"]}?download=true`}>
                {t("vc_download")}
              </a>
            )}
          </div>
          {done && (
            <fieldset>
              <legend>{t("vc_clone")}</legend>
              <p className="muted small">{t("vc_clone_hint")}</p>
              <div className="row gap wrap">
                <Field label={t("name")}>
                  <input value={save.name} maxLength={80} onChange={(e) => setSave({ ...save, name: e.target.value })} />
                </Field>
                <Field label={t("language")}>
                  <Select
                    value={save.lang}
                    onChange={(v) => setSave({ ...save, lang: v })}
                    options={[
                      { value: "km", label: "ខ្មែរ" },
                      { value: "en", label: "English" },
                    ]}
                  />
                </Field>
              </div>
              <Field label={t("ref_transcript")} hint={t("ref_transcript_hint")}>
                <textarea rows={2} maxLength={2000} value={save.ref_text} onChange={(e) => setSave({ ...save, ref_text: e.target.value })} />
              </Field>
              <label className="row gap">
                <input type="checkbox" checked={save.original} onChange={(e) => setSave({ ...save, original: e.target.checked })} />
                <span>{t("vc_use_original")}</span>
              </label>
              <label className="row gap">
                <input type="checkbox" checked={save.consent} onChange={(e) => setSave({ ...save, consent: e.target.checked })} />
                <span>{t("consent_check")}</span>
              </label>
              <Field label={t("consent_statement")} hint={t("consent_hint")}>
                <textarea
                  rows={2}
                  maxLength={500}
                  value={save.consent_statement}
                  onChange={(e) => setSave({ ...save, consent_statement: e.target.value })}
                />
              </Field>
              <button onClick={saveVoice} disabled={!save.name.trim() || !save.consent || busy === "save"}>
                {t("vc_save_library")}
              </button>
              <div className="row gap wrap">
                <Field label={t("vc_compare_text")}>
                  <input value={cmp.text} maxLength={400} onChange={(e) => setCmp({ ...cmp, text: e.target.value })} />
                </Field>
                <Select
                  value={cmp.lang}
                  onChange={(v) => setCmp({ ...cmp, lang: v })}
                  options={[
                    { value: "km", label: "ខ្មែរ" },
                    { value: "en", label: "English" },
                  ]}
                />
                <button className="ghost" onClick={compare} disabled={cmp.text.trim().length < 2 || !save.consent || !!job}>
                  {t("vc_compare")}
                </button>
              </div>
              {r.compare && (
                <>
                  <Player label={t("vc_clone_original")} url={u["clone-original.wav"]} />
                  <Player label={t("vc_clone_cleaned")} url={u["clone-cleaned.wav"]} />
                  <p className="muted small">
                    {t("vc_compare_result", {
                      a: num(r.compare.original?.snr_db, " dB"),
                      b: num(r.compare.cleaned?.snr_db, " dB"),
                    })}
                  </p>
                </>
              )}
            </fieldset>
          )}
        </div>
      )}
      {picker && <AssetPicker kind="" multiple={false} onClose={() => setPicker(false)} onDone={pick} />}
    </section>
  );
}
