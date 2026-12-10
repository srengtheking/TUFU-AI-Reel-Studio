import { FiActivity, FiArrowLeft, FiCalendar, FiCheckCircle, FiCpu, FiFilm, FiHardDrive, FiSearch } from "react-icons/fi";
import ModeCards from "../components/ModeCards.jsx";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate, isActive } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import { JobActions, JobPanel } from "../components/JobPanel.jsx";
import {
  Empty,
  ErrorBox,
  Progress,
  Select,
  Spinner,
  StatusChip,
} from "../components/ui.jsx";

/** Poll the job list; faster while something is rendering. */
export function useJobs(params = "") {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(
    () =>
      api(`/api/jobs?limit=100${params}`)
        .then((d) => {
          setData(d);
          setError(null);
          return d;
        })
        .catch((e) => {
          setError(e);
          return null;
        }),
    [params],
  );
  useEffect(() => {
    let timer;
    let stop = false;
    const tick = async () => {
      const d = await load();
      if (stop) return;
      timer = setTimeout(tick, d && d.items.some(isActive) ? 1500 : 6000);
    };
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [load]);
  return { data, error, reload: load };
}

export function openInEditor(job) {
  let p = job.params || {};
  if (job.kind === "auto" && job.result?.storyboard) {
    // a one-click reel opens as an editable text-mode storyboard with the settings it used
    p = {
      mode: "text",
      storyboard: job.result.storyboard,
      options: job.result.options,
      title: job.title,
      scheduled_for: p.scheduled_for,
    };
  }
  if ((job.kind === "story" || job.kind === "auto") && p.storyboard) {
    const mode = p.mode === "image" ? "image" : "text";
    localStorage.setItem(
      `tufu.draft.${mode}`,
      JSON.stringify({
        lang: p.storyboard.lang,
        storyboard: p.storyboard,
        options: p.options,
        title: p.title || job.title,
        seconds: 30,
        topic: "",
        provider: "manual",
        images: [],
        scheduled_for: p.scheduled_for || "",
      }),
    );
    location.hash = `#/create/${mode}`;
  } else if (job.kind === "long") {
    localStorage.setItem(
      "tufu.draft.long",
      JSON.stringify({
        video_asset_id: p.video_asset_id,
        clips: p.clips,
        transcript: p.transcript,
        crop: p.crop,
        split_seconds: p.split_seconds,
        options: p.options,
        lang: p.lang,
        title: p.title || job.title,
      }),
    );
    location.hash = "#/create/long";
  }
}

export function ProjectRow({ job, selected, onSelect, onChange }) {
  const { t } = useI18n();
  const thumb = job.status === "done" && job.outputs[0];
  return (
    <div className={`project-row ${selected ? "selected" : ""}`}>
      {onSelect && (
        <input
          type="checkbox"
          checked={!!selected}
          disabled={job.status !== "done"}
          onChange={() => onSelect(job.id)}
          aria-label={`select ${job.title}`}
        />
      )}
      <a href={`#/projects/${job.id}`} className="project-thumb" aria-label={job.title || t("job")}>
        {thumb ? (
          <video src={`${thumb}#t=0.5`} preload="metadata" muted />
        ) : job.kind === "analyze" ? (
          <FiSearch aria-hidden="true" />
        ) : (
          <FiFilm aria-hidden="true" />
        )}
      </a>
      <div className="project-info">
        <a href={`#/projects/${job.id}`}>
          <strong>{job.title || `${job.kind} ${job.id.slice(0, 8)}`}</strong>
        </a>
        <small className="muted">
          {t(`mode_${job.mode}`) !== `mode_${job.mode}`
            ? t(`mode_${job.mode}`)
            : job.kind}{" "}
          · {fmtDate(job.created_at)}
          {job.scheduled_for && (
            <span className="project-date"> · <FiCalendar aria-hidden="true" /> {job.scheduled_for}</span>
          )}
        </small>
        {isActive(job) ? (
          <>
            <Progress value={job.progress} />
            <small className="muted">{job.message}</small>
          </>
        ) : job.status === "failed" ? (
          <small className="danger-text">{job.message}</small>
        ) : null}
      </div>
      <StatusChip status={job.status} />
      <JobActions job={job} onChange={onChange} onOpenEditor={openInEditor} />
    </div>
  );
}

export function Projects({ id }) {
  const { t } = useI18n();
  const [status, setStatus] = useState("");
  const { data, error, reload } = useJobs(status ? `&status=${status}` : "");
  const [sel, setSel] = useState([]);
  if (id)
    return (
      <div className="page">
        <a href="#/projects"><FiArrowLeft className="inline-icon" aria-hidden="true" /> {t("nav_projects")}</a>
        <JobPanel id={id} onOpenEditor={openInEditor} />
      </div>
    );
  const items = data?.items || [];
  return (
    <div className="page">
      <header className="page-head row between wrap">
        <h1>{t("nav_projects")}</h1>
        <div className="row gap wrap">
          <Select
            value={status}
            onChange={setStatus}
            aria-label={t("status")}
            options={[
              { value: "", label: t("filter_all") },
              ...["queued", "running", "done", "failed", "cancelled"].map(
                (s) => ({ value: s, label: t(s) }),
              ),
            ]}
          />
          <button
            className="ghost"
            onClick={() =>
              setSel(items.filter((j) => j.status === "done").map((j) => j.id))
            }
          >
            {t("select_all")}
          </button>
          <a
            className={`button ${sel.length ? "" : "disabled"}`}
            href={
              sel.length ? `/api/download.zip?ids=${sel.join(",")}` : undefined
            }
            aria-disabled={!sel.length}
          >
            {t("download_zip")} ({sel.length})
          </a>
        </div>
      </header>
      <ErrorBox error={error} />
      {!data ? (
        <Spinner />
      ) : items.length === 0 ? (
        <Empty
          action={
            <a className="button" href="#/create">
              {t("nav_create")}
            </a>
          }
        >
          {t("no_projects")}
        </Empty>
      ) : (
        <div className="project-list">
          {items.map((j) => (
            <ProjectRow
              key={j.id}
              job={j}
              selected={sel.includes(j.id)}
              onSelect={(x) =>
                setSel((s) =>
                  s.includes(x) ? s.filter((y) => y !== x) : [...s, x],
                )
              }
              onChange={() => reload()}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export function Dashboard() {
  const { t } = useI18n();
  const { data, reload } = useJobs();
  const [health, setHealth] = useState(null);
  useEffect(() => {
    api("/api/health")
      .then(setHealth)
      .catch(() => {});
  }, []);
  const items = data?.items || [];
  const active = items.filter(isActive);
  const done = items.filter((j) => j.status === "done").length;
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("app")}</h1>
        <p className="muted">{t("tagline")}</p>
      </header>
      <ModeCards />
      <div className="stats">
        <div className="stat">
          <span><FiActivity aria-hidden="true" /> {t("active_jobs")}</span>
          <strong>{active.length}</strong>
        </div>
        <div className="stat">
          <span><FiCheckCircle aria-hidden="true" /> {t("stats_done")}</span>
          <strong>{done}</strong>
        </div>
        <div className="stat">
          <span><FiCpu aria-hidden="true" /> {t("worker")}</span>
          <strong>{health ? t(health.worker.alive ? "ok" : "offline") : "…"}</strong>
        </div>
        <div className="stat">
          <span><FiHardDrive aria-hidden="true" /> {t("free_disk")}</span>
          <strong>{health ? `${health.disk.free_gb} GB` : "…"}</strong>
        </div>
      </div>
      <section className="card">
        <h2>{t("recent")}</h2>
        {!data ? (
          <Spinner />
        ) : items.length === 0 ? (
          <Empty>{t("no_projects")}</Empty>
        ) : (
          <div className="project-list">
            {items.slice(0, 6).map((j) => (
              <ProjectRow key={j.id} job={j} onChange={() => reload()} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
