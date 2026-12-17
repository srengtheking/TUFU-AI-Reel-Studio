import {
  FiArrowLeft,
  FiBookOpen,
  FiEdit3,
  FiFilm,
  FiPlus,
  FiSave,
} from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import LipSync from "../components/LipSync.jsx";
import { useI18n } from "../i18n.jsx";
import {
  Empty,
  ErrorBox,
  Field,
  Progress,
  Select,
  Spinner,
  Toggle,
  useToast,
} from "../components/ui.jsx";
import SoundDirector from "../components/SoundDirector.jsx";

const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");
const human = (s) => String(s || "").replace(/_/g, " ");

/** AI Movie Studio → Movie projects: list + create, or one project's screenplay (route #/movies/<id>). */
export default function MovieStudio({ id }) {
  return id ? <Project id={id} /> : <Projects />;
}

function Projects() {
  const { t, w } = useI18n();
  const toast = useToast();
  const [opts, setOpts] = useState(null);
  const [list, setList] = useState(null);
  const [error, setError] = useState(null);
  const [f, setF] = useState({
    title: "",
    idea: "",
    genre: "fantasy",
    style: "2d_animation",
    lang: "km",
    audience: "families",
    minutes: 3,
    narration: true,
    dialogue: true,
  });
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const load = useCallback(
    () => api("/api/movie-projects").then(setList).catch(setError),
    [],
  );
  useEffect(() => {
    api("/api/movie-studio/options").then(setOpts).catch(setError);
    load();
  }, [load]);
  const plan = opts?.plan?.[String(f.minutes)];

  async function create(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const p = await api("/api/movie-projects", {
        method: "POST",
        json: { ...f, minutes: Number(f.minutes) },
      });
      location.hash = `#/movies/${p.id}`;
    } catch (err) {
      toast(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1>
          <FiFilm className="inline-icon" aria-hidden="true" />{" "}
          {t("nav_movie_projects")}
        </h1>
        <p className="muted">{t("ms_intro")}</p>
      </header>
      <LipSync />
      <ErrorBox error={error} />
      <form className="card" onSubmit={create}>
        <h2>
          <FiPlus aria-hidden="true" /> {t("ms_new")}
        </h2>
        <Field label={t("ms_idea")}>
          <textarea
            rows={3}
            required
            minLength={5}
            maxLength={4000}
            value={f.idea}
            placeholder={t("ms_idea_ph")}
            onChange={(e) => set("idea")(e.target.value)}
          />
        </Field>
        <div className="grid-3">
          <Field label={t("ms_title")}>
            <input
              value={f.title}
              maxLength={200}
              onChange={(e) => set("title")(e.target.value)}
            />
          </Field>
          <Field label={t("ms_lang")}>
            <Select
              value={f.lang}
              onChange={set("lang")}
              options={(opts?.languages || []).map((l) => ({
                value: l.code,
                label: `${l.native} (${l.name})`,
              }))}
            />
          </Field>
          <Field label={t("ms_genre")}>
            <Select
              value={f.genre}
              onChange={set("genre")}
              options={(opts?.genres || []).map((g) => ({
                value: g,
                label: w(g) === g ? human(g) : w(g),
              }))}
            />
          </Field>
          <Field label={t("ms_style")}>
            <Select
              value={f.style}
              onChange={set("style")}
              options={(opts?.styles || []).map((g) => ({
                value: g,
                label: w(g) === g ? human(g) : w(g),
              }))}
            />
          </Field>
          <Field label={t("ms_audience")}>
            <input
              value={f.audience}
              maxLength={200}
              onChange={(e) => set("audience")(e.target.value)}
            />
          </Field>
          <Field
            label={t("ms_minutes")}
            hint={
              plan
                ? fill(t("ms_plan"), {
                    scenes: plan.scenes,
                    chapters: plan.chapters,
                    sec: Math.round(plan.scene_seconds),
                  })
                : ""
            }
          >
            <Select
              value={String(f.minutes)}
              onChange={(v) => set("minutes")(Number(v))}
              options={(opts?.durations || [3]).map((m) => ({
                value: String(m),
                label: `${m}`,
              }))}
            />
          </Field>
        </div>
        {f.minutes > 10 && <p className="muted">{t("ms_long_note")}</p>}
        <div className="row">
          <Toggle
            checked={f.narration}
            onChange={set("narration")}
            label={t("ms_narration")}
          />
          <Toggle
            checked={f.dialogue}
            onChange={set("dialogue")}
            label={t("ms_dialogue")}
          />
        </div>
        <button
          className="btn primary"
          disabled={busy || f.idea.trim().length < 5}
        >
          {t("ms_create")}
        </button>
      </form>
      <section className="card">
        <h2>{t("ms_projects")}</h2>
        {!list ? (
          <Spinner />
        ) : !list.length ? (
          <Empty>{t("ms_none")}</Empty>
        ) : (
          <table className="table">
            <tbody>
              {list.map((p) => (
                <tr key={p.id}>
                  <td>
                    <a href={`#/movies/${p.id}`} lang={p.lang}>
                      {p.title || p.idea.slice(0, 60)}
                    </a>
                  </td>
                  <td>
                    {human(p.genre)} · {p.minutes} min · {p.lang}
                  </td>
                  <td>
                    <span className="badge">{t(`ms_status_${p.status}`)}</span>
                  </td>
                  <td>
                    <small className="muted">{fmtDate(p.updated_at)}</small>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

function Project({ id }) {
  const { t } = useI18n();
  const toast = useToast();
  const [p, setP] = useState(null);
  const [mem, setMem] = useState(null);
  const [job, setJob] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(async () => {
    try {
      const d = await api(`/api/movie-projects/${id}`);
      setP(d);
      setMem((await api(`/api/movie-projects/${id}/memory`)).memory);
      const jid = d.versions?.find((v) => v.status === "generating")?.job_id;
      setJob(jid ? await api(`/api/jobs/${jid}`) : null);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [id]);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (!job) return undefined;
    const x = setInterval(load, 5000);
    return () => clearInterval(x);
  }, [job, load]);

  async function write() {
    try {
      await api(`/api/movie-projects/${id}/screenplay`, { method: "POST" });
      await load();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  async function resume(v, what = "resume") {
    try {
      await api(`/api/movie-projects/${id}/screenplays/${v}/${what}`, {
        method: "POST",
      });
      await load();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  const failed = p?.versions?.find(
    (v) =>
      v.status === "failed" &&
      v.version === Math.max(...p.versions.map((x) => x.version)),
  );

  if (!p)
    return (
      <div className="page">
        {error ? <ErrorBox error={error} /> : <Spinner />}
      </div>
    );
  const sp = p.screenplay;
  const ready = sp && sp.status === "ready";
  const d = sp?.data || {};
  return (
    <div className="page">
      <header className="page-head">
        <a href="#/movies">
          <FiArrowLeft aria-hidden="true" /> {t("ms_back")}
        </a>
        <h1 lang={p.lang}>{p.title || p.idea.slice(0, 80)}</h1>
        <p className="muted">
          {human(p.genre)} · {human(p.style)} · {p.minutes} min · {p.lang} ·{" "}
          <span className="badge">{t(`ms_status_${p.status}`)}</span>
        </p>
      </header>
      <ErrorBox error={error} />
      <section className="card">
        <p lang="en">{p.idea}</p>
        {job ? (
          <Progress
            value={job.progress}
            label={`${t("ms_writing")} ${job.message || ""}`}
          />
        ) : (
          <div className="row">
            <button className="btn primary" onClick={write}>
              <FiBookOpen aria-hidden="true" />{" "}
              {sp ? t("ms_rewrite") : t("ms_write")}
            </button>
            {failed && (
              <button className="btn" onClick={() => resume(failed.version)}>
                {fill(t("ms_resume"), { v: failed.version })}
              </button>
            )}
            {ready && p.lang !== "en" && (
              <button className="btn" onClick={() => resume(sp.version, "retranslate")}>
                {t("ms_retranslate")}
              </button>
            )}
          </div>
        )}
        {p.versions?.length > 0 && (
          <p className="muted">
            {t("ms_version")}:{" "}
            {p.versions.map((v) => `v${v.version} (${v.status})`).join(", ")}
          </p>
        )}
      </section>
      {ready && (
        <>
          <section className="card">
            <h2>{d.title}</h2>
            <p className="muted">
              {t("ms_version")} {sp.version} · {t("ms_source")}:{" "}
              {sp.source === "template" ? t("ms_template") : sp.source}
              {d.generation_seconds
                ? ` · ${fill(t("ms_time"), { s: Math.round(d.generation_seconds) })}`
                : ""}
            </p>
            {d.logline && (
              <p>
                <b>{t("ms_logline")}:</b> {d.logline}
              </p>
            )}
            {d.synopsis && (
              <p>
                <b>{t("ms_synopsis")}:</b> {d.synopsis}
              </p>
            )}
            {d.ending && (
              <p>
                <b>{t("ms_ending")}:</b> {d.ending}
              </p>
            )}
            {sp.notes?.length > 0 && (
              <>
                <h3>{t("ms_notes")}</h3>
                <ul>
                  {sp.notes.map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ul>
              </>
            )}
          </section>
          <Continuity issues={d.continuity || []} />
          <Memory mem={mem} />
          <Cast pid={id} />
          <StoryboardPanel pid={id} />
          <section className="card">
            <h2>
              {t("ms_scenes")} ({sp.scenes.length})
            </h2>
            {sp.scenes.map((sc) => (
              <Scene
                key={sc.seq}
                pid={id}
                version={sp.version}
                sc={sc}
                lang={p.lang}
                onSaved={load}
              />
            ))}
          </section>
        </>
      )}
    </div>
  );
}

function Continuity({ issues }) {
  const { t } = useI18n();
  return (
    <section className="card">
      <h2>{t("ms_continuity")}</h2>
      {!issues.length ? (
        <p>{t("ms_continuity_ok")}</p>
      ) : (
        <ul>
          {issues.map((i, k) => (
            <li key={k}>
              <span className={`badge ${i.severity !== "info" ? "warn" : ""}`}>
                {i.severity}
              </span>{" "}
              {i.scene ? `${fill(t("ms_scene"), { n: i.scene })}: ` : ""}
              {i.detail}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Cast({ pid }) {
  const { t } = useI18n();
  const toast = useToast();
  const [d, setD] = useState(null);
  const [job, setJob] = useState(null);
  const [stamp, setStamp] = useState(0);
  const [saved, setSaved] = useState([]); // VoxCPM2 voices from the Voice Library
  useEffect(() => {
    api("/api/voices/presets")
      .then((ps) => setSaved(ps.filter((p) => p.engine === "voxcpm")))
      .catch(() => {});
  }, []);
  const load = useCallback(
    () =>
      api(`/api/movie-projects/${pid}/characters`)
        .then(setD)
        .catch((e) => toast(String(e.message || e))),
    [pid, toast],
  );
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (!job) return undefined;
    const x = setInterval(async () => {
      const j = await api(`/api/jobs/${job.id}`);
      setJob(j);
      if (!["queued", "running"].includes(j.status)) {
        setJob(null);
        setStamp(Date.now());
        load();
      }
    }, 4000);
    return () => clearInterval(x);
  }, [job, load]);
  if (!d) return null;

  async function refs(ids, newSeed = false) {
    try {
      setJob(
        await api(`/api/movie-projects/${pid}/characters/references`, {
          method: "POST",
          json: { ids, new_seed: newSeed },
        }),
      );
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  async function saveVoice(c, voice) {
    try {
      await api(`/api/movie-characters/${c.id}`, {
        method: "PUT",
        json: { voice: { ...c.voice, ...voice } },
      });
      load();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  async function play(c) {
    try {
      const r = await fetch(`/api/movie-characters/${c.id}/voice-preview`, {
        method: "POST",
      });
      if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
      const url = URL.createObjectURL(await r.blob());
      const sound = new Audio(url);
      sound.onended = () => URL.revokeObjectURL(url);
      await sound.play();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  return (
    <section className="card">
      <h2>{t("ms_cast")}</h2>
      <p className="muted">{t("ms_cast_note")}</p>
      <p className="muted">{t("ms_ref_review")}</p>
      {job ? (
        <Progress value={job.progress} label={job.message || t("ms_refs")} />
      ) : (
        <button
          className="btn"
          onClick={() =>
            refs(
              d.characters
                .filter((c) => c.in_screenplay && c.kind === "character")
                .map((c) => c.id),
            )
          }
        >
          {t("ms_refs")}
        </button>
      )}
      <div className="grid-3">
        {d.characters.map((c) => (
          <div key={c.id} className="card">
            {c.reference?.image && (
              <img
                src={`/api/movie-characters/${c.id}/reference?t=${stamp}`}
                alt={c.name}
                style={{ width: "100%", borderRadius: 8 }}
              />
            )}
            <h3 lang="km">
              {c.name}{" "}
              {c.edited && <span className="badge">{t("ms_edited")}</span>}
            </h3>
            {!c.in_screenplay && <p className="muted">{t("ms_not_in_version")}</p>}
            {c.reference?.source && (
              <p className="muted">{c.reference.source}</p>
            )}
            {c.reference?.check?.status === "fail" && (
              <p className="warn">{t("ms_sheet_faults")}: {c.reference.check.faults.join("; ")}</p>
            )}
            {c.data.look && <p>{c.data.look}</p>}
            <p className="muted">
              {c.data.role}
              {c.data.voice_type ? ` · ${human(c.data.voice_type)}` : ""}
            </p>
            {saved.length > 0 && (
              <Field label={t("ms_saved_voice")} hint={c.voice.preset_id ? t("ms_saved_voice_hint") : ""}>
                <Select
                  value={c.voice.preset_id || ""}
                  onChange={(v) => saveVoice(c, { preset_id: v })}
                  options={[{ value: "", label: t("ms_saved_voice_none") }, ...saved.map((p) => ({ value: p.id, label: p.name }))]}
                />
              </Field>
            )}
            <Field label={t("ms_voice")}>
              <Select
                value={c.voice.voice_id || ""}
                onChange={(v) => saveVoice(c, { voice_id: v })}
                options={d.voices.map((v) => ({ value: v.id, label: v.label }))}
              />
            </Field>
            <div className="row">
              <Field label={t("ms_pitch")}>
                <input
                  type="number"
                  min={-40}
                  max={40}
                  defaultValue={c.voice.pitch || 0}
                  onBlur={(e) =>
                    saveVoice(c, { pitch: Number(e.target.value) })
                  }
                />
              </Field>
              <Field label={t("ms_rate")}>
                <input
                  type="number"
                  min={-50}
                  max={50}
                  defaultValue={c.voice.rate || 0}
                  onBlur={(e) => saveVoice(c, { rate: Number(e.target.value) })}
                />
              </Field>
            </div>
            <button className="btn" onClick={() => play(c)}>
              {t("ms_preview")}
            </button>
            {c.kind === "character" && !job && (
              <button className="btn" onClick={() => refs([c.id], Boolean(c.reference?.image))}>
                {t("ms_ref_one")}
              </button>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

const MOVES = ["ken_burns", "dolly", "zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "parallax", "none"];

/** Storyboard (one frame per scene) and cached scene rendering with a rough cut. */
function StoryboardPanel({ pid }) {
  const { t } = useI18n();
  const toast = useToast();
  const [sb, setSb] = useState(undefined);
  const [job, setJob] = useState(null);
  const [aspect, setAspect] = useState("9:16");
  const [quality, setQuality] = useState("preview");
  const [stamp, setStamp] = useState(0);
  const load = useCallback(async () => {
    try {
      const d = await api(`/api/movie-projects/${pid}/storyboards`);
      setSb(d.latest);
      if (d.latest?.job_id) {
        const j = await api(`/api/jobs/${d.latest.job_id}`);
        setJob(["queued", "running"].includes(j.status) ? j : null);
      }
    } catch (e) {
      toast(String(e.message || e));
    }
  }, [pid, toast]);
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (!job) return undefined;
    const x = setInterval(async () => {
      const j = await api(`/api/jobs/${job.id}`);
      setJob(j);
      if (!["queued", "running"].includes(j.status)) {
        setJob(null);
        if (j.status === "failed") toast(j.error || "failed");
        setStamp(Date.now());
        load();
      } else if (Date.now() - stamp > 15000) {
        setStamp(Date.now());
        const d = await api(`/api/movie-projects/${pid}/storyboards`);
        setSb(d.latest); // show frames and clips as they are finished
      }
    }, 4000);
    return () => clearInterval(x);
  }, [job, load, pid, stamp, toast]);
  if (sb === undefined) return null;

  async function post(path, json) {
    try {
      const r = await api(`/api/movie-projects/${pid}/${path}`, { method: "POST", json });
      setJob(r.job || (r.id ? r : null));
      load();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  async function setMove(f, move) {
    try {
      await api(`/api/movie-projects/${pid}/storyboards/${sb.version}/frames/${f.seq}`, { method: "PUT", json: { move } });
      load();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  const v = sb?.version;
  const cut = sb?.rough_cut?.[quality];
  const waiting = (sb?.frames || []).filter((f) => f.image && !f.approved).length;
  async function approve(seqs, approved = true) {
    try {
      await api(`/api/movie-projects/${pid}/storyboards/${v}/approve`, { method: "POST", json: { seqs, approved } });
      load();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  return (
    <section className="card">
      <h2>{t("ms_storyboard")}</h2>
      <p className="muted">{t("ms_sb_note")}</p>
      {job ? (
        <Progress value={job.progress} label={job.message || t("ms_working")} />
      ) : (
        <div className="row">
          <Select
            aria-label={t("ms_aspect")}
            value={aspect}
            onChange={setAspect}
            options={["9:16", "16:9", "1:1"]}
          />
          <button className="btn" onClick={() => post("storyboards", { aspect })}>
            {sb ? t("ms_sb_new") : t("ms_sb_make")}
          </button>
          {sb && (
            <>
              <Select
                aria-label={t("ms_quality")}
                value={quality}
                onChange={setQuality}
                options={[
                  { value: "preview", label: t("ms_q_preview") },
                  { value: "final", label: t("ms_q_final") },
                ]}
              />
              {waiting > 0 && (
                <button className="btn" onClick={() => approve(null)}>
                  {fill(t("ms_approve_all"), { n: waiting })}
                </button>
              )}
              <button
                className="btn primary"
                disabled={waiting > 0}
                onClick={() => post(`storyboards/${v}/render`, { quality })}
              >
                <FiFilm aria-hidden="true" /> {t("ms_render")}
              </button>
            </>
          )}
        </div>
      )}
      {waiting > 0 && <p className="muted">{t("ms_approve_note")}</p>}
      {sb && (
        <p className="muted">
          {t("ms_version")} {v} · {sb.settings?.aspect} · {t("ms_from_screenplay")} v{sb.screenplay_version}
        </p>
      )}
      {cut && (
        <div>
          <h3>{t("ms_rough_cut")}</h3>
          <video
            controls
            preload="metadata"
            src={`/api/movie-projects/${pid}/rough-cuts/${cut.file}?t=${cut.at}`}
            style={{ maxWidth: "100%", maxHeight: 480 }}
          />
          <p className="muted">
            {cut.label} · {Math.round(cut.duration)} s · {cut.size?.join("×")}
          </p>
          <SoundDirector pid={pid} version={v} quality={quality} busy={!!job} stamp={stamp} onRun={post} />
          <FinishMovie
            pid={pid}
            version={v}
            quality={quality}
            movie={sb?.movie?.[quality]}
            busy={!!job}
            onStart={(json) => post(`storyboards/${v}/assemble`, json)}
            onQc={(json) => post(`storyboards/${v}/qc`, json)}
            onPromo={(json) => post(`storyboards/${v}/promo`, json)}
          />
        </div>
      )}
      {sb?.notes?.length > 0 && (
        <ul className="muted">
          {sb.notes.map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      )}
      {sb && (
        <div className="grid-3">
          {sb.frames.map((f) => {
            const clip = f.render?.[quality];
            return (
              <div key={f.seq} className="card">
                <h3>
                  {fill(t("ms_scene"), { n: f.seq })} {f.title && `· ${f.title}`}
                </h3>
                {clip ? (
                  <video
                    controls
                    preload="none"
                    poster={f.image ? `/api/movie-projects/${pid}/frames/${f.image}` : undefined}
                    src={`/api/movie-projects/${pid}/scene-clips/${clip.file}`}
                    style={{ width: "100%", borderRadius: 8 }}
                  />
                ) : (
                  f.image && (
                    <img
                      src={`/api/movie-projects/${pid}/frames/${f.image}`}
                      alt={f.title || `scene ${f.seq}`}
                      style={{ width: "100%", borderRadius: 8 }}
                    />
                  )
                )}
                <p className="muted">
                  {f.image_source || t("ms_no_image")}
                  {clip && ` · ${clip.duration} s${clip.cached ? ` · ${t("ms_cached")}` : ""}`}
                </p>
                <p className="muted" lang="en">
                  {f.shot} · {f.characters?.join(", ")}
                </p>
                <Field label={t("ms_move")}>
                  <Select value={f.move} onChange={(m) => setMove(f, m)} options={MOVES} disabled={!!job} />
                </Field>
                {f.image && (
                  <p>
                    <span className="badge">{f.approved ? t("ms_approved") : t("ms_not_approved")}</span>
                  </p>
                )}
                {!job && (
                  <div className="row">
                    {f.image && (
                      <button className="btn" onClick={() => approve([f.seq], !f.approved)}>
                        {f.approved ? t("ms_unapprove") : t("ms_approve")}
                      </button>
                    )}
                    <button className="btn" onClick={() => post(`storyboards/${v}/draw`, { seqs: [f.seq], new_seed: !!f.image })}>
                      {t("ms_new_frame")}
                    </button>
                    <button
                      className="btn"
                      disabled={!f.approved}
                      onClick={() => post(`storyboards/${v}/render`, { quality, seqs: [f.seq] })}
                    >
                      {t("ms_render_one")}
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

function FinishMovie({ pid, version, quality, movie, busy, onStart, onQc, onPromo }) {
  const { t } = useI18n();
  const [tracks, setTracks] = useState([]);
  const [own, setOwn] = useState([]);
  const [o, setO] = useState({
    music: "auto",
    music_volume: 0.22,
    ducking: true,
    ambience: true,
    ambience_volume: 0.6,
    titles: true,
    credits: true,
    sound: "beds",
  });
  useEffect(() => {
    api("/api/music").then(setTracks).catch(() => setTracks([]));
    api("/api/assets?kind=audio").then(setOwn).catch(() => setOwn([]));
  }, []);
  const set = (k) => (val) => setO((x) => ({ ...x, [k]: val }));
  const base = `/api/movie-projects/${pid}/movie-files/`;
  const musicOptions = [
    { value: "auto", label: t("ms_music_auto") },
    { value: "none", label: t("ms_music_none") },
    ...tracks.map((m) => ({ value: m.id, label: `${m.name} (${m.license})` })),
    ...own
      .filter((a) => !String(a.origin || "").startsWith("builtin:"))
      .map((a) => ({
        value: a.id,
        label: `${a.original_name} · ${fmtDate(a.created_at)} — ${a.license || t("ms_no_licence")}`,
      })),
  ];
  return (
    <div className="card" style={{ marginTop: 12 }}>
      <h3>{t("ms_finish")}</h3>
      <p className="muted">{t("ms_finish_note")}</p>
      <div className="row" style={{ flexWrap: "wrap", gap: 12 }}>
        <Field label={t("ms_sound_mode")}>
          <Select
            value={o.sound}
            onChange={set("sound")}
            options={[
              { value: "beds", label: t("ms_sound_beds") },
              { value: "director", label: t("ms_sound_director") },
            ]}
          />
        </Field>
        <Field label={t("ms_music")}>
          <Select value={o.music} onChange={set("music")} options={musicOptions} disabled={o.sound === "director"} />
        </Field>
        <Field label={`${t("ms_music_volume")} ${Math.round(o.music_volume * 100)}%`}>
          <input
            type="range"
            min="0"
            max="0.6"
            step="0.02"
            value={o.music_volume}
            disabled={o.music === "none"}
            onChange={(e) => set("music_volume")(Number(e.target.value))}
          />
        </Field>
        <Field label={`${t("ms_ambience_volume")} ${Math.round(o.ambience_volume * 100)}%`}>
          <input
            type="range"
            min="0"
            max="1.5"
            step="0.05"
            value={o.ambience_volume}
            disabled={!o.ambience}
            onChange={(e) => set("ambience_volume")(Number(e.target.value))}
          />
        </Field>
      </div>
      <div className="row" style={{ flexWrap: "wrap", gap: 12 }}>
        <Toggle checked={o.ducking} onChange={set("ducking")} label={t("ms_ducking")} />
        <Toggle checked={o.ambience} onChange={set("ambience")} label={t("ms_ambience")} />
        <Toggle checked={o.titles} onChange={set("titles")} label={t("ms_titles")} />
        <Toggle checked={o.credits} onChange={set("credits")} label={t("ms_credits")} />
        <button className="btn primary" disabled={busy} onClick={() => onStart({ ...o, quality })}>
          <FiFilm aria-hidden="true" /> {movie ? t("ms_finish_again") : t("ms_finish_make")}
        </button>
      </div>
      {movie && (
        <div style={{ marginTop: 12 }}>
          <video
            controls
            preload="metadata"
            src={`${base}${movie.file}?t=${movie.at}`}
            style={{ maxWidth: "100%", maxHeight: 480 }}
          >
            {Object.entries(movie.subtitles || {}).map(([lang, f]) => (
              <track
                key={lang}
                kind="subtitles"
                srcLang={lang}
                label={lang === "km" ? "ខ្មែរ" : "English"}
                src={`${base}${f.replace(/\.srt$/, ".vtt")}`}
              />
            ))}
          </video>
          <p className="muted">
            {movie.label} · {Math.round(movie.duration)} s · {movie.size?.join("×")}
            {movie.lufs != null && ` · ${movie.lufs.toFixed(1)} LUFS`}
            {movie.music && ` · ${t("ms_music")}: ${movie.music}`}
          </p>
          <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
            <a className="btn" href={`${base}${movie.file}`} download>
              {t("ms_download_movie")}
            </a>
            <button className="btn" disabled={busy} onClick={() => onQc({ quality, repair: true })}>
              {t("ms_qc_run")}
            </button>
            {Object.entries(movie.subtitles || {}).map(([lang, f]) => (
              <span key={lang} className="row" style={{ gap: 8 }}>
                <a className="btn" href={`${base}${f}`} download>
                  SRT ({lang})
                </a>
                <a className="btn" href={`${base}${f.replace(/\.srt$/, ".vtt")}`} download>
                  VTT ({lang})
                </a>
              </span>
            ))}
          </div>
          {movie.qc && <MovieQc qc={movie.qc} />}
          <Promo movie={movie} base={base} quality={quality} busy={busy} onPromo={onPromo} />
          <Reviews pid={pid} version={version} quality={quality} movie={movie} />
        </div>
      )}
    </div>
  );
}

const QC_ICON = { pass: "✓", warn: "!", fail: "✗" };

/** Result of the movie QC job: every check with its status, the repairs made and what the owner must do. */
function MovieQc({ qc }) {
  const { t } = useI18n();
  return (
    <div style={{ marginTop: 12 }} aria-live="polite">
      <h4>
        {t("ms_qc")}: <span className={`chip ${qc.status === "pass" ? "done" : qc.status === "warn" ? "queued" : "failed"}`}>
          {t(`ms_qc_${qc.status}`)}
        </span>{" "}
        <small className="muted">{fmtDate(qc.at)}</small>
      </h4>
      <ul className="qc-list">
        {qc.checks.map((c) => (
          <li key={c.id}>
            <b aria-label={t(`ms_qc_${c.status}`)}>{QC_ICON[c.status]}</b> {c.label}
            {c.scene ? ` (${t("ms_scene").replace("{n}", c.scene)})` : ""}: <span className="muted">{c.detail}</span>
            {c.status !== "pass" && c.owner && <div className="warn small">{c.owner}</div>}
          </li>
        ))}
      </ul>
      {!!qc.repairs?.length && (
        <>
          <b>{t("ms_qc_repairs")}</b>
          <ul>
            {qc.repairs.map((r, i) => (
              <li key={i}>{r.detail}</li>
            ))}
          </ul>
          {qc.before && (
            <p className="muted small">
              {t("ms_qc_before")}: {t(`ms_qc_${qc.before.status}`)}
            </p>
          )}
        </>
      )}
    </div>
  );
}

/** Trailer, posters and reels cut from the finished movie (A14). Needs a passed quality check; never publishes. */
function Promo({ movie, base, quality, busy, onPromo }) {
  const { t } = useI18n();
  const [o, setO] = useState({ trailer_seconds: 30, reels: 3, posters: true });
  const set = (k) => (val) => setO((x) => ({ ...x, [k]: val }));
  const pr = movie.promo;
  const ready = movie.qc && movie.qc.status !== "fail";
  const nothing = !o.trailer_seconds && !o.reels && !o.posters;
  const clip = (x, label) => (
    <figure key={x.file} style={{ margin: 0 }}>
      <video controls preload="metadata" src={`${base}${x.file}?t=${pr.at}`} style={{ maxWidth: 220, maxHeight: 390 }}>
        {x.subtitles?.en && (
          <track kind="subtitles" srcLang="en" label="English" src={`${base}${x.subtitles.en.replace(/\.srt$/, ".vtt")}`} />
        )}
      </video>
      <figcaption className="small">
        {label} · {Math.round(x.duration)} s{x.lufs != null && ` · ${x.lufs.toFixed(1)} LUFS`} ·{" "}
        <a href={`${base}${x.file}`} download>
          {t("ms_promo_download")}
        </a>
      </figcaption>
    </figure>
  );
  return (
    <div style={{ marginTop: 16 }}>
      <h4>{t("ms_promo")}</h4>
      <p className="muted small">{ready ? t("ms_promo_note") : t("ms_promo_needs_qc")}</p>
      <div className="row" style={{ flexWrap: "wrap", gap: 12, alignItems: "end" }}>
        <Field label={t("ms_promo_trailer")}>
          <Select
            value={String(o.trailer_seconds)}
            onChange={(val) => set("trailer_seconds")(Number(val))}
            options={[
              { value: "0", label: t("ms_promo_none") },
              ...[15, 30, 45, 60].map((n) => ({ value: String(n), label: `${n} s` })),
            ]}
          />
        </Field>
        <Field label={t("ms_promo_reels")}>
          <Select
            value={String(o.reels)}
            onChange={(val) => set("reels")(Number(val))}
            options={["0", "1", "2", "3"]}
          />
        </Field>
        <Toggle checked={o.posters} onChange={set("posters")} label={t("ms_promo_posters")} />
        <button className="btn" disabled={busy || !ready || nothing} onClick={() => onPromo({ ...o, quality })}>
          {pr ? t("ms_promo_again") : t("ms_promo_make")}
        </button>
      </div>
      {pr && (
        <div style={{ marginTop: 12 }}>
          <p className="muted small">
            {pr.label}
            {pr.music && ` · ${t("ms_music")}: ${pr.music}`}
          </p>
          <div className="row" style={{ flexWrap: "wrap", gap: 12, alignItems: "start" }}>
            {pr.trailer && clip(pr.trailer, t("ms_promo_trailer"))}
            {(pr.reels || []).map((r, i) => clip(r, `${t("ms_promo_reel")} ${i + 1} (${t("ms_scene").replace("{n}", r.scene)})`))}
            {(pr.posters || []).map((p) => (
              <figure key={p.file} style={{ margin: 0 }}>
                <a href={`${base}${p.file}`} target="_blank" rel="noreferrer">
                  <img
                    src={`${base}${p.file}?t=${pr.at}`}
                    alt={`${t("ms_promo_poster")} ${p.size.join("×")}`}
                    style={{ maxWidth: 220, maxHeight: 390 }}
                  />
                </a>
                <figcaption className="small">
                  {t("ms_promo_poster")} {p.size.join("×")}
                </figcaption>
              </figure>
            ))}
          </div>
          {pr.notes?.length > 0 && (
            <ul className="muted small">
              {pr.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

const REVIEW_CHIP = { waiting: "queued", approved: "done", rejected: "failed", withdrawn: "failed" };

/** The owner's review of each piece (A14 part 2): bound to the exact file, withdrawn by any change; never publishes. */
function Reviews({ pid, version, quality, movie }) {
  const { t } = useI18n();
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const url = `/api/movie-projects/${pid}/storyboards/${version}/reviews`;
  const load = useCallback(() => {
    api(`${url}?quality=${quality}`)
      .then(setData)
      .catch((e) => setErr(e.message));
  }, [url, quality]);
  useEffect(load, [load, movie.at, movie.promo?.at, movie.qc?.at]);
  const act = (p) =>
    p
      .then((r) => {
        setErr("");
        if (r && r.sent != null) setNote(r.telegram ? t("ms_rev_sent_tg") : t("ms_rev_sent_web"));
        load();
      })
      .catch((e) => setErr(e.message));
  const decide = (r, approve) => act(api(`/api/movie-reviews/${r.id}/decision`, { method: "POST", json: { approve } }));
  if (!data || !data.pieces.length) return null;
  const ready = data.qc && data.qc !== "fail";
  const open = data.pieces.some((x) => x.review?.status !== "approved");
  return (
    <div style={{ marginTop: 16 }}>
      <h4>{t("ms_rev")}</h4>
      <p className="muted small">{ready ? t("ms_rev_note") : t("ms_promo_needs_qc")}</p>
      <ul className="qc-list">
        {data.pieces.map((x) => {
          const r = x.review;
          return (
            <li key={x.piece}>
              <b>{x.label}</b> <span className="muted small">{x.file}</span>{" "}
              <span className={`chip ${REVIEW_CHIP[r?.status] || ""}`}>{r ? t(`ms_rev_${r.status}`) : t("ms_rev_none")}</span>
              {r?.decided_by && <small className="muted"> · {r.decided_by}</small>}
              {r?.reason && <small className="muted"> · {r.reason}</small>}
              {r?.status === "waiting" && (
                <span className="row" style={{ display: "inline-flex", gap: 6, marginLeft: 8 }}>
                  {data.channel === "TELEGRAM_ONLY" ? (
                    <small className="muted">{t("ms_rev_on_tg")}</small>
                  ) : (
                    <button className="btn" onClick={() => decide(r, true)}>
                      {t("ms_rev_approve")}
                    </button>
                  )}
                  <button className="btn" onClick={() => decide(r, false)}>
                    {t("ms_rev_reject")}
                  </button>
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <button className="btn" disabled={!ready || !open} onClick={() => act(api(url, { method: "POST", json: { quality } }))}>
        {t("ms_rev_send")}
      </button>
      {note && (
        <p className="muted small" aria-live="polite">
          {note}
        </p>
      )}
      {err && (
        <p className="error small" role="alert">
          {err}
        </p>
      )}
    </div>
  );
}

function Memory({ mem }) {
  const { t } = useI18n();
  if (!mem) return null;
  const open = (mem.conflict || []).filter((c) => !c.resolved);
  return (
    <section className="card">
      <h2>{t("ms_memory")}</h2>
      <h3>{t("ms_characters")}</h3>
      <ul>
        {(mem.character || []).map((c) => (
          <li key={c.key}>
            <b>{c.name}</b> — {c.role}
            {c.age ? `, ${c.age}` : ""}. {c.look}{" "}
            <span className="muted">
              {c.personality}
              {c.voice ? ` · voice: ${c.voice}` : ""}
            </span>
          </li>
        ))}
      </ul>
      {(mem.location || []).length > 0 && (
        <p>
          <b>{t("ms_places")}:</b> {mem.location.map((l) => l.name).join(", ")}
        </p>
      )}
      {open.length > 0 && (
        <p>
          <b>{t("ms_conflicts")}:</b> {open.map((c) => c.text).join(" · ")}
        </p>
      )}
      <p className="muted">
        {t("ms_events")}: {(mem.event || []).length}
      </p>
    </section>
  );
}

const SCENE_FIELDS = ["characters", "location", "visual", "camera", "lighting", "duration_s"];

const sceneField = (sc, k) =>
  k === "characters" ? (sc.characters || []).join(", ") : String(sc[k] ?? "");

/** Only what the owner changed is sent, so an untouched field keeps its exact value. */
function sceneChanges(plan, sc) {
  const out = {};
  for (const k of SCENE_FIELDS) {
    if (plan[k] === sceneField(sc, k)) continue;
    if (k === "characters") out[k] = plan[k].split(",").map((n) => n.trim()).filter(Boolean);
    else if (k === "duration_s") out[k] = Number(plan[k]) || undefined;
    else out[k] = plan[k];
  }
  return out;
}

function Scene({ pid, version, sc, lang, onSaved }) {
  const { t } = useI18n();
  const toast = useToast();
  const [edit, setEdit] = useState(false);
  const [narr, setNarr] = useState(sc.narration || "");
  const [plan, setPlan] = useState(() => Object.fromEntries(SCENE_FIELDS.map((k) => [k, sceneField(sc, k)])));
  const [dia, setDia] = useState(
    (sc.dialogue || []).map((x) => `${x.character}: ${x.line}`).join("\n"),
  );
  async function save() {
    const dialogue = dia
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean)
      .map((l) => {
        const i = l.indexOf(":");
        return i > 0
          ? { character: l.slice(0, i).trim(), line: l.slice(i + 1).trim() }
          : { character: "", line: l };
      });
    try {
      await api(
        `/api/movie-projects/${pid}/screenplays/${version}/scenes/${sc.seq}`,
        { method: "PUT", json: { narration: narr, dialogue, ...sceneChanges(plan, sc) } },
      );
      setEdit(false);
      onSaved();
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  return (
    <article
      className="scene-card"
      style={{
        borderTop: "1px solid var(--border, #ddd)",
        padding: "0.75rem 0",
      }}
    >
      <h3>
        {fill(t("ms_scene"), { n: sc.seq })} ·{" "}
        {fill(t("ms_act"), { n: sc.act })} ·{" "}
        {fill(t("ms_chapter"), { n: sc.chapter })} — {sc.title}
        {sc.edited && <span className="badge"> {t("ms_edited")}</span>}
      </h3>
      <p className="muted">
        {[
          sc.location,
          (sc.characters || []).join(", "),
          sc.shot,
          sc.camera,
          sc.mood,
          sc.duration_s && `${sc.duration_s}s`,
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {!edit ? (
        <>
          {sc.narration && (
            <p lang={lang}>
              <b>{t("ms_narr")}:</b> {sc.narration}
            </p>
          )}
          {sc.narration_en && (
            <p className="muted" lang="en">
              <small>
                {t("ms_english")}: {sc.narration_en}
              </small>
            </p>
          )}
          {(sc.dialogue || []).map((x, i) => (
            <p key={i} lang={lang}>
              <b>{x.character}</b>
              {x.emotion ? ` (${x.emotion})` : ""}: {x.line}
              {x.line_en && (
                <small className="muted" lang="en">
                  {" "}
                  — {x.line_en}
                </small>
              )}
            </p>
          ))}
          <p className="muted">
            <small>{sc.visual}</small>
          </p>
          <button className="btn" onClick={() => setEdit(true)}>
            <FiEdit3 aria-hidden="true" /> {t("ms_edit")}
          </button>
        </>
      ) : (
        <>
          <Field label={t("ms_narr")}>
            <textarea
              rows={3}
              lang={lang}
              value={narr}
              onChange={(e) => setNarr(e.target.value)}
            />
          </Field>
          <Field label={t("ms_dialogue")} hint={t("ms_dialogue_hint")}>
            <textarea
              rows={4}
              lang={lang}
              value={dia}
              onChange={(e) => setDia(e.target.value)}
            />
          </Field>
          {SCENE_FIELDS.map((k) => (
            <Field key={k} label={t(`ms_f_${k}`)} hint={k === "characters" || k === "visual" ? t(`ms_f_${k}_hint`) : undefined}>
              {k === "visual" ? (
                <textarea rows={3} lang="en" value={plan[k]} onChange={(e) => setPlan({ ...plan, [k]: e.target.value })} />
              ) : (
                <input type={k === "duration_s" ? "number" : "text"} min={k === "duration_s" ? 2 : undefined} max={k === "duration_s" ? 600 : undefined}
                  value={plan[k]} onChange={(e) => setPlan({ ...plan, [k]: e.target.value })} />
              )}
            </Field>
          ))}
          <button className="btn primary" onClick={save}>
            <FiSave aria-hidden="true" /> {t("ms_save")}
          </button>{" "}
          <button className="btn" onClick={() => setEdit(false)}>
            {t("cancel")}
          </button>
        </>
      )}
    </article>
  );
}
