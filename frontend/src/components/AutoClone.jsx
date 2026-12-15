import { useEffect, useRef, useState } from "react";
import { api, waitJob } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ErrorBox, Field, Select, Spinner, useToast } from "./ui.jsx";

const EMOTIONS = [
  "",
  "neutral",
  "happy",
  "sad",
  "angry",
  "fearful",
  "surprised",
  "calm",
  "excited",
];
const STYLES = [
  "",
  "natural conversation",
  "storytelling",
  "cinematic dialogue",
  "documentary narration",
  "dramatic speech",
  "professional narration",
  "whispering",
  "energetic",
  "speaking slowly",
  "speaking quickly",
];

function v(x, unit = "") {
  return x === null || x === undefined ? "–" : `${x}${unit}`;
}

/** Automatic voice cloning with VoxCPM2: one click from a recording to a saved voice profile (consent required). */
export default function AutoClone({ asset, onSaved }) {
  const { t: t0 } = useI18n();
  const t = (k, p) =>
    Object.entries(p || {}).reduce(
      (s, [a, b]) => s.replaceAll(`{${a}}`, String(b ?? "")),
      t0(k),
    );
  const toast = useToast();
  const [cfg, setCfg] = useState(null);
  const [o, setO] = useState({
    clean: true,
    emotion: true,
    style: true,
    lang: "auto",
    autoRef: true,
    from: "",
    to: "",
    delivery: "preserve",
    customEmotion: "",
    customStyle: "",
    customText: "",
    name: "",
    consent: false,
    consent_statement: "",
  });
  const [job, setJob] = useState(null);
  const [res, setRes] = useState(null);
  const [preset, setPreset] = useState(null);
  const [error, setError] = useState(null);
  const [tryText, setTryText] = useState("");
  const [tryDelivery, setTryDelivery] = useState("preserve");
  const [tryUrl, setTryUrl] = useState(null);
  const [busy, setBusy] = useState(false);
  const abort = useRef(null);
  const so = (k, val) => setO((x) => ({ ...x, [k]: val }));

  useEffect(() => {
    api("/api/voice-cleaner/auto-clone/settings")
      .then(setCfg)
      .catch(() => {});
    return () => abort.current?.abort();
  }, []);
  useEffect(() => {
    setRes(null);
    setPreset(null);
    setTryUrl(null);
  }, [asset?.id]);

  const custom = [o.customEmotion, o.customStyle, o.customText.trim()]
    .filter(Boolean)
    .join(", ");

  async function run(speaker) {
    setError(null);
    setRes(null);
    setPreset(null);
    const body = {
      asset_id: asset.id,
      consent: o.consent,
      consent_statement: o.consent_statement,
      name: o.name,
      lang: o.lang,
      clean: o.clean,
      emotion: o.emotion,
      style: o.style,
      delivery: o.delivery,
      custom_delivery: o.delivery === "custom" ? custom : "",
    };
    if (speaker !== undefined) body.speaker = speaker;
    if (!o.autoRef) body.segment = [Number(o.from), Number(o.to)];
    try {
      const j = await api("/api/voice-cleaner/auto-clone", {
        method: "POST",
        json: body,
      });
      abort.current = new AbortController();
      setJob(j);
      const done = await waitJob(j.id, {
        onProgress: setJob,
        signal: abort.current.signal,
      });
      setRes(done.result);
      if (done.result?.preset_id) {
        const all = await api("/api/voices/presets");
        setPreset(all.find((p) => p.id === done.result.preset_id) || null);
        setTryDelivery(done.result.delivery || "preserve");
        toast(t("ac_saved"));
        onSaved?.();
      }
    } catch (err) {
      if (err.name !== "AbortError") setError(err);
    } finally {
      setJob(null);
    }
  }

  async function cancel() {
    if (job)
      await api(`/api/jobs/${job.id}/cancel`, { method: "POST" }).catch(
        () => {},
      );
  }

  async function tryVoice() {
    setBusy(true);
    setError(null);
    try {
      const lang = preset.profile?.language || "en";
      const r = await fetch("/api/tts/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: tryText || preset.profile?.preview?.text || "Hello",
          lang,
          provider: "voxcpm",
          preset_id: preset.id,
          delivery: tryDelivery,
          emotion: tryDelivery === "custom" ? custom : "",
        }),
      });
      if (!r.ok)
        throw new Error(
          (await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`,
        );
      if (tryUrl) URL.revokeObjectURL(tryUrl);
      setTryUrl(URL.createObjectURL(await r.blob()));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  async function keepDelivery() {
    const p = await api(`/api/voices/presets/${preset.id}`, {
      method: "PATCH",
      json: {
        delivery: tryDelivery,
        ...(tryDelivery === "custom" ? { emotion: custom } : {}),
      },
    });
    setPreset(p);
    toast(t("ac_delivery_saved"));
    onSaved?.();
  }

  if (!asset) return null;
  if (cfg && !cfg.enabled)
    return <p className="muted small">{t("ac_disabled")}</p>;
  const prof = preset?.profile || {};
  const emo = prof.emotion || {};
  const ac = prof.acoustics || {};
  const q = prof.quality || {};
  const ready =
    o.consent &&
    o.consent_statement.trim().length >= 20 &&
    (o.autoRef || (o.from !== "" && o.to !== "")) &&
    (o.delivery !== "custom" || custom);
  return (
    <fieldset aria-labelledby="ac-title">
      <legend id="ac-title">{t("ac_title")}</legend>
      <p className="muted small">{t("ac_intro")}</p>
      <div className="row gap wrap">
        {[
          ["clean", "ac_auto_clean"],
          ["emotion", "ac_auto_emotion"],
          ["style", "ac_auto_style"],
          ["autoRef", "ac_auto_ref"],
        ].map(([k, l]) => (
          <label key={k} className="row gap">
            <input
              type="checkbox"
              checked={o[k]}
              onChange={(e) => so(k, e.target.checked)}
            />
            <span>{t(l)}</span>
          </label>
        ))}
        <label className="row gap">
          <input type="checkbox" checked disabled />
          <span>{t("ac_preserve_identity")}</span>
        </label>
      </div>
      {cfg && (!cfg.auto.emotion || !cfg.auto.style) && (
        <p className="muted small">{t("ac_server_off")}</p>
      )}
      <div className="row gap wrap">
        <Field label={t("ac_language")}>
          <Select
            value={o.lang}
            onChange={(x) => so("lang", x)}
            options={[
              { value: "auto", label: t("ac_auto_detect") },
              { value: "km", label: "ខ្មែរ" },
              { value: "en", label: "English" },
            ]}
          />
        </Field>
        {!o.autoRef && (
          <>
            <Field label={t("vc_segment_from")}>
              <input
                type="number"
                min={0}
                step={0.1}
                value={o.from}
                onChange={(e) => so("from", e.target.value)}
              />
            </Field>
            <Field label={t("vc_segment_to")}>
              <input
                type="number"
                min={0}
                step={0.1}
                value={o.to}
                onChange={(e) => so("to", e.target.value)}
              />
            </Field>
          </>
        )}
        <Field label={t("name")}>
          <input
            value={o.name}
            maxLength={60}
            onChange={(e) => so("name", e.target.value)}
            placeholder={t("ac_name_hint")}
          />
        </Field>
      </div>
      <Field label={t("ac_delivery")} hint={t("ac_delivery_hint")}>
        <Select
          value={o.delivery}
          onChange={(x) => so("delivery", x)}
          options={[
            { value: "preserve", label: t("ac_preserve") },
            { value: "auto", label: t("ac_detected") },
            { value: "custom", label: t("ac_custom") },
          ]}
        />
      </Field>
      {o.delivery === "custom" && (
        <div className="row gap wrap">
          <Field label={t("ac_custom_emotion")}>
            <Select
              value={o.customEmotion}
              onChange={(x) => so("customEmotion", x)}
              options={EMOTIONS.map((e) => ({ value: e, label: e || "–" }))}
            />
          </Field>
          <Field label={t("ac_custom_style")}>
            <Select
              value={o.customStyle}
              onChange={(x) => so("customStyle", x)}
              options={STYLES.map((e) => ({ value: e, label: e || "–" }))}
            />
          </Field>
          <Field label={t("ac_custom_text")}>
            <input
              value={o.customText}
              maxLength={120}
              onChange={(e) => so("customText", e.target.value)}
              placeholder="warm, slow, intimate"
            />
          </Field>
        </div>
      )}
      <label className="row gap">
        <input
          type="checkbox"
          checked={o.consent}
          onChange={(e) => so("consent", e.target.checked)}
        />
        <span>{t("consent_check")}</span>
      </label>
      <Field label={t("consent_statement")} hint={t("consent_hint")}>
        <textarea
          rows={2}
          maxLength={500}
          value={o.consent_statement}
          onChange={(e) => so("consent_statement", e.target.value)}
        />
      </Field>
      <div className="row gap">
        <button onClick={() => run()} disabled={!ready || !!job}>
          {job ? <Spinner /> : null} {t("ac_run")}
        </button>
        {job && (
          <>
            <span className="muted small" aria-live="polite">
              {job.progress}% · {job.message}
            </span>
            <button className="ghost" onClick={cancel}>
              {t("cancel")}
            </button>
          </>
        )}
      </div>
      <ErrorBox error={error} />
      {res?.status === "needs_speaker" && (
        <div className="stack" role="status">
          <p>{t("ac_needs_speaker")}</p>
          <div className="row gap wrap">
            {res.speakers.map((sp) => (
              <button
                key={sp.speaker}
                className="ghost"
                onClick={() => run(sp.speaker)}
                disabled={!!job}
              >
                {t("ac_clone_speaker", {
                  n: sp.speaker + 1,
                  s: sp.seconds,
                  p: Math.round(sp.share * 100),
                })}
              </button>
            ))}
          </div>
        </div>
      )}
      {res?.status === "unsuitable" && (
        <p role="alert">
          {t("vc_status_unsuitable")}: {(res.problems || []).join("; ")}
        </p>
      )}
      {preset && (
        <div className="stack">
          <p>
            <strong>{t("ac_done", { name: preset.name })}</strong>{" "}
            {q.ok ? "✓" : `⚠ ${(q.problems || []).join("; ")}`}
          </p>
          {prof.preview?.asset_id && (
            <audio
              controls
              preload="none"
              src={`/api/assets/${prof.preview.asset_id}/content`}
              style={{ width: "100%" }}
              aria-label={t("ac_preview")}
            />
          )}
          <table className="small">
            <tbody>
              <tr>
                <td>{t("ac_language")}</td>
                <td>
                  {v(prof.language)}{" "}
                  {prof.language_detected &&
                  prof.language_detected !== prof.language
                    ? `(${prof.language_detected})`
                    : ""}
                </td>
              </tr>
              <tr>
                <td>{t("ac_transcript")}</td>
                <td>{prof.transcript || "–"}</td>
              </tr>
              <tr>
                <td>{t("ac_emotion")}</td>
                <td>
                  {emo.emotion === "unknown" ? t("ac_unknown") : v(emo.emotion)}{" "}
                  {emo.score != null && `(${t("ac_model_score")} ${emo.score})`}
                </td>
              </tr>
              <tr>
                <td>{t("ac_styles")}</td>
                <td>
                  {(prof.style?.styles || []).join(", ") ||
                    t("ac_none_measured")}
                </td>
              </tr>
              <tr>
                <td>{t("ac_pitch")}</td>
                <td>
                  {v(ac.f0_median_hz, " Hz")} · {t("ac_variation")}{" "}
                  {v(ac.pitch_variation_semitones, " st")}
                </td>
              </tr>
              <tr>
                <td>{t("ac_speed")}</td>
                <td>
                  {v(ac.onset_rate_per_s, " /s")} · {t("ac_pauses")}{" "}
                  {v(ac.pauses_per_min, " /min")}
                </td>
              </tr>
              <tr>
                <td>{t("ac_loudness")}</td>
                <td>
                  {v(ac.loudness_db, " dB")} · {t("ac_voiced")}{" "}
                  {v(ac.voiced_fraction)}
                </td>
              </tr>
              <tr>
                <td>{t("ac_similarity")}</td>
                <td>{v(q.speaker_similarity?.cosine)}</td>
              </tr>
            </tbody>
          </table>
          {(emo.segments || []).length > 1 && (
            <details>
              <summary className="small">
                {t("ac_segments", { n: emo.segments.length })}
              </summary>
              <ul className="small">
                {emo.segments.map((sg) => (
                  <li key={sg.start}>
                    {sg.start}–{sg.end} s:{" "}
                    {sg.emotion === "unknown" ? t("ac_unknown") : sg.emotion} (
                    {sg.score})
                  </li>
                ))}
              </ul>
            </details>
          )}
          <ul className="muted small">
            {[
              ...(emo.notes || []),
              ...(prof.language_notes || []),
              ...(emo.not_supported?.length
                ? [t("ac_not_supported", { l: emo.not_supported.join(", ") })]
                : []),
              prof.style?.method,
              q.speaker_similarity?.note,
            ]
              .filter(Boolean)
              .map((n) => (
                <li key={n}>{n}</li>
              ))}
          </ul>
          <div className="row gap wrap">
            <Field label={t("ac_try_text")}>
              <input
                value={tryText}
                maxLength={300}
                onChange={(e) => setTryText(e.target.value)}
              />
            </Field>
            <Select
              value={tryDelivery}
              onChange={setTryDelivery}
              options={[
                { value: "preserve", label: t("ac_preserve") },
                { value: "auto", label: t("ac_detected") },
                { value: "custom", label: t("ac_custom") },
              ]}
            />
            <button className="ghost" onClick={tryVoice} disabled={busy}>
              {busy ? <Spinner /> : null} {t("ac_preview_voice")}
            </button>
            <button
              className="ghost"
              onClick={keepDelivery}
              disabled={tryDelivery === preset.delivery}
            >
              {t("ac_save_voice")}
            </button>
          </div>
          {tryUrl && (
            <audio
              controls
              autoPlay
              src={tryUrl}
              style={{ width: "100%" }}
              aria-label={t("ac_preview_voice")}
            />
          )}
        </div>
      )}
    </fieldset>
  );
}
