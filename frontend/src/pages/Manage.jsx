import { useEffect, useState } from "react";
import { api, fmtBytes, fmtTime, loadLocal, saveLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import {
  DEFAULT_BRAND,
  RenderSettings,
  defaultOptions,
} from "../components/RenderSettings.jsx";
import {
  AssetPicker,
  AssetThumb,
  Empty,
  ErrorBox,
  Field,
  Select,
  Spinner,
  Uploader,
  useAssets,
  useToast,
} from "../components/ui.jsx";
import { useJobs } from "./Projects.jsx";
import { ask } from "../lib/confirm.jsx";

export function MediaLibrary() {
  const { t, w } = useI18n();
  const toast = useToast();
  const [kind, setKind] = useState("");
  const { assets, reload } = useAssets(kind);
  const [sel, setSel] = useState(null);
  const a = sel && assets.find((x) => x.id === sel);
  return (
    <div className="page">
      <header className="page-head row between wrap">
        <h1>{t("nav_media")}</h1>
        <Select
          value={kind}
          onChange={setKind}
          aria-label={t("q_kind")}
          options={[
            { value: "", label: t("filter_all") },
            { value: "image", label: t("images") },
            { value: "video", label: t("video") },
            { value: "audio", label: w("audio") },
          ]}
        />
      </header>
      <section className="card">
        <Uploader
          accept="image/jpeg,image/png,image/webp,video/*,audio/*"
          onUploaded={() => reload()}
        />
        <p className="muted small">{t("disclaimer_media")}</p>
      </section>
      <div className="media-layout">
        <div className="thumb-grid">
          {assets.length === 0 ? (
            <Empty>{t("no_media")}</Empty>
          ) : (
            assets.map((x) => (
              <AssetThumb
                key={x.id}
                asset={x}
                selected={sel === x.id}
                onClick={() => setSel(x.id)}
              />
            ))
          )}
        </div>
        {a && (
          <aside className="card asset-detail">
            {a.kind === "image" && (
              <img
                src={`/api/assets/${a.id}/thumbnail`}
                alt={a.original_name}
              />
            )}
            {a.kind === "video" && (
              <video
                controls
                preload="metadata"
                src={`/api/assets/${a.id}/content`}
              />
            )}
            {a.kind === "audio" && (
              <audio controls src={`/api/assets/${a.id}/content`} />
            )}
            <h3 className="ellipsis">{a.original_name}</h3>
            <p className="muted small">
              {w(a.kind)} · {fmtBytes(a.bytes)}{" "}
              {a.width ? `· ${a.width}×${a.height}` : ""}{" "}
              {a.duration ? `· ${fmtTime(a.duration)}` : ""}
            </p>
            <LicenseEditor asset={a} onSaved={reload} />
            <button
              className="ghost danger-text"
              onClick={async () => {
                if (!(await ask(t("confirm_delete"), { danger: true }))) return;
                try {
                  await api(`/api/assets/${a.id}`, { method: "DELETE" });
                  setSel(null);
                  reload();
                } catch (e) {
                  toast(e.message, "error");
                }
              }}
            >
              {t("delete")}
            </button>
          </aside>
        )}
      </div>
    </div>
  );
}

function LicenseEditor({ asset, onSaved }) {
  const { t } = useI18n();
  const toast = useToast();
  const [license, setLicense] = useState(asset.license);
  const [source, setSource] = useState(asset.source);
  const [tags, setTags] = useState(asset.tags || "");
  useEffect(() => {
    setLicense(asset.license);
    setSource(asset.source);
    setTags(asset.tags || "");
  }, [asset.id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <form
      className="stack"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          await api(`/api/assets/${asset.id}`, {
            method: "PATCH",
            json: { license, source, tags },
          });
          toast(t("saved"));
          onSaved();
        } catch (er) {
          toast(er.message, "error");
        }
      }}
    >
      <Field label={t("license")}>
        <input
          value={license}
          maxLength={300}
          onChange={(e) => setLicense(e.target.value)}
        />
      </Field>
      <Field label={t("source")}>
        <input
          value={source}
          maxLength={300}
          onChange={(e) => setSource(e.target.value)}
        />
      </Field>
      <Field label={t("tags")}>
        <input value={tags} maxLength={300} onChange={(e) => setTags(e.target.value)} />
      </Field>
      {asset.attribution && (
        <p className="muted small">
          {t("attribution")}: {asset.attribution}
        </p>
      )}
      {asset.origin && <p className="muted small">{t("tl_source")}: {asset.origin}</p>}
      <button type="submit" className="small">
        {t("save")}
      </button>
    </form>
  );
}

export function BrandKit() {
  const { t } = useI18n();
  const toast = useToast();
  const { byId } = useAssets();
  const [brand, setBrand] = useState(() => ({
    ...DEFAULT_BRAND,
    ...loadLocal("tufu.brand", DEFAULT_BRAND),
  }));
  const [picker, setPicker] = useState(false);
  const set = (k, v) => setBrand((b) => ({ ...b, [k]: v }));
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("brand_kit")}</h1>
        <p className="muted">
          Saved in this browser and applied to new projects.
        </p>
      </header>
      <section className="card">
        <div className="grid-3">
          <Field label={t("primary")}>
            <input
              type="color"
              value={brand.primary}
              onChange={(e) => set("primary", e.target.value.toUpperCase())}
            />
          </Field>
          <Field label={t("accent")}>
            <input
              type="color"
              value={brand.accent}
              onChange={(e) => set("accent", e.target.value.toUpperCase())}
            />
          </Field>
          <Field label={t("wm_position")}>
            <Select
              value={brand.position}
              onChange={(v) => set("position", v)}
              options={["top-right", "top-left", "bottom-right", "bottom-left"]}
            />
          </Field>
        </div>
        <Field label={t("watermark")}>
          <input
            value={brand.watermark_text}
            maxLength={60}
            onChange={(e) => set("watermark_text", e.target.value)}
          />
        </Field>
        <Field label={t("logo")}>
          <div className="row gap">
            {brand.logo_asset_id && byId[brand.logo_asset_id] && (
              <AssetThumb
                asset={byId[brand.logo_asset_id]}
                small
                onClick={() => setPicker(true)}
              />
            )}
            <button className="ghost" onClick={() => setPicker(true)}>
              {t("choose_media")}
            </button>
            {brand.logo_asset_id && (
              <button
                className="ghost"
                onClick={() => set("logo_asset_id", null)}
              >
                {t("remove")}
              </button>
            )}
          </div>
        </Field>
        <div className="brand-swatch">
          <span style={{ backgroundColor: brand.primary }}>
            <b>{brand.watermark_text || t("primary")}</b>
          </span>
          <span style={{ backgroundColor: brand.accent }}>
            <b>{t("accent")}</b>
          </span>
        </div>
        <button
          onClick={() => {
            saveLocal("tufu.brand", brand);
            toast(t("saved"));
          }}
        >
          {t("save")}
        </button>
        {picker && (
          <AssetPicker
            kind="image"
            multiple={false}
            onClose={() => setPicker(false)}
            onDone={(ids) => {
              set("logo_asset_id", ids[0] || null);
              setPicker(false);
            }}
          />
        )}
      </section>
    </div>
  );
}

export function Batch() {
  const { t } = useI18n();
  const toast = useToast();
  const { byId } = useAssets();
  const [lines, setLines] = useState("");
  const [lang, setLang] = useState("en");
  const [seconds, setSeconds] = useState(30);
  const [provider, setProvider] = useState("template");
  const [options, setOptions] = useState(defaultOptions());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [startDate, setStartDate] = useState("");
  async function go() {
    setBusy(true);
    setError(null);
    try {
      const topics = lines
        .split("\n")
        .map((l) => l.trim())
        .filter(Boolean)
        .slice(0, 20);
      const items = [];
      for (const [i, topic] of topics.entries()) {
        const sb = await api("/api/storyboard", {
          method: "POST",
          json: { topic, lang, seconds, provider },
        });
        let date = "";
        if (startDate) {
          const d = new Date(startDate);
          d.setDate(d.getDate() + i);
          date = d.toISOString().slice(0, 10);
        }
        items.push({
          mode: "text",
          title: sb.title || topic.slice(0, 80),
          storyboard: sb,
          options,
          scheduled_for: date,
        });
      }
      const jobs = await api("/api/batch", { method: "POST", json: { items } });
      toast(`${jobs.length} ${t("queued")}`);
      location.hash = "#/projects";
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("batch_title")}</h1>
        <p className="muted">{t("batch_help")}</p>
      </header>
      <ErrorBox error={error} />
      <section className="card">
        <div className="grid-4">
          <Field label={t("language")}>
            <Select
              value={lang}
              onChange={setLang}
              options={[
                { value: "en", label: "English" },
                { value: "km", label: "ភាសាខ្មែរ" },
              ]}
            />
          </Field>
          <Field label={t("duration")}>
            <input
              type="number"
              min="5"
              max="300"
              value={seconds}
              onChange={(e) => setSeconds(Number(e.target.value))}
            />
          </Field>
          <Field label={t("script_source")}>
            <Select
              value={provider}
              onChange={setProvider}
              options={[
                { value: "template", label: t("src_template") },
                { value: "manual", label: t("src_manual") },
                { value: "ollama", label: t("src_ollama") },
              ]}
            />
          </Field>
          <Field label={`${t("schedule")} (day 1)`}>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
          </Field>
        </div>
        <Field label={t("topic")}>
          <textarea
            rows={8}
            value={lines}
            onChange={(e) => setLines(e.target.value)}
            lang={lang}
          />
        </Field>
        <details>
          <summary>
            {t("voice")} · {t("captions")} · {t("brand_kit")}
          </summary>
          <RenderSettings
            options={options}
            onChange={setOptions}
            lang={lang}
            assets={byId}
          />
        </details>
        <div className="row end">
          <button disabled={busy || !lines.trim()} onClick={go}>
            {busy ? <Spinner /> : null} {t("batch_go")}
          </button>
        </div>
      </section>
    </div>
  );
}

export function Calendar() {
  const { t } = useI18n();
  const toast = useToast();
  const { data, reload } = useJobs();
  const items = (data?.items || []).filter((j) => j.kind !== "analyze");
  const scheduled = items
    .filter((j) => j.scheduled_for)
    .sort((a, b) => a.scheduled_for.localeCompare(b.scheduled_for));
  const unscheduled = items.filter(
    (j) => !j.scheduled_for && j.status === "done",
  );
  const save = async (j, patch) => {
    try {
      await api(`/api/jobs/${j.id}`, { method: "PATCH", json: patch });
      reload();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const Row = ({ j }) => (
    <tr>
      <td>
        <input
          type="date"
          value={j.scheduled_for}
          onChange={(e) => save(j, { scheduled_for: e.target.value })}
          aria-label={t("schedule")}
        />
      </td>
      <td>
        <a href={`#/projects/${j.id}`}>{j.title || j.id.slice(0, 8)}</a>
      </td>
      <td>{t(j.status)}</td>
      <td>
        <input
          defaultValue={j.notes}
          onBlur={(e) =>
            e.target.value !== j.notes && save(j, { notes: e.target.value })
          }
          aria-label={t("notes")}
        />
      </td>
    </tr>
  );
  return (
    <div className="page">
      <header className="page-head row between wrap">
        <h1>{t("calendar")}</h1>
        <a className="button" href="/api/calendar.csv">
          {t("export_csv")}
        </a>
      </header>
      <p className="muted small">
        Local planning only — nothing is published automatically.
      </p>
      <section className="card">
        {!data ? (
          <Spinner />
        ) : (
          <table className="cal-table">
            <thead>
              <tr>
                <th>{t("schedule")}</th>
                <th>{t("title")}</th>
                <th>{t("status")}</th>
                <th>{t("notes")}</th>
              </tr>
            </thead>
            <tbody>
              {[...scheduled, ...unscheduled].map((j) => (
                <Row key={j.id} j={j} />
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

export function SystemStatus() {
  const { t, w } = useI18n();
  const [health, setHealth] = useState(null);
  const [caps, setCaps] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    api("/api/health").then(setHealth).catch(setError);
    api("/api/capabilities").then(setCaps).catch(setError);
  }, []);
  const ok = (b) => (
    <span className={`chip ${b ? "done" : "failed"}`}>
      {b ? t("ok") : t("unavailable")}
    </span>
  );
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("system")}</h1>
      </header>
      <ErrorBox error={error} />
      {health && (
        <section className="card">
          <h2>{t("health")}</h2>
          <table className="kv">
            <tbody>
              <tr>
                <th>{t("m_server")}</th>
                <td>
                  {ok(health.status === "ok")} v{health.version}
                </td>
              </tr>
              <tr>
                <th>FFmpeg</th>
                <td>
                  {ok(!!health.ffmpeg.ffmpeg)}{" "}
                  <small className="muted">{health.ffmpeg.ffmpeg}</small>
                </td>
              </tr>
              <tr>
                <th>{t("worker")} ({health.worker.mode})</th>
                <td>
                  {ok(health.worker.alive)}{" "}
                  {health.worker.last_seen_s != null && (
                    <small className="muted">
                      {t("x_last_seen", { s: health.worker.last_seen_s })}
                    </small>
                  )}
                </td>
              </tr>
              <tr>
                <th>{t("n_jobs")}</th>
                <td>
                  {Object.entries(health.jobs)
                    .map(([k, v]) => `${w(k)}: ${v}`)
                    .join(" · ") || "–"}
                </td>
              </tr>
              <tr>
                <th>{t("s_storage")}</th>
                <td>
                  {t("x_disk", { a: health.disk.free_gb, b: health.disk.quota_gb })}
                </td>
              </tr>
            </tbody>
          </table>
        </section>
      )}
      {caps && (
        <section className="card">
          <h2>{t("providers")}</h2>
          <table className="kv">
            <tbody>
              {caps.text_ai && (
                <tr>
                  <th>{t("text_ai")}</th>
                  <td>
                    {ok(caps.text_ai.available)}{" "}
                    <small className="muted">
                      {caps.text_ai.chain.join(" → ") || caps.text_ai.reason}
                    </small>
                  </td>
                </tr>
              )}
              <tr>
                <th>Ollama ({caps.ollama.model})</th>
                <td>
                  {ok(caps.ollama.reachable && caps.ollama.model_available)}{" "}
                  {!caps.ollama.reachable ? (
                    <small className="muted">
                      {caps.ollama.url} {caps.ollama.error}
                    </small>
                  ) : !caps.ollama.model_available ? (
                    <code>
                      {t("pull_model")} {caps.ollama.model}
                    </code>
                  ) : null}
                </td>
              </tr>
              <tr>
                <th>Edge TTS ({t("x_online")})</th>
                <td>
                  {ok(caps.tts.edge.installed && caps.tts.edge.enabled)}{" "}
                  <small className="muted">{caps.tts.edge.note}</small>
                </td>
              </tr>
              <tr>
                <th>{t("x_offline_khmer")}</th>
                <td>
                  {ok(false)}{" "}
                  <small className="muted">{caps.tts.offline_khmer.note}</small>
                </td>
              </tr>
              {caps.khmer_word_breaks && (
                <tr>
                  <th>{t("x_word_breaks")} (ICU)</th>
                  <td>
                    {ok(caps.khmer_word_breaks.available)}{" "}
                    <small className="muted">{caps.khmer_word_breaks.engine} — {caps.khmer_word_breaks.note}</small>
                  </td>
                </tr>
              )}
              <tr>
                <th>{t("mm_cat_speech")} (faster-whisper)</th>
                <td>
                  {ok(caps.transcription.ready)}{" "}
                  <small className="muted">{caps.transcription.reason}</small>
                </td>
              </tr>
              <tr>
                <th>{t("face_tracking")}</th>
                <td>{ok(caps.face_tracking)}</td>
              </tr>
              <tr>
                <th>{t("visual_source")}</th>
                <td>
                  {t("x_visual_sources")} · {t("x_stock")}{" "}
                  {ok(Boolean(caps.stock?.some((provider) => provider.enabled)))}{" "}
                  · {t("x_ai_images")} {ok(Boolean(caps.ai_image?.ready))}{caps.ai_image?.backend ? ` (${caps.ai_image.backend})` : ""}
                </td>
              </tr>
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
