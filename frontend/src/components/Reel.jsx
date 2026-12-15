// Small pieces shared by the dashboard, the reel studio, the queue and the editor.
import { LuFilm, LuMusic, LuPause, LuPlay, LuX } from "react-icons/lu";
import { api, isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { refreshLive } from "../lib/live.js";
import { Button } from "./kit.jsx";
import { Progress, StatusChip, useToast } from "./ui.jsx";

export const videoOf = (job) => (job?.status === "done" ? (job.outputs || []).find((o) => o.endsWith(".mp4")) : null);
export const jobTitle = (job) => job.title || `${job.kind} ${job.id.slice(0, 8)}`;

/** First frame of a finished video, or an icon. */
export function JobThumb({ job }) {
  const src = videoOf(job);
  return (
    <span className="job-thumb">
      {src ? <video src={`${src}#t=0.6`} preload="metadata" muted tabIndex={-1} /> : <LuFilm aria-hidden="true" />}
    </span>
  );
}

/** Picture of a scene: its media thumbnail, or a flat tile for a designed background. */
export function SceneThumb({ scene, assets }) {
  const { t } = useI18n();
  const a = scene.asset_id ? assets?.[scene.asset_id] : null;
  if (scene.asset_id && a?.kind !== "audio")
    return <img className="scene-pic" src={`/api/assets/${scene.asset_id}/thumbnail`} alt="" loading="lazy" draggable={false} />;
  return <span className={`scene-pic tile ${scene.template || "midnight"}`}>{a ? <LuMusic aria-hidden="true" /> : t(`tp_${scene.template || "midnight"}`)}</span>;
}

/** Pause (only while waiting), resume and cancel: what the queue can really do with a job. */
export function JobControls({ job, onChange, small }) {
  const { t } = useI18n();
  const toast = useToast();
  const act = async (path) => {
    try {
      onChange?.(await api(`/api/jobs/${job.id}/${path}`, { method: "POST" }));
      refreshLive("/api/jobs?limit=30");
      refreshLive("/api/overview");
    } catch (e) {
      toast(e.message, "error");
    }
  };
  if (!isActive(job)) return null;
  return (
    <>
      {job.status === "queued" && !job.paused && (
        <Button variant="ghost" small={small} icon={LuPause} onClick={() => act("pause")}>{t("pause")}</Button>
      )}
      {job.paused && <Button variant="ghost" small={small} icon={LuPlay} onClick={() => act("resume")}>{t("resume")}</Button>}
      <Button variant="danger" small={small} icon={LuX} disabled={job.cancel_requested}
        onClick={async () => (await ask(t("e_cancel_q", { name: jobTitle(job) }), { danger: true, action: t("e_cancel_job") })) && act("cancel")}>
        {t("cancel")}
      </Button>
    </>
  );
}

export function ActiveJob({ job, onChange }) {
  const { t } = useI18n();
  return (
    <div className="active-job">
      <div className="row between">
        <a href={`#/projects/${job.id}`} className="ellipsis"><strong>{jobTitle(job)}</strong></a>
        {job.paused ? <span className="chip">{t("paused")}</span> : <StatusChip status={job.status} />}
      </div>
      <Progress value={job.progress} label={t("progress")} />
      <div className="row between">
        <small className="muted ellipsis">{job.progress}% · {job.message || t(job.status)}</small>
        <span className="row gap-s"><JobControls job={job} onChange={onChange} small /></span>
      </div>
    </div>
  );
}
