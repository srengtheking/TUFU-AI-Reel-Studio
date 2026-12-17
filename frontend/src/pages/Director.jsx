import {
  FiBookOpen, FiCamera, FiCpu, FiFileText, FiFilm, FiImage, FiMic, FiMusic, FiPause, FiPlay, FiRefreshCw, FiScissors, FiSend, FiShare2,
  FiSmile, FiSun, FiUsers, FiVideo,
} from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, useToast } from "../components/ui.jsx";
import VideoQuality from "../components/VideoQuality.jsx";
import LipSync from "../components/LipSync.jsx";

const Pick = ({ options, ...rest }) => <Select {...rest} options={options.map(([value, label]) => ({ value, label }))} />;
const DONE = ["accepted", "owner_accepted"];
const STEP_CHIP = { done: "done", "in progress": "queued", waiting: "queued", partial: "queued", planned: "queued", todo: "" };

/** AI Movie Director: creative vision, directed shot list (camera, acting, dialogue, light, sound, continuity),
 * production progress, director review and controls. Everything comes from /api/director. */
export default function Director() {
  const { t } = useI18n();
  const [opts, setOpts] = useState(null);
  const [list, setList] = useState([]);
  const [open, setOpen] = useState("");
  const [error, setError] = useState(null);
  const load = useCallback(
    () =>
      Promise.all([api("/api/director/options"), api("/api/director/productions")])
        .then(([o, l]) => {
          setOpts(o);
          setList(l);
          setError(null);
          setOpen((cur) => cur || (l[0] && l[0].id) || "");
        })
        .catch(setError),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);
  if (error) return <ErrorBox error={error} />;
  if (!opts) return <Spinner />;
  return (
    <div className="page">
      <header className="page-head">
        <h1>
          <FiFilm aria-hidden="true" /> {t("dr_title")}
        </h1>
        <p className="muted">{t("dr_intro")}</p>
      </header>
      <LipSync />
      <section className="card">
        <h2>{t("dr_engine")}</h2>
        <p>
          {t("dr_mode_default")}: <b>{opts.default_movie_mode}</b> · {t("dr_generative")}:{" "}
          <b>{String(opts.require_generative_video)}</b> · {t("dr_fallbacks")}:{" "}
          <b>{String(opts.allow_static_image_fallback || opts.allow_slideshow_fallback)}</b> · {t("dr_repairs")}: <b>{opts.repair_attempts}</b>
        </p>
        <p className="muted small">
          {t("dr_hardware")}: {opts.profile} — {opts.profile_reason}. {opts.gpu?.present ? `${opts.gpu.name} ${opts.gpu.vram_gb} GB` : t("dr_no_gpu")}
        </p>
        <p className="muted small">{opts.camera_control}</p>
      </section>
      <NewDirection opts={opts} onDone={(pr) => (setOpen(pr.id), load())} />
      {list.length === 0 ? (
        <Empty>{t("dr_none")}</Empty>
      ) : (
        <section className="card">
          <h2>{t("dr_movies")}</h2>
          <Pick
            value={open}
            onChange={setOpen}
            options={list.map((p) => [p.id, `${p.title} · ${p.status} · ${p.progress.done}/${p.progress.shots} · ${fmtDate(p.created_at)}`])}
          />
        </section>
      )}
      {open && <Production id={open} opts={opts} key={open} onChange={load} />}
    </div>
  );
}

function NewDirection({ opts, onDone }) {
  const { t, w } = useI18n();
  const toast = useToast();
  const [projects, setProjects] = useState([]);
  const [o, setO] = useState({ project_id: "", version: 0, genre: "", mode: "auto", aspect: "9:16", clip_seconds: 5, gen_quality: "high", keep_look: false });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api("/api/movie-projects").then(setProjects).catch(() => setProjects([]));
  }, []);
  useEffect(() => {
    if (!o.project_id) return;
    api(`/api/movie-projects/${o.project_id}/storyboards`)
      .then((r) => setO((x) => ({ ...x, version: r.latest?.version || 0 })))
      .catch(() => setO((x) => ({ ...x, version: 0 })));
  }, [o.project_id]);
  const set = (k) => (v) => setO((x) => ({ ...x, [k]: v }));
  const go = () => {
    setBusy(true);
    api("/api/director/productions", { method: "POST", json: o })
      .then((pr) => {
        toast(o.mode === "auto" ? t("dr_started") : t("dr_planned"));
        onDone(pr);
      })
      .catch((e) => toast(e.message, "error"))
      .finally(() => setBusy(false));
  };
  return (
    <section className="card">
      <h2>{t("dr_new")}</h2>
      <div className="row" style={{ flexWrap: "wrap", gap: 12, alignItems: "end" }}>
        <Field label={t("dr_project")}>
          <Pick value={o.project_id} onChange={set("project_id")} options={[["", "—"], ...projects.map((p) => [p.id, p.title || p.idea.slice(0, 60)])]} />
        </Field>
        <Field label={t("dr_storyboard")}>
          <span>{o.version ? `v${o.version}` : o.project_id ? t("dr_prepare_sb") : "—"}</span>
        </Field>
        <Field label={t("dr_style")}>
          <Pick value={o.genre} onChange={set("genre")} options={[["", t("dr_style_auto")], ...Object.entries(opts.styles).map(([k, v]) => [k, w(k) === k ? v : w(k)])]} />
        </Field>
        <Field label={t("dr_mode")}>
          <Pick value={o.mode} onChange={set("mode")} options={opts.modes.map((m) => [m, t(`dr_mode_${m}`)])} />
        </Field>
        <Field label={t("dr_aspect")}>
          <Pick value={o.aspect} onChange={set("aspect")} options={[["9:16", "9:16"], ["16:9", "16:9"], ["1:1", "1:1"]]} />
        </Field>
        <button className="btn primary" disabled={busy || !o.project_id} onClick={go}>
          <FiPlay aria-hidden="true" /> {t("dr_start_directing")}
        </button>
      </div>
      <VideoQuality
        value={{ quality: o.gen_quality }}
        onChange={(v) => setO((x) => ({ ...x, gen_quality: v.quality }))}
        aspect={o.aspect}
        seconds={o.clip_seconds}
        custom={false}
      />
      <label className="row" style={{ gap: 6 }}>
        <input type="checkbox" checked={o.keep_look} aria-describedby="dr-keep-look" onChange={(e) => set("keep_look")(e.target.checked)} />
        {t("dr_keep_look")}
      </label>
      <p className="muted small" id="dr-keep-look">{t("dr_keep_look_note")}</p>
      <p className="muted small">{t("dr_new_note")}</p>
    </section>
  );
}

function Production({ id, opts, onChange }) {
  const { t, w } = useI18n();
  const toast = useToast();
  const [pr, setPr] = useState(null);
  const [error, setError] = useState(null);
  const url = `/api/director/productions/${id}`;
  const load = useCallback(() => api(url).then(setPr).catch(setError), [url]);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    const live = pr?.busy_job || (pr?.workflow?.on && !pr?.workflow?.stopped && !["approved", "stop"].includes(pr?.workflow?.next));
    if (!live) return undefined;
    const h = setInterval(load, pr?.busy_job ? 5000 : 15000);
    return () => clearInterval(h);
  }, [pr?.busy_job, pr?.workflow?.on, pr?.workflow?.stopped, pr?.workflow?.next, load]);
  const act = (path, json, msg) =>
    api(`${url}/${path}`, { method: path.startsWith("shots/") ? "PUT" : "POST", json })
      .then(() => {
        if (msg) toast(msg);
        load();
        onChange();
      })
      .catch((e) => toast(e.message, "error"));
  if (error) return <ErrorBox error={error} />;
  if (!pr) return <Spinner />;
  const vis = pr.settings.director;
  const busy = !!pr.busy_job;
  if (vis.pending)
    return (
      <>
        <section className="card">
          <h2>
            {pr.title} <span className="chip">{w(pr.status)}</span>
          </h2>
          <p>{t("dr_preparing")}</p>
          <button className="btn" onClick={load} aria-label={t("dr_refresh")}>
            <FiRefreshCw aria-hidden="true" />
          </button>
        </section>
        <Workflow pr={pr} act={act} busy={busy} />
      </>
    );
  const scenes = {};
  pr.shots.forEach((s) => (scenes[s.scene] = scenes[s.scene] || []).push(s));
  const pg = pr.progress;
  return (
    <>
      <section className="card">
        <h2>
          {pr.title} <span className="chip">{w(pr.status)}</span>
        </h2>
        <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
          <button className="btn primary" disabled={busy} onClick={() => act("start", {}, t("dr_started"))}>
            <FiPlay aria-hidden="true" /> {pg.done ? t("dr_resume") : t("dr_start")}
          </button>
          <button className="btn" disabled={!busy} onClick={() => act("pause", undefined, t("dr_paused"))}>
            <FiPause aria-hidden="true" /> {t("dr_pause")}
          </button>
          <Pick value={vis.genre} disabled={busy} onChange={(g) => act("style", { genre: g }, t("dr_restyled"))} options={Object.entries(opts.styles).map(([k, v]) => [k, w(k) === k ? v : w(k)])} />
          <button className="btn" onClick={() => act("review", undefined, t("dr_reviewed"))}>
            {t("dr_review_movie")}
          </button>
          <button className="btn" onClick={load} aria-label={t("dr_refresh")}>
            <FiRefreshCw aria-hidden="true" />
          </button>
        </div>
        <p>
          {t("dr_progress")}: {pg.done}/{pg.shots} · {t("dr_needs_review")}: {pg.needs_review} · {t("dr_attempts")}: {pg.attempts} ·{" "}
          {t("dr_eta")}: {pg.eta_s ? `${Math.round(pg.eta_s / 60)} min` : t("dr_unknown")} <small className="muted">({pg.eta_basis})</small>
        </p>
        {pr.result?.hold && (
          <div className="warn" role="alert">
            <b>{t("dr_hold")}:</b> {pr.result.hold.reason}
            <ul>
              {pr.result.hold.options.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </div>
        )}
      </section>
      <Workflow pr={pr} act={act} busy={busy} />
      <PublishApproved pr={pr} />
      <section className="card">
        <h2>{t("dr_vision")}</h2>
        <p>{vis.logline}</p>
        <ul>
          <li>
            {t("dr_style")}: <b>{vis.genre_label}</b> · {t("dr_mode")}: {t(`dr_mode_${vis.mode}`)} · {t("dr_pacing")}: {vis.pacing}
          </li>
          <li>
            {t("dr_palette")}: {vis.palette} · {t("dr_lighting")}: {vis.lighting_style}
          </li>
          <li>
            {t("dr_camera")}: {vis.camera_style}, {vis.lens}, {vis.depth_of_field} · {t("dr_music")}: {vis.music}
          </li>
          <li className="muted">{vis.lip_sync}</li>
        </ul>
        <h3>{t("dr_characters")}</h3>
        <ul>
          {vis.characters.map((c) => (
            <li key={c.name}>
              <b>{c.name}</b> — {c.role} {c.personality && `· ${c.personality}`} · {c.reference ? t("dr_ref_yes") : t("dr_ref_no")}
            </li>
          ))}
          {vis.relationships.map((r) => (
            <li key={r.characters.join("-")} className="muted">
              {r.characters.join(" ↔ ")}: {fill(t("dr_shared"), { n: r.shared_scenes })}
            </li>
          ))}
        </ul>
        <h3>{t("dr_arc")}</h3>
        <p className="small">
          {vis.emotional_arc.map((a) => `${a.scene}: ${a.emotion} (${a.intensity}/5, ${a.time_of_day})`).join(" → ")}
        </p>
      </section>
      <Review review={pr.review} pipeline={pr.pipeline} />
      {Object.entries(scenes).map(([seq, shots]) => (
        <section className="card" key={seq}>
          <h2>
            {fill(t("dr_scene"), { n: seq })}{" "}
            <small className="muted">
              {shots.filter((s) => DONE.includes(s.status)).length}/{shots.length}
            </small>
          </h2>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <button className="btn" disabled={busy} onClick={() => act("regenerate", { scene: Number(seq) }, t("dr_regen_done"))}>
              {t("dr_regen_scene")}
            </button>
            {opts.improve.map((a) => (
              <button key={a} className="btn" disabled={busy} onClick={() => act("improve", { aspect: a, scene: Number(seq) }, t("dr_improved"))}>
                {t(`dr_improve_${a}`)}
              </button>
            ))}
          </div>
          {shots.map((s) => (
            <Shot key={s.id} s={s} busy={busy} opts={opts} act={act} />
          ))}
        </section>
      ))}
    </>
  );
}

const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");

function Shot({ s, busy, opts, act }) {
  const { t, w } = useI18n();
  const [edit, setEdit] = useState(false);
  const d = s.direction || {};
  const [e, setE] = useState({ angle: d.camera?.angle || "", movement: d.camera?.movement || "", emotion: d.emotion || "neutral" });
  const acc = s.accepted;
  const save = () =>
    act(`shots/${s.id}`, { changes: { "camera.angle": e.angle, "camera.movement": e.movement, emotion: e.emotion } }, t("dr_saved")).then(() =>
      setEdit(false),
    );
  return (
    <details className="shot" style={{ marginTop: 8 }}>
      <summary>
        <b>{s.id}</b> <span className={`chip ${DONE.includes(s.status) ? "done" : s.status === "needs_owner_review" ? "failed" : ""}`}>{w(s.status)}</span>{" "}
        {d.description} · {s.seconds} s{s.attempts.length ? ` · ${fill(t("dr_tries"), { n: s.attempts.length })}` : ""}
      </summary>
      <div className="row" style={{ gap: 16, alignItems: "start", flexWrap: "wrap" }}>
        {acc?.asset_id && (
          <video controls preload="metadata" src={`/api/assets/${acc.asset_id}/content`} style={{ maxWidth: 200, maxHeight: 356 }} />
        )}
        <ul className="small" style={{ flex: 1, minWidth: 260 }}>
          <li>
            <b>{t("dr_camera")}:</b> {d.camera?.distance}, {d.camera?.angle}, {d.camera?.movement}, {d.camera?.lens}, {d.camera?.depth_of_field},{" "}
            {d.camera?.composition} · {t("dr_focus")}: {d.camera?.focus} <span className="muted">({d.camera?.control})</span>
          </li>
          {(d.performances || []).map((p) => (
            <li key={p.character}>
              <b>{p.character}:</b> {p.start_position} → {p.end_position}; {p.body_movement}; {p.facial_expression} ({p.emotional_state})
              {p.interaction && `; ${p.interaction}`}
              {p.environment_interaction && `; ${p.environment_interaction}`}
              {p.dialogue && <div className="muted">“{p.dialogue}”</div>}
            </li>
          ))}
          {(d.dialogue_direction || []).map((x, i) => (
            <li key={i}>
              <b>{t("dr_dialogue")}:</b> {x.character}: {x.delivery} ({x.rate >= 0 ? "+" : ""}
              {x.rate}% / {x.pitch >= 0 ? "+" : ""}
              {x.pitch} Hz, {t("dr_pause_before")} {x.pause_s} s) · {t("dr_lipsync")}: {d.lip_sync}
            </li>
          ))}
          <li>
            <b>{t("dr_lighting")}:</b> {d.lighting?.description} <span className="muted">[{d.lighting?.key}]</span>
          </li>
          <li>
            <b>{t("dr_sound")}:</b> {[d.sound?.music, ...(d.sound?.ambience || []), ...(d.sound?.sfx || [])].filter(Boolean).join(" · ")}{" "}
            <span className="muted">({d.sound?.status})</span>
          </li>
          {d.objective && <li><b>{t("dr_objective")}:</b> {d.objective}</li>}
          {d.previous && <li><b>{t("dr_previous")}:</b> {d.previous}</li>}
          <li>
            <b>{t("dr_continuity")}:</b> {(d.continuity || []).join("; ") || "—"}
          </li>
          <li className="muted">
            {t("dr_revisions")}: {(s.revisions || []).map((r) => `${r.change} (${r.by})`).join(" → ")}
          </li>
          {s.attempts.length > 0 && (
            <li className="muted">
              {t("dr_checks")}:{" "}
              {s.attempts
                .map((a) => `#${a.n} ${a.qc?.verdict || a.error || "?"}${a.rejected_for ? ` / ${a.rejected_for}` : ""}${a.took_s ? ` ${a.took_s}s` : ""}`)
                .join(", ")}
            </li>
          )}
        </ul>
      </div>
      <div className="row" style={{ gap: 8, flexWrap: "wrap", marginTop: 6 }}>
        <button className="btn" disabled={busy} onClick={() => setEdit(!edit)}>
          {t("dr_edit")}
        </button>
        <button className="btn" disabled={busy} onClick={() => act("regenerate", { shot: s.id }, t("dr_regen_done"))}>
          {t("dr_regen_shot")}
        </button>
        {["acting", "camera", "dialogue"].map((a) => (
          <button key={a} className="btn" disabled={busy} onClick={() => act("improve", { aspect: a, shot: s.id }, t("dr_improved"))}>
            {t(`dr_improve_${a}`)}
          </button>
        ))}
      </div>
      {edit && (
        <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "end", marginTop: 6 }}>
          <Field label={t("dr_angle")}>
            <Pick value={e.angle} onChange={(v) => setE({ ...e, angle: v })} options={["eye level", "low angle", "high angle", "overhead"].map((x) => [x, w(x)])} />
          </Field>
          <Field label={t("dr_movement")}>
            <input value={e.movement} maxLength={200} onChange={(ev) => setE({ ...e, movement: ev.target.value })} />
          </Field>
          <Field label={t("dr_emotion")}>
            <Pick value={e.emotion} onChange={(v) => setE({ ...e, emotion: v })} options={opts.emotions.map((x) => [x, x])} />
          </Field>
          <button className="btn primary" onClick={save}>
            {t("dr_save")}
          </button>
        </div>
      )}
    </details>
  );
}

function Review({ review, pipeline }) {
  const { t, w } = useI18n();
  if (!review) return null;
  const o = review.objective;
  return (
    <section className="card">
      <h2>{t("dr_review")}</h2>
      <p>
        {t("dr_accepted")}: {o.accepted} · {t("dr_failed")}: {o.failed.length}
      </p>
      {o.failed.length > 0 && (
        <ul>
          {o.failed.map((f) => (
            <li key={f.shot}>
              ✗ {f.shot}: {f.reason || f.last} ({fill(t("dr_tries"), { n: f.attempts })})
            </li>
          ))}
        </ul>
      )}
      {[...o.continuity_plan, ...o.continuity_clips].length > 0 && (
        <>
          <h3>{t("dr_continuity")}</h3>
          <ul className="small">
            {[...o.continuity_plan, ...o.continuity_clips].slice(0, 30).map((c, i) => (
              <li key={i}>
                ! {c.shot}: {c.detail}
                {c.repair && <span className="muted"> — {c.repair}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
      {review.visual?.length > 0 && (
        <>
          <h3>{t("vr_title")}</h3>
          <p className="muted small">{t("vr_note")}</p>
          <ul className="small">
            {review.visual.map((v) => (
              <li key={v.shot}>
                {v.shot}: {t(`vr_${v.status}`)}{v.people === "no" ? ` · ${t("vr_other_person")}: ${v.people_note}` : ""}
                {v.faults.map((f) => ` · ${f.what}`).join("")} {!v.model && <span className="muted">{v.note}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="muted small">
        {t("dr_not_assessed")}: {review.not_assessed.join("; ")}
      </p>
      <h3>{t("dr_pipeline")}</h3>
      <ol className="small">
        {pipeline.map((s) => (
          <li key={s.step}>
            {s.label}: <span className={`chip ${STEP_CHIP[s.status] ?? ""}`}>{w(s.status)}</span> {s.detail && <span className="muted">{s.detail}</span>}
          </li>
        ))}
      </ol>
    </section>
  );
}

/* ---------- the movie workflow (Master Agent → Director → crew → editor/QC → pieces → Telegram → platforms) ---------- */
const WF_STATE = (st) =>
  ["done", "on", "pass"].includes(st) ? "done" : ["fail", "failed"].includes(st) ? "fail" : ["todo", "off", "n/a", ""].includes(st) ? "todo" : "active";
const WF_COLOR = { done: "var(--ok, #22c55e)", active: "var(--accent)", fail: "var(--danger)", todo: "var(--line)" };

function WfBox({ icon: Icon, label, sub, steps, by, big }) {
  const states = steps.map((k) => WF_STATE(by[k]?.status ?? ""));
  const st = states.includes("fail") ? "fail" : states.every((x) => x === "done") ? "done" : states.some((x) => x !== "todo") ? "active" : "todo";
  const detail = steps.map((k) => by[k] && `${by[k].status}${by[k].detail ? ` — ${by[k].detail}` : ""}`).filter(Boolean).join(" · ");
  return (
    <div
      title={detail}
      style={{ border: `1px solid ${WF_COLOR[st]}`, borderRadius: 10, padding: big ? "12px 14px" : "8px 10px", textAlign: "center", flex: 1, minWidth: 0 }}
    >
      {Icon && <Icon aria-hidden="true" />}
      <div style={{ fontWeight: 700, fontSize: big ? "1rem" : "0.85rem" }}>{label}</div>
      {sub && <div className="muted small">{sub}</div>}
      <span className={`chip ${st === "fail" ? "failed" : ""}`} style={{ color: WF_COLOR[st] }}>
        {steps.map((k) => by[k]?.status ?? "—").join(" / ")}
      </span>
    </div>
  );
}

const Down = () => (
  <div aria-hidden="true" className="muted" style={{ textAlign: "center", lineHeight: "18px" }}>
    ↓
  </div>
);

function Workflow({ pr, act, busy }) {
  const { t } = useI18n();
  const by = Object.fromEntries((pr.pipeline || []).map((s) => [s.step, s]));
  const wf = pr.workflow || {};
  const crew = [
    [FiBookOpen, t("dr_wf_story"), ["story"]],
    [FiFileText, t("dr_wf_screen"), ["screenplay"]],
    [FiUsers, t("dr_wf_chars"), ["characters"]],
    [FiCamera, t("dr_wf_camera"), ["shots"]],
    [FiSmile, t("dr_wf_acting"), ["acting"]],
    [FiMic, t("dr_wf_dialogue"), ["dialogue"]],
    [FiSun, t("dr_wf_light"), ["vision"]],
    [FiVideo, t("dr_wf_video"), ["video", "review", "repair"]],
    [FiMusic, t("dr_wf_sound"), ["sound"]],
  ];
  const row = { display: "flex", gap: 8 };
  return (
    <section className="card">
      <h2>{t("dr_wf")}</h2>
      <div className="row" style={{ flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        <label className="row" style={{ gap: 6 }}>
          <input
            type="checkbox"
            checked={!!wf.on}
            disabled={busy && !wf.on}
            onChange={(e) => act("workflow", { on: e.target.checked, quality: wf.quality || "preview" }, e.target.checked ? t("dr_wf_on") : t("dr_wf_off"))}
          />
          {t("dr_wf_auto")}
        </label>
        <Pick
          value={wf.quality || "preview"}
          aria-label={t("dr_wf_quality")}
          onChange={(q) => act("workflow", { on: !!wf.on, quality: q })}
          options={[
            ["preview", t("dr_wf_preview")],
            ["final", t("dr_wf_final")],
          ]}
        />
        <span className="muted small">
          {t("dr_wf_next")}: <b>{wf.next}</b> — {wf.why}
        </span>
      </div>
      {wf.stopped && (
        <div className="warn" role="alert">
          <b>{t("dr_wf_stopped")}:</b> {wf.stopped} <span className="muted">({t("dr_wf_continue")})</span>
        </div>
      )}
      <p className="muted small">{t("dr_wf_note")}</p>
      <div style={{ maxWidth: 760 }}>
        <WfBox big icon={FiCpu} label={t("dr_wf_master")} sub={t("dr_wf_master_sub")} steps={["master_agent"]} by={by} />
        <Down />
        <WfBox big icon={FiFilm} label={t("dr_title")} sub={t("dr_wf_director_sub")} steps={["vision"]} by={by} />
        <Down />
        {[0, 3, 6].map((i) => (
          <div key={i} style={{ ...row, marginBottom: 8 }}>
            {crew.slice(i, i + 3).map(([ic, l, st]) => (
              <WfBox key={l} icon={ic} label={l} steps={st} by={by} />
            ))}
          </div>
        ))}
        <Down />
        <WfBox big icon={FiScissors} label={t("dr_wf_editor")} steps={["edit", "qc"]} by={by} />
        <Down />
        <div style={row}>
          <WfBox label={t("dr_wf_movie")} steps={["edit"]} by={by} />
          <WfBox icon={FiImage} label={t("dr_wf_poster")} steps={["poster"]} by={by} />
          <WfBox label={t("dr_wf_trailer")} steps={["trailer", "reels"]} by={by} />
        </div>
        <Down />
        <WfBox big icon={FiSend} label={t("dr_wf_telegram")} steps={["approval"]} by={by} />
        <Down />
        <WfBox big icon={FiShare2} label="YouTube · Facebook · TikTok" sub={t("dr_wf_publish_sub")} steps={["publish", "analytics"]} by={by} />
      </div>
    </section>
  );
}

/* ---------- publishing request for approved pieces (waits for the separate publishing approval) ---------- */
function PublishApproved({ pr }) {
  const { t } = useI18n();
  const toast = useToast();
  const [data, setData] = useState(null);
  const [accounts, setAccounts] = useState([]);
  const [sel, setSel] = useState({});
  const [title, setTitle] = useState("");
  const quality = pr.workflow?.quality || "preview";
  const url = `/api/movie-projects/${pr.project_id}/storyboards/${pr.storyboard_version}/reviews?quality=${quality}&source=real`;
  useEffect(() => {
    api(url).then(setData).catch(() => setData(null));
    api("/api/publish/accounts").then(setAccounts).catch(() => setAccounts([]));
  }, [url, pr.updated_at]);
  const ready = (data?.pieces || []).filter((x) => x.review?.status === "approved" && !x.piece.startsWith("poster"));
  if (!ready.length) return null;
  const ids = Object.keys(sel).filter((k) => sel[k]);
  const send = (x) =>
    api(`/api/movie-reviews/${x.review.id}/publish`, { method: "POST", json: { account_ids: ids, title: title || x.piece } })
      .then((r) => {
        const bad = r.results.filter((y) => !y.ok);
        toast(bad.length ? bad.map((y) => y.error).join("; ") : t("dr_pub_sent"), bad.length ? "error" : undefined);
      })
      .catch((e) => toast(e.message, "error"));
  return (
    <section className="card">
      <h2>{t("dr_pub")}</h2>
      <p className="muted small">{t("dr_pub_note")}</p>
      {accounts.length ? (
        <div className="row" style={{ flexWrap: "wrap", gap: 12 }}>
          {accounts.map((a) => (
            <label key={a.id} className="row" style={{ gap: 6 }}>
              <input type="checkbox" checked={!!sel[a.id]} onChange={(e) => setSel({ ...sel, [a.id]: e.target.checked })} />
              {a.platform}: {a.name}
            </label>
          ))}
        </div>
      ) : (
        <p className="muted">{t("dr_pub_no_accounts")}</p>
      )}
      <Field label={t("dr_pub_title")}>
        <input value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
      </Field>
      <ul>
        {ready.map((x) => (
          <li key={x.piece}>
            {x.piece}{" "}
            <button className="btn" disabled={!ids.length} onClick={() => send(x)}>
              {t("dr_pub_request")}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
