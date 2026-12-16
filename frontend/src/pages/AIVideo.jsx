import {
  FiCheckCircle,
  FiCpu,
  FiFilm,
  FiImage,
  FiKey,
  FiSlash,
  FiXCircle,
} from "react-icons/fi";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, fmtDate, loadLocal, saveLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { JobPanel, useJob } from "../components/JobPanel.jsx";
import {
  AssetPicker,
  AssetThumb,
  Empty,
  ErrorBox,
  Field,
  Select,
  Spinner,
  Toggle,
  useAssets,
  useToast,
} from "../components/ui.jsx";
import VideoQuality from "../components/VideoQuality.jsx";
import { ask } from "../lib/confirm.jsx";

const COST_LABEL = {
  free: "cost_free",
  free_trial: "cost_free_trial",
  paid: "cost_paid",
  unknown: "cost_unknown",
};

export function CostBadge({ cls }) {
  const { t } = useI18n();
  return (
    <span className={`chip cost-${cls}`}>
      {t(COST_LABEL[cls] || "cost_unknown")}
    </span>
  );
}

/** Load provider status (shared by the generator and the AI Providers page). */
export function useVideoProviders() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const reload = useCallback(
    () =>
      api("/api/video/providers")
        .then((d) => {
          setData(d);
          setError(null);
        })
        .catch(setError),
    [],
  );
  useEffect(() => {
    reload();
  }, [reload]);
  return { data, error, reload };
}

/** Append a finished clip to the text-mode storyboard draft and open the editor. */
export function addClipToStoryboard(asset, prompt, seconds) {
  const draft = loadLocal("tufu.draft.text", {}) || {};
  const sb = draft.storyboard || {
    title: "",
    lang: draft.lang || "en",
    scenes: [],
    source: "manual",
    warnings: [],
  };
  const scene = {
    id: `s${(sb.scenes?.length || 0) + 1}`,
    narration: "",
    visual_prompt: (prompt || "").slice(0, 1000),
    duration: Math.max(
      1,
      Math.min(120, Number(asset.duration || seconds || 5)),
    ),
    asset_id: asset.id,
    motion: "none",
    transition: "fade",
    overlay_text: "",
    caption_cues: [],
  };
  saveLocal("tufu.draft.text", {
    ...draft,
    storyboard: { ...sb, scenes: [...(sb.scenes || []), scene] },
  });
  location.hash = "#/editor";
}

const DRAFT = (mode) => `tufu.draft.aivideo.${mode}`;

/** Text-to-Video and Image-to-Video generator. */
export default function AIVideo({ mode }) {
  const { t } = useI18n();
  const toast = useToast();
  const { data, error: provErr } = useVideoProviders();
  const { byId: assets, reload: reloadAssets } = useAssets("image");
  const d = loadLocal(DRAFT(mode), {}) || {};
  const [f, setF] = useState({
    prompt: "",
    negative_prompt: "",
    provider: "auto",
    model: "",
    duration: 5,
    aspect: "9:16",
    resolution: "",
    style: "cinematic",
    camera: "none",
    motion: "medium",
    seed: "",
    fallback: mode === "image" ? "animated_image" : "none",
    approve_cost: false,
    image_asset_id: null,
    quality: { quality: "auto", steps: 30, cache: 0, scale: 1 },
    ...d,
  });
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const [picker, setPicker] = useState(false);
  const [estimate, setEstimate] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [jobId, setJobId] = useState(() =>
    loadLocal(`${DRAFT(mode)}.job`, null),
  );

  useEffect(
    () => saveLocal(DRAFT(mode), { ...f, approve_cost: false }),
    [f, mode],
  );
  useEffect(() => saveLocal(`${DRAFT(mode)}.job`, jobId), [jobId, mode]);

  const providers = data?.providers || [];
  const prov = providers.find((p) => p.name === f.provider);
  // the model whose capabilities drive the controls: the chosen one, or the estimate's pick in auto mode
  const model = useMemo(() => {
    if (prov)
      return (
        prov.models.find((m) => m.id === f.model) ||
        prov.models.find((m) => prov.allowed_models.includes(m.id)) ||
        prov.models[0]
      );
    if (estimate?.ok) {
      const p = providers.find((x) => x.name === estimate.provider);
      return p?.models.find((m) => m.id === estimate.model);
    }
    return null;
  }, [prov, f.model, estimate, providers]);

  const body = () => ({
    mode,
    prompt: f.prompt,
    negative_prompt: model && !model.supports_negative ? "" : f.negative_prompt,
    provider: f.provider,
    model: prov ? f.model || model?.id || "" : "",
    duration: Number(f.duration),
    aspect: f.aspect,
    resolution: f.resolution,
    style: f.style,
    camera: f.camera,
    motion: f.motion,
    seed:
      f.seed === "" || (model && !model.supports_seed) ? null : Number(f.seed),
    image_asset_id: mode === "image" ? f.image_asset_id : null,
    approve_cost: !!f.approve_cost,
    fallback: f.fallback,
    ...f.quality,
  });

  // live estimate (no provider call; tells which model would run and what it costs)
  useEffect(() => {
    if (f.prompt.trim().length < 3 || (mode === "image" && !f.image_asset_id)) {
      setEstimate(null);
      return undefined;
    }
    const h = setTimeout(() => {
      api("/api/video/estimate", { method: "POST", json: body() })
        .then(setEstimate)
        .catch((e) => setEstimate({ ok: false, message: e.message }));
    }, 400);
    return () => clearTimeout(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f, mode, data]);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const j = await api("/api/video/generate", {
        method: "POST",
        json: body(),
      });
      setJobId(j.id);
      toast(t("queued"));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const paid =
    estimate?.ok &&
    (estimate.cost_class === "paid" || estimate.cost_class === "unknown");
  const canGo =
    f.prompt.trim().length >= 3 &&
    (mode === "text" || f.image_asset_id) &&
    !busy &&
    (estimate?.ok || f.fallback !== "none");
  const img = f.image_asset_id ? assets[f.image_asset_id] : null;

  return (
    <div className="page">
      <header className="page-head">
        <h1>
          {mode === "image" ? (
            <FiImage className="inline-icon" aria-hidden="true" />
          ) : (
            <FiFilm className="inline-icon" aria-hidden="true" />
          )}{" "}
          {t(mode === "image" ? "nav_i2v" : "nav_t2v")}
        </h1>
        <p className="muted">{t(mode === "image" ? "i2v_d" : "t2v_d")}</p>
      </header>
      <ErrorBox error={provErr} />
      <ErrorBox error={error} />
      {data && !data.enabled && <p className="warn">{t("video_disabled")}</p>}
      {data && !providers.some((p) => p.ready) && (
        <p className="warn">
          {t("no_video_provider")}{" "}
          <a href="#/providers">{t("nav_providers")}</a>
        </p>
      )}
      <section className="card">
        {mode === "image" && (
          <Field label={t("source_image")}>
            <div className="row gap wrap">
              {img ? (
                <AssetThumb asset={img} small />
              ) : (
                <span className="muted">{t("no_image_chosen")}</span>
              )}
              <button
                type="button"
                className="ghost"
                onClick={() => setPicker(true)}
              >
                {t("choose_media")}
              </button>
            </div>
          </Field>
        )}
        <Field
          label={mode === "image" ? t("motion_prompt") : t("video_prompt")}
          hint={t("prompt_hint")}
        >
          <textarea
            rows={3}
            maxLength={2000}
            value={f.prompt}
            onChange={(e) => set("prompt")(e.target.value)}
            placeholder={
              mode === "image"
                ? "The camera slowly pushes in; leaves move in the wind"
                : "Aerial shot of Angkor Wat at sunrise, mist over the moat"
            }
          />
        </Field>
        <Field
          label={t("negative_prompt")}
          hint={
            model && !model.supports_negative ? t("not_supported_by_model") : ""
          }
        >
          <input
            value={f.negative_prompt}
            maxLength={1000}
            disabled={model && !model.supports_negative}
            onChange={(e) => set("negative_prompt")(e.target.value)}
          />
        </Field>
        <div className="grid-3">
          <Field label={t("provider")}>
            <Select
              value={f.provider}
              onChange={(v) => setF((x) => ({ ...x, provider: v, model: "" }))}
              options={[
                { value: "auto", label: t("auto_free_first") },
                ...providers.map((p) => ({
                  value: p.name,
                  label: `${p.label}${p.ready ? "" : ` (${t("not_ready")})`}`,
                })),
              ]}
            />
          </Field>
          <Field label={t("model")}>
            <Select
              value={prov ? f.model || model?.id || "" : ""}
              onChange={set("model")}
              disabled={!prov}
              options={
                prov
                  ? prov.models.map((m) => ({
                      value: m.id,
                      label: `${m.label} · ${t(COST_LABEL[m.cost_class])}`,
                    }))
                  : [{ value: "", label: t("auto") }]
              }
            />
          </Field>
          <Field
            label={t("duration")}
            hint={
              model && !model.durations.length ? t("duration_by_provider") : ""
            }
          >
            <Select
              value={String(f.duration)}
              onChange={set("duration")}
              disabled={model && !model.durations.length}
              options={(model?.durations?.length
                ? model.durations
                : [4, 5, 6, 8, 10]
              ).map((s) => ({ value: String(s), label: `${s}s` }))}
            />
          </Field>
          <Field label={t("aspect")}>
            <Select
              value={f.aspect}
              onChange={set("aspect")}
              options={["9:16", "16:9", "1:1"].map((a) => ({
                value: a,
                label:
                  a +
                  (model && !model.aspects.includes(a)
                    ? ` (${t("unsupported")})`
                    : ""),
              }))}
            />
          </Field>
          <Field label={t("resolution")}>
            <Select
              value={f.resolution}
              onChange={set("resolution")}
              disabled={!model || model.resolutions.length < 2}
              options={[
                { value: "", label: t("default") },
                ...(model?.resolutions || []).map((r) => ({
                  value: r,
                  label: r,
                })),
              ]}
            />
          </Field>
          <Field label={t("style")}>
            <Select
              value={f.style}
              onChange={set("style")}
              options={(data?.styles || ["cinematic"]).map((s) => ({
                value: s,
                label: t(`style_${s}`),
              }))}
            />
          </Field>
          <Field label={t("camera")}>
            <Select
              value={f.camera}
              onChange={set("camera")}
              options={(data?.cameras || ["none"]).map((c) => ({
                value: c,
                label: t(`cam_${c}`),
              }))}
            />
          </Field>
          <Field label={t("motion_strength")}>
            <Select
              value={f.motion}
              onChange={set("motion")}
              options={["low", "medium", "high"].map((m) => ({
                value: m,
                label: t(`motion_${m}`),
              }))}
            />
          </Field>
          <Field
            label={t("seed")}
            hint={
              model && !model.supports_seed
                ? t("not_supported_by_model")
                : t("seed_hint")
            }
          >
            <input
              type="number"
              min={0}
              value={f.seed}
              disabled={model && !model.supports_seed}
              onChange={(e) => set("seed")(e.target.value)}
            />
          </Field>
        </div>
        {(f.provider === "comfyui" || estimate?.provider === "comfyui") && (
          <VideoQuality value={f.quality} onChange={set("quality")} aspect={f.aspect} seconds={f.duration} />
        )}
        <Field label={t("if_no_ai_video")}>
          <Select
            value={f.fallback}
            onChange={set("fallback")}
            options={Object.entries(data?.fallbacks || { none: "" }).map(
              ([k]) => ({ value: k, label: t(`fallback_${k}`) }),
            )}
          />
        </Field>
        {estimate && (
          <div className={estimate.ok ? "notice" : "warn"} role="status">
            {estimate.ok ? (
              <>
                <FiCheckCircle className="inline-icon" aria-hidden="true" />{" "}
                {t("will_use")}: <strong>{estimate.provider_label}</strong> ·{" "}
                {estimate.model_label} <CostBadge cls={estimate.cost_class} />{" "}
                {estimate.estimate_usd != null && (
                  <span>≈ ${Number(estimate.estimate_usd).toFixed(3)}</span>
                )}
                <div className="small muted">{estimate.price_note}</div>
              </>
            ) : (
              <>
                <FiSlash className="inline-icon" aria-hidden="true" />{" "}
                {estimate.message}
                {f.fallback !== "none" && (
                  <div className="small">
                    {t("fallback_will_run")}: {t(`fallback_${f.fallback}`)}
                  </div>
                )}
              </>
            )}
          </div>
        )}
        {paid && !data?.free_only && (
          <Toggle
            checked={f.approve_cost}
            onChange={set("approve_cost")}
            label={`${t("approve_cost")} (≈ $${Number(estimate.estimate_usd || 0).toFixed(3)})`}
          />
        )}
        <footer className="row end gap">
          <span className="muted small">
            {data &&
              `${t("free_only")}: ${data.free_only ? t("on") : t("off")} · ${t("spent_today")}: $${Number(data.spent_today_usd).toFixed(2)} / $${Number(data.daily_budget_usd).toFixed(2)}`}
          </span>
          <button onClick={generate} disabled={!canGo}>
            {busy ? <Spinner /> : <FiFilm aria-hidden="true" />}{" "}
            {t("generate_video")}
          </button>
        </footer>
      </section>
      {jobId && (
        <AIVideoResult
          key={jobId}
          id={jobId}
          prompt={f.prompt}
          onClear={() => setJobId(null)}
        />
      )}
      <RecentGenerations />
      {picker && (
        <AssetPicker
          kind="image"
          initial={f.image_asset_id ? [f.image_asset_id] : []}
          onClose={() => setPicker(false)}
          onDone={(ids) => {
            set("image_asset_id")(ids[0] || null);
            reloadAssets();
            setPicker(false);
          }}
        />
      )}
    </div>
  );
}

function AIVideoResult({ id, prompt, onClear }) {
  const { t } = useI18n();
  const { job } = useJob(id);
  const res = job?.result || {};
  const asset = res.asset;
  return (
    <>
      <JobPanel id={id} />
      {job?.status === "done" && (
        <section className="card">
          <p className={res.fallback_used ? "warn" : "notice"}>
            <strong>
              {res.fallback_used ? t("label_fallback") : t("label_ai_video")}:
            </strong>{" "}
            {res.label}
            {res.fallback_reason && (
              <span className="small">
                {" "}
                · {t("reason")}: {res.fallback_reason}
              </span>
            )}
          </p>
          {res.generation && (
            <p className="small muted">
              {res.generation.provider_label || res.generation.provider} ·{" "}
              {res.generation.model}
              {res.generation.cached ? ` · ${t("cached_no_call")}` : ""}
              {res.generation.seconds_taken
                ? ` · ${res.generation.seconds_taken}s`
                : ""}
            </p>
          )}
          <div className="row wrap gap">
            {asset && (
              <a className="button ghost" href="#/media">
                {t("saved_in_library")}
              </a>
            )}
            {asset && (
              <button
                className="ghost"
                onClick={() =>
                  addClipToStoryboard(asset, prompt, res.generation?.duration)
                }
              >
                {t("add_to_storyboard")}
              </button>
            )}
            <a className="button ghost" href={`#/publisher/new/${id}`}>
              {t("prepare_publish")}
            </a>
            <button className="ghost" onClick={onClear}>
              {t("new_generation")}
            </button>
          </div>
        </section>
      )}
    </>
  );
}

function RecentGenerations() {
  const { t, w } = useI18n();
  const [rows, setRows] = useState(null);
  useEffect(() => {
    api("/api/video/generations?limit=20")
      .then(setRows)
      .catch(() => setRows([]));
  }, []);
  if (!rows?.length) return null;
  return (
    <section className="card">
      <h2>{t("recent_generations")}</h2>
      <table className="table">
        <thead>
          <tr>
            <th>{t("date")}</th>
            <th>{t("provider")}</th>
            <th>{t("status")}</th>
            <th>{t("video_prompt")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{fmtDate(r.created_at)}</td>
              <td>
                {r.provider} · {r.model}
              </td>
              <td>
                <span
                  className={`chip ${r.status === "succeeded" ? "done" : r.status}`}
                >
                  {w(r.status)}
                </span>
                {r.error && (
                  <div className="small muted">{r.error.slice(0, 160)}</div>
                )}
              </td>
              <td className="ellipsis" title={r.prompt}>
                {r.prompt}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** Write-only credential input: shows whether a value is configured (and where), never the value. */
export function KeyField({ name, info, label, onSaved, publicValue }) {
  const { t } = useI18n();
  const toast = useToast();
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const r = await api("/api/settings/keys", {
        method: "PUT",
        json: { name, value },
      });
      setValue("");
      toast(r.message);
      onSaved && onSaved();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!(await ask(t("confirm_remove_key"), { danger: true }))) return;
    try {
      await api(`/api/settings/keys/${name}`, { method: "DELETE" });
      onSaved && onSaved();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const src = info?.source;
  return (
    <Field
      label={label || name}
      hint={
        src === "env"
          ? t("key_from_env")
          : src === "ui"
            ? t("key_saved_ui")
            : t("key_missing")
      }
    >
      <div className="row gap">
        <FiKey aria-hidden="true" className={src ? "ok-text" : "muted"} />
        <input
          type={publicValue ? "text" : "password"}
          autoComplete="off"
          spellCheck={false}
          value={value}
          placeholder={
            publicValue && info?.value
              ? info.value
              : src
                ? "••••••••  (" + t("configured") + ")"
                : name
          }
          onChange={(e) => setValue(e.target.value)}
          aria-label={label || name}
        />
        <button type="button" onClick={save} disabled={!value.trim() || busy}>
          {t("save")}
        </button>
        {src === "ui" && (
          <button type="button" className="ghost danger-text" onClick={remove}>
            {t("delete")}
          </button>
        )}
      </div>
    </Field>
  );
}

/** Locally tracked free allowance (e.g. ZeroGPU minutes per 24 h). */
function QuotaBar({ name, q, onReset }) {
  const { t } = useI18n();
  const toast = useToast();
  if (!q?.tracked) return null;
  const pct = Math.min(
    100,
    Math.round((100 * q.used_s) / Math.max(1, q.limit_s)),
  );
  const reset = async () => {
    if (!(await ask(t("quota_reset_confirm")))) return;
    try {
      await api(`/api/video/providers/${name}/quota/reset`, { method: "POST" });
      onReset && onReset();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  return (
    <div className="small">
      <div className="row between wrap">
        <span>
          {t("free_quota")}: {Math.round(q.used_s)} / {Math.round(q.limit_s)} s
          ({q.label})
        </span>
        <span className={q.exhausted ? "danger-text" : "muted"}>
          {q.exhausted
            ? t("quota_exhausted")
            : `${Math.round(q.remaining_s)} s ${t("left")}`}
          {q.reset_at ? ` · ${t("resets")} ${fmtDate(q.reset_at)}` : ""}
        </span>
      </div>
      <progress
        max={100}
        value={pct}
        aria-label={t("free_quota")}
        style={{ width: "100%" }}
      />
      {q.note && <div className="muted">{q.note}</div>}
      <button type="button" className="ghost small" onClick={reset}>
        {t("quota_reset")}
      </button>
    </div>
  );
}

/** Provider-specific settings (opt-in switches, usernames) and honest notes. */
function ProviderExtras({ p, keys, onSaved }) {
  const { t } = useI18n();
  const toast = useToast();
  const setPublic = async (name, value) => {
    try {
      await api("/api/settings/keys", { method: "PUT", json: { name, value } });
      onSaved && onSaved();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  if (p.name === "hfspace") {
    const on = (keys.HF_SPACES_ENABLED?.value || "") === "true";
    return (
      <div>
        <Toggle
          checked={on}
          onChange={(v) => setPublic("HF_SPACES_ENABLED", v ? "true" : "false")}
          label={t("hf_enable")}
        />
        <p className="small muted">{t("hf_note")}</p>
      </div>
    );
  }
  if (p.name === "kaggle") {
    return (
      <div>
        <KeyField
          name="KAGGLE_USERNAME"
          info={keys.KAGGLE_USERNAME}
          onSaved={onSaved}
          publicValue
        />
        <KeyField
          name="KAGGLE_WEEKLY_GPU_H"
          label={t("kaggle_hours")}
          info={keys.KAGGLE_WEEKLY_GPU_H}
          onSaved={onSaved}
          publicValue
        />
        <p className="small muted">{t("kaggle_note")}</p>
      </div>
    );
  }
  if (p.name === "comfyui")
    return <p className="small muted">{t("comfyui_templates_note")}</p>;
  return null;
}

/** Google Colab: a notebook the user runs by hand on Colab's free GPU (nothing is automated). */
function ColabCard() {
  const { t } = useI18n();
  const toast = useToast();
  const [prompt, setPrompt] = useState("");
  const [aspect, setAspect] = useState("9:16");
  const [seconds, setSeconds] = useState(4);
  const [busy, setBusy] = useState(false);
  const download = async () => {
    setBusy(true);
    try {
      const res = await api("/api/video/colab-notebook", {
        method: "POST",
        json: { prompt, aspect, seconds },
      });
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = "tufu-colab-ltx-video.ipynb";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="card">
      <h2>{t("colab_title")}</h2>
      <p className="small muted">{t("colab_d")}</p>
      <Field label={t("prompt")}>
        <textarea
          rows={2}
          value={prompt}
          maxLength={1500}
          onChange={(e) => setPrompt(e.target.value)}
        />
      </Field>
      <div className="grid-3">
        <Field label={t("aspect")}>
          <Select
            value={aspect}
            onChange={setAspect}
            options={["9:16", "16:9", "1:1"]}
          />
        </Field>
        <Field label={t("duration")}>
          <Select
            value={String(seconds)}
            onChange={(v) => setSeconds(Number(v))}
            options={["2", "3", "4", "5", "6", "8"].map((v) => ({
              value: v,
              label: `${v}s`,
            }))}
          />
        </Field>
      </div>
      <div className="row gap wrap">
        <button onClick={download} disabled={prompt.trim().length < 3 || busy}>
          {busy ? <Spinner /> : null} {t("colab_download")}
        </button>
        <a
          className="button ghost"
          href="https://colab.research.google.com/"
          target="_blank"
          rel="noreferrer noopener"
        >
          Google Colab
        </a>
        <a className="button ghost" href="#/media">
          {t("colab_import")}
        </a>
      </div>
    </section>
  );
}

/** AI Providers: status, cost class, quota/usage, enable/disable, test connection and key entry. */
function TextAICard({ keys, onSaved }) {
  const { t } = useI18n();
  const toast = useToast();
  const [st, setSt] = useState(null);
  const [test, setTest] = useState(null);
  const load = useCallback(
    () =>
      api("/api/text-ai")
        .then(setSt)
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    load();
  }, [load, keys]);
  const setMode = async (v) => {
    try {
      await api("/api/settings/keys", {
        method: "PUT",
        json: { name: "TEXT_PROVIDER", value: v },
      });
      onSaved && onSaved();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const runTest = async () => {
    setTest({ busy: true });
    try {
      setTest(await api("/api/text-ai/test", { method: "POST" }));
    } catch (e) {
      setTest({ ok: false, message: e.message });
    }
  };
  const mode = st?.mode || "auto";
  return (
    <section className="card">
      <header className="row between">
        <h2>{t("text_ai")}</h2>
        {st && (
          <span className={st.available ? "ok-text" : "danger-text"}>
            {st.available ? st.chain.join(" → ") : st.reason}
          </span>
        )}
      </header>
      <p className="muted">{t("text_ai_d")}</p>
      <Field
        label={t("text_ai_mode")}
        hint={keys.TEXT_PROVIDER?.source === "env" ? t("key_from_env") : ""}
      >
        <Select
          value={mode}
          onChange={setMode}
          aria-label={t("text_ai_mode")}
          options={[
            { value: "auto", label: t("text_ai_auto") },
            { value: "gemini", label: t("text_ai_gemini") },
            { value: "ollama", label: t("text_ai_ollama") },
          ]}
        />
      </Field>
      <KeyField
        name="GEMINI_API_KEY"
        label={t("gemini_key")}
        info={keys.GEMINI_API_KEY}
        onSaved={onSaved}
      />
      <KeyField
        name="GEMINI_MODEL"
        label={`${t("model")} (${st?.gemini?.model || "gemini-3.8-flash"})`}
        info={keys.GEMINI_MODEL}
        onSaved={onSaved}
        publicValue
      />
      <p className="muted small">{t("gemini_privacy")}</p>
      <div className="row gap wrap">
        <button className="ghost" onClick={runTest} disabled={test?.busy}>
          {test?.busy ? <Spinner /> : null} {t("test_connection")}
        </button>
        <a
          className="button ghost"
          href="https://aistudio.google.com/apikey"
          target="_blank"
          rel="noreferrer noopener"
        >
          {t("get_gemini_key")}
        </a>
        {test && !test.busy && (
          <span className={test.ok ? "ok-text" : "danger-text"}>
            {test.message}
          </span>
        )}
      </div>
      {test?.models?.length ? (
        <p className="muted small">
          {t("models_for_key")}: {test.models.join(", ")}
        </p>
      ) : null}
    </section>
  );
}

export function AIProviders() {
  const { t } = useI18n();
  const toast = useToast();
  const { data, error, reload } = useVideoProviders();
  const [keys, setKeys] = useState({});
  const [tests, setTests] = useState({});
  const loadKeys = useCallback(
    () =>
      api("/api/settings")
        .then((s) => setKeys(s.keys))
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    loadKeys();
  }, [loadKeys]);
  const refresh = () => {
    reload();
    loadKeys();
  };
  const test = async (name) => {
    setTests((x) => ({ ...x, [name]: { busy: true } }));
    try {
      const r = await api(`/api/video/providers/${name}/test`, {
        method: "POST",
      });
      setTests((x) => ({ ...x, [name]: r }));
    } catch (e) {
      setTests((x) => ({ ...x, [name]: { ok: false, message: e.message } }));
    }
  };
  const toggle = async (name, on) => {
    try {
      await api(`/api/video/providers/${name}/enable`, {
        method: "POST",
        json: { enabled: on },
      });
      reload();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  return (
    <div className="page">
      <header className="page-head">
        <h1>
          <FiCpu className="inline-icon" aria-hidden="true" />{" "}
          {t("nav_providers")}
        </h1>
        <p className="muted">{t("providers_d")}</p>
      </header>
      <TextAICard keys={keys} onSaved={loadKeys} />
      <ErrorBox error={error} />
      {!data ? (
        <Spinner />
      ) : (
        <>
          <section className="card">
            <div className="grid-4">
              <div>
                <div className="muted small">{t("free_only")}</div>
                <strong>{data.free_only ? t("on") : t("off")}</strong>
              </div>
              <div>
                <div className="muted small">{t("daily_budget")}</div>
                <strong>${Number(data.daily_budget_usd).toFixed(2)}</strong>
              </div>
              <div>
                <div className="muted small">{t("spent_today")}</div>
                <strong>${Number(data.spent_today_usd).toFixed(2)}</strong>
              </div>
              <div>
                <div className="muted small">{t("daily_limit")}</div>
                <strong>
                  {data.daily_limit || "∞"} / {t("provider")}
                </strong>
              </div>
            </div>
            <p className="small muted">{t("free_only_note")}</p>
          </section>
          {data.providers.map((p) => (
            <section key={p.name} className="card">
              <header className="row between wrap">
                <h2>
                  {p.ready ? (
                    <FiCheckCircle
                      className="inline-icon ok-text"
                      aria-hidden="true"
                    />
                  ) : (
                    <FiXCircle
                      className="inline-icon muted"
                      aria-hidden="true"
                    />
                  )}{" "}
                  {p.label}
                </h2>
                <Toggle
                  checked={p.enabled}
                  onChange={(on) => toggle(p.name, on)}
                  label={t("enabled")}
                />
              </header>
              {!p.configured && <p className="warn">{p.reason}</p>}
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("model")}</th>
                    <th>{t("cost")}</th>
                    <th>{t("modes")}</th>
                    <th>{t("duration")}</th>
                    <th>{t("note")}</th>
                  </tr>
                </thead>
                <tbody>
                  {p.models.map((m) => (
                    <tr key={m.id}>
                      <td>
                        {m.label}
                        {!p.allowed_models.includes(m.id) && (
                          <div className="small muted">
                            {t("blocked_free_only")}
                          </div>
                        )}
                      </td>
                      <td>
                        <CostBadge cls={m.cost_class} />
                      </td>
                      <td>{m.modes.join(", ")}</td>
                      <td>
                        {m.durations.length
                          ? `${m.durations[0]}–${m.durations[m.durations.length - 1]}s`
                          : t("duration_by_provider")}
                      </td>
                      <td className="small">
                        {m.price_note}
                        {m.image_note ? ` ${m.image_note}` : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="small muted">
                {t("usage_today")}: {p.usage_today.requests} {t("requests")} · $
                {Number(p.usage_today.cost_usd).toFixed(2)} · {p.quota}
              </p>
              <QuotaBar name={p.name} q={p.quota_state} onReset={reload} />
              <ProviderExtras p={p} keys={keys} onSaved={refresh} />
              <p className="small muted">
                {t("last_success")}:{" "}
                {p.last_ok_at ? fmtDate(p.last_ok_at) : "—"}
                {p.last_error && ` · ${t("last_error")}: ${p.last_error}`}
              </p>
              <p className="small muted">
                {t("license")}: {p.license}
              </p>
              {p.key_name && (
                <KeyField
                  name={p.key_name}
                  info={keys[p.key_name]}
                  onSaved={refresh}
                />
              )}
              <div className="row gap wrap">
                <button
                  className="ghost"
                  onClick={() => test(p.name)}
                  disabled={tests[p.name]?.busy}
                >
                  {tests[p.name]?.busy ? <Spinner /> : null}{" "}
                  {t("test_connection")}
                </button>
                <a
                  className="button ghost"
                  href={p.docs_url}
                  target="_blank"
                  rel="noreferrer noopener"
                >
                  {t("docs")}
                </a>
                {tests[p.name] && !tests[p.name].busy && (
                  <span
                    className={tests[p.name].ok ? "ok-text" : "danger-text"}
                  >
                    {tests[p.name].message}
                  </span>
                )}
              </div>
            </section>
          ))}
          {!data.providers.length && <Empty>{t("no_video_provider")}</Empty>}
          <ColabCard />
        </>
      )}
    </div>
  );
}
