import { FiFilm, FiPlay, FiRefreshCw } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import LocalAI from "../components/LocalAI.jsx";
import VideoQuality from "../components/VideoQuality.jsx";
import { useI18n } from "../i18n.jsx";
import {
  Empty,
  ErrorBox,
  Field,
  Select,
  Spinner,
  useAssets,
  useToast,
} from "../components/ui.jsx";

const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");
const ACTIVE = ["generating"];
const OUTPUT = { "9:16": [720, 1280], "16:9": [1280, 720], "1:1": [720, 720] }; // preview cut: production.SIZES
const Pick = ({ options, ...rest }) => <Select {...rest} options={options.map(([value, label]) => ({ value, label }))} />;

/** Create → Realistic AI Video Studio: engine status, model manager, director plan, productions with shot-by-shot
 * motion check results and owner review, and the quality inspector. Everything comes from /api/realvideo. */
export default function RealVideo() {
  const { t } = useI18n();
  const [st, setSt] = useState(null);
  const [list, setList] = useState([]);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState("");

  const load = useCallback(
    () =>
      Promise.all([api("/api/realvideo/status"), api("/api/realvideo/productions")])
        .then(([s, l]) => {
          setSt(s);
          setList(l);
          setError(null);
        })
        .catch(setError),
    [],
  );
  useEffect(() => {
    load();
    const id = setInterval(() => api("/api/realvideo/productions").then(setList).catch(() => {}), 5000);
    return () => clearInterval(id);
  }, [load]);

  if (!st) return <div className="page">{error ? <ErrorBox error={error} /> : <Spinner />}</div>;
  const strict = st.require_generative_video && !st.allow_static_image_fallback && !st.allow_slideshow_fallback;
  return (
    <div className="page">
      <header className="page-head">
        <h1>
          <FiFilm className="inline-icon" aria-hidden="true" /> {t("nav_realvideo")}
        </h1>
        <p className="muted">{fill(t("rv_intro"), { n: st.repair_attempts })}</p>
      </header>
      <ErrorBox error={error} />
      <section className="card">
        <h2>{t("rv_engine")}</h2>
        <dl className="facts">
          <dt>{t("rv_mode")}</dt>
          <dd>
            {st.default_mode} <span className={`chip ${strict ? "done" : ""}`}>{strict ? t("rv_strict_on") : t("rv_strict_off")}</span>
          </dd>
          <dt>{t("rv_profile")}</dt>
          <dd>
            {st.profile} <span className="muted small">({st.profile_reason})</span>
          </dd>
          <dt>{t("rv_gpu")}</dt>
          <dd>
            {st.gpu.present ? (
              <>
                {st.gpu.name} · {st.gpu.vram_gb} GB
                {st.gpu.where === "comfyui" && <span className="muted small"> ({t("rv_gpu_comfy")})</span>}
              </>
            ) : (
              <p className="warn">{st.gpu.host_gpu ? fill(t("rv_gpu_host"), { g: st.gpu.host_gpu }) : t("rv_gpu_none")}</p>
            )}
          </dd>
          <dt>{t("rv_usable_local")}</dt>
          <dd>
            <ModelChips names={st.usable_local} empty={t("rv_none_now")} />
          </dd>
          <dt>{t("rv_usable_remote")}</dt>
          <dd>
            <ModelChips names={st.usable_remote} empty={t("rv_none_now")} />
            <div className="muted small">{t("rv_remote_note")}</div>
          </dd>
          <dt>{t("rv_lipsync")}</dt>
          <dd className="muted">{st.lip_sync}</dd>
        </dl>
      </section>
      <LocalAI />
      <NewProduction
        onCreated={(p) => {
          load();
          setOpen(p.id);
        }}
      />
      <section className="card">
        <h2>{t("rv_productions")}</h2>
        {!list.length && <Empty>{t("rv_none")}</Empty>}
        <div className="rv-list">
          {list.map((p) => (
            <div key={p.id} className={`rv-prod ${open === p.id ? "open" : ""}`}>
              <button
                className="rv-prod-head"
                aria-expanded={open === p.id}
                onClick={() => setOpen(open === p.id ? "" : p.id)}
              >
                <span className="rv-prod-title">
                  <strong>{p.title}</strong>
                  <small className="muted">
                    {p.mode} · {p.shots.length} {t("rv_shot").toLowerCase()}
                  </small>
                </span>
                <span className="rv-prod-chips">
                  {Object.entries(p.counts).map(([k, v]) => (
                    <span key={k} className={`chip ${k}`}>
                      {v} {t(`st_${k}`)}
                    </span>
                  ))}
                  <span className={`chip ${p.status}`}>{t(`st_${p.status}`)}</span>
                </span>
              </button>
              {open === p.id && <Production id={p.id} onChange={load} />}
            </div>
          ))}
        </div>
      </section>
      <Models />
      <Inspector />
    </div>
  );
}

function ModelChips({ names, empty }) {
  if (!names || !names.length) return <span className="muted">{empty}</span>;
  return (
    <span className="row wrap gap-s">
      {names.map((n) => (
        <span key={n} className="chip done">
          {n}
        </span>
      ))}
    </span>
  );
}

function NewProduction({ onCreated }) {
  const { t, w } = useI18n();
  const toast = useToast();
  const [f, setF] = useState({
    source: "prompt",
    prompt: "",
    subjects: [],
    seconds: 5,
    clip_seconds: 5,
    aspect: "9:16",
    style: "realistic",
    gen_quality: "auto",
    project_id: "",
    version: 1,
  });
  const [projects, setProjects] = useState([]);
  const [versions, setVersions] = useState([]);
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setF({ ...f, [k]: e?.target ? e.target.value : e });

  useEffect(() => {
    if (f.source === "movie" && !projects.length)
      api("/api/movie-projects").then(setProjects).catch(setError);
  }, [f.source, projects.length]);
  useEffect(() => {
    if (f.source !== "movie" || !f.project_id) return;
    api(`/api/movie-projects/${f.project_id}/storyboards`)
      .then((d) => {
        setVersions(d.versions || []);
        setF((x) => ({ ...x, version: d.latest ? d.latest.version : 0 }));
      })
      .catch(setError);
  }, [f.source, f.project_id]);

  // the server plans the same number of shots: production.prompt_shots
  const shots = Math.max(1, Math.min(12, Math.ceil(Number(f.seconds) / Number(f.clip_seconds)) || 1));
  const subjects = Array.from({ length: shots }, (_, i) => f.subjects[i] || "");
  const body = () => ({
    ...f,
    subjects: f.source === "prompt" && shots > 1 ? subjects : [],
    seconds: Number(f.seconds),
    clip_seconds: Number(f.clip_seconds),
    version: f.source === "movie" ? Number(f.version) : 0,
  });
  const showPlan = () =>
    api("/api/realvideo/plan", {
      method: "POST",
      json: { project_id: f.project_id, version: Number(f.version), clip_seconds: Number(f.clip_seconds) },
    })
      .then(setPlan)
      .catch(setError);
  const noBoard = f.source === "movie" && f.project_id && !versions.length;
  const prepare = (mode) => {
    setBusy(true);
    api("/api/director/productions", {
      method: "POST",
      json: { project_id: f.project_id, version: 0, mode, aspect: f.aspect, clip_seconds: Number(f.clip_seconds) },
    })
      .then(() => {
        toast(t("rv_prepare_started"));
        window.location.hash = "#/director";
      })
      .catch(setError)
      .finally(() => setBusy(false));
  };
  const create = (start) => {
    setBusy(true);
    api("/api/realvideo/productions", { method: "POST", json: { ...body(), start } })
      .then((p) => {
        toast(t("rv_create"));
        setError(null);
        onCreated(p);
      })
      .catch(setError)
      .finally(() => setBusy(false));
  };

  return (
    <section className="card">
      <h2>{t("rv_new")}</h2>
      <ErrorBox error={error} />
      <Field label={t("rv_source")}>
        <Pick
          value={f.source}
          onChange={set("source")}
          options={[
            ["prompt", t("rv_src_prompt")],
            ["movie", t("rv_src_movie")],
          ]}
        />
      </Field>
      {f.source === "prompt" ? (
        <>
          <Field label={t("rv_prompt")}>
            <textarea rows={3} value={f.prompt} onChange={set("prompt")} placeholder={t("rv_prompt_ph")} />
          </Field>
          <Field label={t("rv_seconds")}>
            <input type="number" min={2} max={60} value={f.seconds} onChange={set("seconds")} />
          </Field>
        </>
      ) : (
        <>
          <Field label={t("rv_project")}>
            <Pick
              value={f.project_id}
              onChange={set("project_id")}
              options={[["", "—"], ...projects.map((p) => [p.id, p.title || p.idea?.slice(0, 60) || p.id])]}
            />
          </Field>
          {noBoard ? (
            <div className="warn">
              <p>{t("rv_no_board")}</p>
              <div className="row" style={{ gap: 8 }}>
                <button className="btn primary" disabled={busy} onClick={() => prepare("auto")}>
                  <FiFilm aria-hidden="true" /> {t("rv_prepare_auto")}
                </button>
                <button className="btn" disabled={busy} onClick={() => prepare("assisted")}>
                  {t("rv_prepare_assisted")}
                </button>
              </div>
            </div>
          ) : (
            <Field label={t("rv_version")}>
              <Pick
                value={String(f.version)}
                onChange={set("version")}
                options={versions.map((v) => [String(v.version), `v${v.version} · ${fmtDate(v.created_at)}`])}
              />
            </Field>
          )}
        </>
      )}
      <div className="grid-3">
        <Field label={t("rv_clip")}>
          <input type="number" min={2} max={8} value={f.clip_seconds} onChange={set("clip_seconds")} />
        </Field>
        <Field label={t("rv_aspect")}>
          <Pick value={f.aspect} onChange={set("aspect")} options={["9:16", "16:9", "1:1"].map((a) => [a, a])} />
        </Field>
        <Field label={t("rv_style")}>
          <Pick
            value={f.style}
            onChange={set("style")}
            options={["realistic", "2d_animation", "3d_animation", "anime"].map((a) => [a, w(a)])}
          />
        </Field>
      </div>
      <VideoQuality
        value={{ quality: f.gen_quality }}
        onChange={(v) => setF({ ...f, gen_quality: v.quality })}
        aspect={f.aspect}
        seconds={Math.min(5, Number(f.clip_seconds))}
        output={OUTPUT[f.aspect]}
        custom={false}
      />
      {f.source === "prompt" && (shots > 1 ? (
        <fieldset className="shot-subjects">
          <legend>{t("rv_subjects")}</legend>
          <p className="muted small">{t("rv_subjects_hint")}</p>
          <div className="shot-subject-grid">
            {subjects.map((value, i) => (
              <Field key={i} label={`${t("rv_shot")} ${i + 1}`}>
                <input
                  value={value}
                  maxLength={300}
                  placeholder={t("rv_subject_ph")}
                  onChange={(e) => setF({ ...f, subjects: subjects.map((x, k) => (k === i ? e.target.value : x)) })}
                />
              </Field>
            ))}
          </div>
        </fieldset>
      ) : (
        <p className="muted small">{t("rv_subjects_one")}</p>
      ))}
      <div className="row">
        {f.source === "movie" && (
          <button className="btn" disabled={!f.project_id || noBoard} onClick={showPlan}>
            {t("rv_plan")}
          </button>
        )}
        <button className="btn" disabled={busy || noBoard} onClick={() => create(false)}>
          {t("rv_create")}
        </button>
        <button className="btn primary" disabled={busy || noBoard} onClick={() => create(true)}>
          {busy ? <Spinner /> : <FiPlay aria-hidden="true" />} {t("rv_create_start")}
        </button>
      </div>
      {plan && (
        <div>
          <p>
            <b>{fill(t("rv_shots_n"), { n: plan.count, s: plan.seconds, l: plan.lip_sync_shots })}</b>
          </p>
          <table className="table">
            <thead>
              <tr>
                <th>{t("rv_shot")}</th>
                <th>{t("q_kind")}</th>
                <th>{t("x_subjects")}</th>
                <th>s</th>
              </tr>
            </thead>
            <tbody>
              {plan.shots.slice(0, 80).map((s) => (
                <tr key={s.id}>
                  <td>{s.id}</td>
                  <td>
                    {w(s.type)} · {s.camera}
                  </td>
                  <td>
                    {s.subjects.map((x) => `${x.character}: ${x.action}`).join(", ") || s.environment_motion.join(", ")}
                    {s.lip_sync === "needed" ? " · lip sync" : ""}
                  </td>
                  <td>{s.seconds}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Production({ id, onChange }) {
  const { t, w } = useI18n();
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => api(`/api/realvideo/productions/${id}`).then(setP).catch(setError), [id]);
  useEffect(() => {
    load();
    const iv = setInterval(load, 4000);
    return () => clearInterval(iv);
  }, [load]);
  if (!p) return error ? <ErrorBox error={error} /> : <Spinner />;
  const act = (path, json) =>
    api(path, { method: "POST", json })
      .then(() => {
        load();
        onChange();
      })
      .catch(setError);
  const cut = p.result?.cut;
  const hold = p.result?.hold;
  return (
    <div className="card">
      <ErrorBox error={error} />
      <div className="row">
        {!p.busy_job && !ACTIVE.includes(p.status) && p.status !== "cut_ready" && (
          <button className="btn primary" onClick={() => act(`/api/realvideo/productions/${id}/start`, {})}>
            <FiPlay aria-hidden="true" /> {t("rv_start")}
          </button>
        )}
        {p.busy_job && p.status === "held" && (
          <button className="btn" onClick={() => act(`/api/jobs/${p.busy_job}/resume`)}>
            <FiRefreshCw aria-hidden="true" /> {t("rv_resume_job")}
          </button>
        )}
      </div>
      {hold && p.status === "held" && (
        <div className="warn" role="alert">
          <b>{t("rv_held")}</b>
          <p>{hold.reason}</p>
          <b>{t("rv_options")}</b>
          <ul>
            {hold.options.map((o) => (
              <li key={o}>{o}</li>
            ))}
          </ul>
        </div>
      )}
      {cut && (
        <div>
          <h3>{t("rv_cut")}</h3>
          <video
            controls
            preload="metadata"
            style={{ maxWidth: 320, width: "100%" }}
            src={`/api/realvideo/productions/${id}/files/${cut.file}`}
          />
          <p className="muted">
            {cut.label} · {cut.duration} s · {cut.models.join(", ")}
          </p>
          <p className="muted">
            {t("rv_scaling")}: {cut.scaling_note}
          </p>
        </div>
      )}
      {p.source === "movie" && p.status === "cut_ready" && (
        <p>
          <a href={`#/movies/${p.project_id}`}>{t("rv_open_movie")}</a>
        </p>
      )}
      <table className="table">
        <thead>
          <tr>
            <th>{t("rv_shot")}</th>
            <th>{t("rv_status")}</th>
            <th>{t("rv_attempts")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {p.shots.map((s) => (
            <tr key={s.id}>
              <td title={s.prompt}>
                {s.id}
                <br />
                <small className="muted">
                  {w(s.type)} · {s.start_frame}
                  {s.lip_sync === "needed" ? " · lip sync not applied" : ""}
                </small>
              </td>
              <td>{t(`st_${s.status}`)}</td>
              <td>
                {s.attempts.map((a) => (
                  <div key={a.n}>
                    #{a.n} {t(`v_${a.qc?.verdict}`)}
                    {a.qc?.outside_two_layers != null && ` (${Math.round(a.qc.outside_two_layers * 100)} %)`}
                    {a.subject?.checked &&
                      ` · ${a.subject.ok ? fill(t("rv_person_found"), { k: a.subject.with_person, n: a.subject.frames }) : t("rv_person_missing")}`}
                    {a.visual && (
                      <details className="small">
                        <summary>{t(`vr_${a.visual.status}`)}{a.visual.same_people === "no" ? ` · ${t("vr_other_person")}` : ""}</summary>
                        {a.visual.seen && <p>{t("vr_seen")}: {a.visual.seen}</p>}
                        {a.visual.faults.map((f, k) => <p key={k}>{f.confidence === "high" ? "✗" : "?"} {f.what}</p>)}
                        {a.visual.people_note && <p>{a.visual.people_note}</p>}
                        <p className="muted">{a.visual.model ? t("vr_note") : a.visual.note}</p>
                      </details>
                    )}
                    {a.asset_id && (
                      <>
                        {" "}
                        <a href={`/api/assets/${a.asset_id}/content`} target="_blank" rel="noreferrer">
                          ▶
                        </a>
                      </>
                    )}
                    {s.status === "needs_owner_review" && a.asset_id && (
                      <button
                        className="btn"
                        onClick={() =>
                          act(`/api/realvideo/productions/${id}/shots/${s.id}/review`, { action: "accept", attempt: a.n })
                        }
                      >
                        {t("rv_accept")}
                      </button>
                    )}
                  </div>
                ))}
              </td>
              <td>
                {s.status === "needs_owner_review" && (
                  <>
                    <button
                      className="btn"
                      onClick={() => act(`/api/realvideo/productions/${id}/shots/${s.id}/review`, { action: "retry" })}
                    >
                      {t("rv_retry")}
                    </button>
                    <button
                      className="btn"
                      onClick={() => act(`/api/realvideo/productions/${id}/shots/${s.id}/review`, { action: "skip" })}
                    >
                      {t("rv_skip")}
                    </button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!!p.notes.length && (
        <details>
          <summary>{t("rv_notes")}</summary>
          <ul>
            {p.notes.slice(-20).map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function Models() {
  const { t } = useI18n();
  const [m, setM] = useState(null);
  useEffect(() => {
    api("/api/realvideo/models").then(setM).catch(() => {});
  }, []);
  if (!m) return null;
  return (
    <section className="card">
      <h2>{t("rv_models")}</h2>
      <table className="table">
        <thead>
          <tr>
            <th>{t("rv_model")}</th>
            <th>{t("rv_tasks")}</th>
            <th>{t("rv_vram")}</th>
            <th>{t("rv_licence")}</th>
            <th>{t("rv_local")}</th>
            <th>{t("rv_remote")}</th>
          </tr>
        </thead>
        <tbody>
          {m.models.map((x) => (
            <tr key={x.id}>
              <td>
                <a href={x.source} target="_blank" rel="noreferrer">
                  {x.name}
                </a>
                {x.verified_here && (
                  <>
                    <br />
                    <small className="muted">
                      {t("rv_verified")}: {x.verified_here}
                    </small>
                  </>
                )}
              </td>
              <td>{x.tasks.join(", ")}</td>
              <td>
                <small>{x.vram_stated}</small>
              </td>
              <td>
                <small>{x.licence}</small>
              </td>
              <td>
                <small>{x.verdict.local}</small>
              </td>
              <td>
                <small>{x.verdict.remote || "—"}</small>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Inspector() {
  const { t } = useI18n();
  const { assets } = useAssets("video");
  const [aid, setAid] = useState("");
  const [r, setR] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = () => {
    setBusy(true);
    api("/api/realvideo/qc", { method: "POST", json: { asset_id: aid } })
      .then((x) => {
        setR(x);
        setError(null);
      })
      .catch(setError)
      .finally(() => setBusy(false));
  };
  return (
    <section className="card">
      <h2>{t("rv_qc")}</h2>
      <p className="muted">{t("rv_qc_intro")}</p>
      <ErrorBox error={error} />
      <div className="row">
        <Field label={t("rv_qc_asset")}>
          <Pick
            value={aid}
            onChange={setAid}
            options={[["", "—"], ...(assets || []).map((a) => [a.id, a.original_name || a.filename || a.id])]}
          />
        </Field>
        <button className="btn" disabled={!aid || busy} onClick={run}>
          {busy ? <Spinner /> : null} {t("rv_qc_run")}
        </button>
      </div>
      {r && (
        <div>
          <p>
            <b>
              {t("rv_verdict")}: {t(`v_${r.verdict}`)}
            </b>{" "}
            — {r.reason}
          </p>
          <p className="muted">
            {r.width}×{r.height} · {r.fps} fps · {r.duration} s · outside 1 layer {r.outside_one_layer} · outside 2 layers{" "}
            {r.outside_two_layers} · camera shift {r.camera_shift_px} px · frozen {r.frozen_ratio}
          </p>
          <p className="muted">{t("rv_qc_limits")}</p>
        </div>
      )}
    </section>
  );
}
