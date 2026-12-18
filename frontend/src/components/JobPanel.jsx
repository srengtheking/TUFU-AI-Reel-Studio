import { FiCheck } from "react-icons/fi";
import { useContext, useEffect, useState } from "react";
import { Account } from "../shell/Login.jsx";
import { api, fmtDate, isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ErrorBox, Progress, StatusChip, useToast } from "./ui.jsx";
import { ask } from "../lib/confirm.jsx";

/** Poll a job until it finishes. Survives page reloads because the id lives in the URL/history. */
export function useJob(id, interval = 1500) {
  const [seen, setJob] = useState(null);
  const [error, setError] = useState(null);
  const job = id && seen?.id === id ? seen : null; // never the job of an earlier id
  const active = !!isActive(job); // a retried job becomes active again: poll again
  useEffect(() => setError(null), [id]);
  useEffect(() => {
    if (!id) return undefined;
    let stop = false;
    let timer;
    const tick = async () => {
      try {
        const j = await api(`/api/jobs/${id}`);
        if (stop) return;
        setJob(j);
        setError(null);
        if (isActive(j)) timer = setTimeout(tick, interval);
      } catch (e) {
        if (stop) return;
        setError(e);
        if (e.status !== 404) timer = setTimeout(tick, interval * 3);
      }
    };
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [id, interval, active]);
  return { job, setJob, error };
}

export function JobActions({ job, onChange, onOpenEditor }) {
  const {user} = useContext(Account);
  const owner = user.role === "super_admin";
  const { t } = useI18n();
  const toast = useToast();
  const act = async (path, method = "POST") => {
    try {
      const j = await api(`/api/jobs/${job.id}${path}`, { method });
      onChange && onChange(j);
    } catch (e) {
      toast(e.message, "error");
    }
  };
  if (user.role === "viewer") return null;
  return (
    <div className="row wrap gap">
      {owner && job.status === "queued" && !job.paused && (
        <button className="ghost" onClick={() => act("/pause")}>{t("pause")}</button>
      )}
      {owner && job.paused && <button onClick={() => act("/resume")}>{t("resume")}</button>}
      {user.role !== "creator" && isActive(job) && (
        <button className="danger" onClick={() => act("/cancel")}>
          {t("cancel")}
        </button>
      )}
      {owner && (job.status === "failed" || job.status === "cancelled") &&
        job.kind !== "legacy" && (
          <button onClick={() => act("/retry")}>{t("retry")}</button>
        )}
      {job.status === "done" && (
        <a className="button" href={`/api/jobs/${job.id}/download.zip`}>
          {t("download_zip")}
        </a>
      )}
      {job.status === "done" && job.kind !== "anime_dub" && (job.files || []).some((f) => f.endsWith(".mp4")) && (
        <a className="button ghost" href={`#/publisher/new/${job.id}`}>
          {t("prepare_publish")}
        </a>
      )}
      {user.role !== "creator" && job.status === "done" &&
        (job.kind === "story" || job.kind === "long" || job.kind === "auto") && (
          <button
            className="ghost"
            onClick={async () => {
              try {
                const j = await api(`/api/jobs/${job.id}/duplicate`, {
                  method: "POST",
                });
                toast(`${t("queued")}: ${j.title || j.id.slice(0, 8)}`);
                location.hash = `#/projects/${j.id}`;
              } catch (e) {
                toast(e.message, "error");
              }
            }}
          >
            {t("duplicate")}
          </button>
        )}
      {onOpenEditor &&
        (job.kind === "story" ||
          job.kind === "long" ||
          (job.kind === "auto" && job.result?.storyboard)) && (
        <button className="ghost" onClick={() => onOpenEditor(job)}>
          {t("open_editor")}
        </button>
      )}
      {owner && !isActive(job) && (
        <button
          className="ghost danger-text"
          onClick={async () => {
            if (!(await ask(t("confirm_delete"), { danger: true }))) return;
            try {
              await api(`/api/jobs/${job.id}`, { method: "DELETE" });
              toast(t("delete"));
              onChange && onChange(null);
            } catch (e) {
              toast(e.message, "error");
            }
          }}
        >
          {t("delete")}
        </button>
      )}
    </div>
  );
}

export function JobPanel({ id, onOpenEditor }) {
  const { t } = useI18n();
  const { job, setJob, error } = useJob(id);
  if (error && !job) return <ErrorBox error={error} />;
  if (!job) return <div className="card">{t("loading")}</div>;
  const videos = Object.entries(job.downloads || {}).filter(([n]) =>
    n.endsWith(".mp4"),
  );
  const others = Object.entries(job.downloads || {}).filter(
    ([n]) => !n.endsWith(".mp4"),
  );
  const verify = job.result?.verify;
  const clips = job.result?.clips || [];
  return (
    <section className="card job-panel" aria-live="polite">
      <header className="row between wrap">
        <div>
          <h2>{job.title || `${t("job")} ${job.id.slice(0, 8)}`}</h2>
          <small className="muted">
            {t(`k_${job.kind}`)} · {fmtDate(job.created_at)}
          </small>
        </div>
        <StatusChip status={job.status} />
      </header>
      {isActive(job) && (
        <>
          <Progress value={job.progress} label={t("progress")} />
          <p className="muted">
            {job.progress}% · {job.message}
          </p>
        </>
      )}
      {job.status === "failed" && (
        <div className="error-box" role="alert">
          <strong>{t("error")}:</strong> {job.message}
          <details>
            <summary>{t("details")}</summary>
            <pre>{job.error}</pre>
          </details>
        </div>
      )}
      {job.status === "cancelled" && <p className="muted">{t("cancelled")}</p>}
      {videos.length > 0 && (
        <div className="video-grid">
          {videos.map(([name, url]) => {
            const clip = clips.find((c) => c.name === name);
            return (
              <figure key={name} className="video-card">
                <video controls preload="metadata" src={url} playsInline />
                <figcaption>
                  <strong>{clip?.title || name}</strong>
                  {clip && (
                    <small className="muted">
                      {" "}
                      {clip.start.toFixed(1)}s → {clip.end.toFixed(1)}s ·{" "}
                      {clip.crop}
                    </small>
                  )}
                  <a className="button small" href={url} download>
                    {t("download")} MP4
                  </a>
                </figcaption>
              </figure>
            );
          })}
        </div>
      )}
      {others.length > 0 && (
        <p className="row wrap gap">
          {others.map(([name, url]) => (
            <a key={name} href={url} download className="tag">
              {name}
            </a>
          ))}
        </p>
      )}
      {verify && (
        <p className="muted small">
          <FiCheck className="inline-icon" aria-hidden="true" /> {verify.width}×{verify.height} · {verify.duration}s ·{" "}
          {verify.vcodec}
          {verify.acodec ? `/${verify.acodec}` : ` (${t("e_no_audio")})`}
        </p>
      )}
      {job.result?.metadata?.caption_timing && (
        <p className="muted small">
          {t("captions")}: {job.result.metadata.caption_timing}
        </p>
      )}
      {job.result?.notes?.length > 0 && (
        <ul className="notes">
          {job.result.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {job.result?.auto && <AutoReport auto={job.result.auto} />}
      <JobActions
        job={job}
        onChange={(j) => (j ? setJob(j) : (location.hash = "#/projects"))}
        onOpenEditor={onOpenEditor}
      />
    </section>
  );
}

/** What the one-click pipeline decided: script source, and where each scene's visual came from. */
export function AutoReport({ auto }) {
  const { t } = useI18n();
  const vis = auto.visuals || [];
  return (
    <details className="auto-report">
      <summary>
        {t("visual_report")} · {t("script_source")}: {auto.script_source}
        {auto.template ? ` · ${t("video_template")}: ${auto.template}` : ""}
      </summary>
      {auto.notes?.length > 0 && (
        <ul className="notes">
          {auto.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      <ol className="report-list">
        {vis.map((v) => (
          <li key={v.scene}>
            <strong>{v.source}</strong>
            {v.template ? ` (${v.template})` : ""}
            {v.query ? ` · “${v.query}”` : ""}
            {v.attribution ? ` · ${v.attribution}` : ""}
            {(v.notes || []).map((n) => (
              <div key={n} className="muted small">
                {n}
              </div>
            ))}
          </li>
        ))}
      </ol>
    </details>
  );
}
