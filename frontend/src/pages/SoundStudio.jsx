import { LuClapperboard, LuMusic, LuPlay, LuPlus, LuSlidersHorizontal, LuUpload } from "react-icons/lu";
import { useEffect, useState } from "react";
import { api, fmtTime, isActive } from "../api.js";
import { useJob } from "../components/JobPanel.jsx";
import { Button, Card, EmptyState, Loaded, PageHead, Segmented, Waveform } from "../components/kit.jsx";
import SoundDirector from "../components/SoundDirector.jsx";
import { Field, Progress, Select, Uploader, useAssets, useToast } from "../components/ui.jsx";
import { addSfx } from "../editor/ops.js";
import { useI18n } from "../i18n.jsx";
import { loadDraft, openStoryboard } from "../lib/draft.js";
import { useLive } from "../lib/live.js";

function MovieSound({ id }) {
  const { t } = useI18n();
  const toast = useToast();
  const [sb, setSb] = useState(undefined);
  const [jobId, setJobId] = useState(null);
  const [quality, setQuality] = useState("preview");
  const [stamp, setStamp] = useState(0);
  const { job } = useJob(jobId);
  const busy = isActive(job);
  useEffect(() => {
    let stop = false;
    api(`/api/movie-projects/${id}/storyboards`)
      .then((d) => {
        if (stop) return;
        setSb(d.latest);
        if (d.latest?.job_id) setJobId(d.latest.job_id);
      })
      .catch((e) => {
        toast(e.message, "error");
        setSb(null);
      });
    return () => {
      stop = true;
    };
  }, [id, toast]);
  useEffect(() => {
    if (job && !isActive(job)) setStamp(Date.now());
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  if (sb === undefined) return null;
  if (!sb)
    return (
      <EmptyState icon={LuClapperboard} title={t("so_no_storyboard")}>
        <a className="button" href={`#/movies/${id}`}>{t("so_open_movie")}</a>
      </EmptyState>
    );
  const run = async (path, json) => {
    try {
      const r = await api(`/api/movie-projects/${id}/${path}`, { method: "POST", json });
      setJobId((r.job || r).id);
    } catch (e) {
      toast(e.message, "error");
    }
  };
  return (
    <>
      <div className="row gap wrap between">
        <Segmented label={t("quality")} value={quality} onChange={setQuality} options={[{ value: "preview", label: t("preview_q") }, { value: "final", label: t("final_q") }]} />
        <a href={`#/movies/${id}`}>{t("so_open_movie")}</a>
      </div>
      {busy && (
        <div className="stack">
          <Progress value={job.progress} label={t("progress")} />
          <small className="muted">{job.progress}% · {job.message}</small>
        </div>
      )}
      {job?.status === "failed" && <p className="danger-text small">{job.message || job.error}</p>}
      <SoundDirector pid={id} version={sb.version} quality={quality} busy={busy} stamp={stamp} onRun={run} />
    </>
  );
}

function Track({ name, note, assetId, duration, onMake, onUse }) {
  const { t } = useI18n();
  const toast = useToast();
  const [id, setId] = useState(assetId);
  const [busy, setBusy] = useState(false);
  const make = async () => {
    setBusy(true);
    try {
      setId(await onMake());
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <li>
      <div className="grow">
        <strong className="ellipsis">{name}</strong>
        <small className="muted">{[note, duration && fmtTime(duration)].filter(Boolean).join(" · ")}</small>
      </div>
      {id ? (
        <>
          <span className="track-wave"><Waveform assetId={id} /></span>
          <audio controls preload="none" src={`/api/assets/${id}/content`} aria-label={name} />
        </>
      ) : (
        <Button variant="ghost" small icon={LuPlay} busy={busy} onClick={make}>{t("so_make")}</Button>
      )}
      {id && onUse && <Button variant="ghost" small icon={LuPlus} onClick={() => onUse(id)}>{t("so_add_editor")}</Button>}
    </li>
  );
}

/** Sound work in one place: the AI Sound Director of a movie, built-in music and your own sounds. */
export default function SoundStudio({ id }) {
  const { t } = useI18n();
  const movies = useLive("/api/movie-projects", 30000);
  const music = useLive("/api/music", 60000);
  const { assets, reload } = useAssets("audio");
  const own = assets.filter((a) => !(a.origin || "").startsWith("builtin:"));
  const draft = loadDraft();
  const use = draft
    ? (assetId) => openStoryboard(draft.storyboard, { title: draft.title, options: addSfx({ options: draft.options }, assetId, 0).options })
    : null;
  return (
    <div className="page">
      <PageHead title={t("n_sound")} text={t("so_intro")} />
      <Card title={t("sd_title")} icon={LuSlidersHorizontal}>
        <Loaded live={movies} rows={2} isEmpty={(x) => !x.length}
          empty={<EmptyState icon={LuClapperboard} title={t("so_no_movies")} text={t("so_no_movies_d")}><a className="button" href="#/movies">{t("n_movies")}</a></EmptyState>}>
          {(list) => (
            <>
              <Field label={t("so_movie")}>
                <Select value={id || ""} onChange={(v) => { location.hash = v ? `#/sound/${v}` : "#/sound"; }}
                  options={[{ value: "", label: t("so_choose_movie") }, ...list.map((m) => ({ value: m.id, label: m.title || (m.idea || "").slice(0, 60) }))]} />
              </Field>
              {id ? <MovieSound key={id} id={id} /> : <p className="muted small">{t("so_pick_d")}</p>}
            </>
          )}
        </Loaded>
      </Card>
      <div className="two-col">
        <Card title={t("builtin_tracks")} icon={LuMusic}>
          <Loaded live={music} rows={4}>
            {(list) => (
              <ul className="tracks">
                {list.map((m) => (
                  <Track key={m.id} name={m.name} note={m.mood} assetId={m.asset_id} onMake={async () => (await api(`/api/music/${m.id}`, { method: "POST" })).id} />
                ))}
              </ul>
            )}
          </Loaded>
        </Card>
        <Card title={t("so_yours")} icon={LuUpload}>
          <Uploader accept="audio/*" kind="audio" onUploaded={reload} />
          {own.length ? (
            <ul className="tracks">
              {own.slice(0, 30).map((a) => <Track key={a.id} name={a.original_name} note={a.license} duration={a.duration} assetId={a.id} onUse={use} />)}
            </ul>
          ) : (
            <p className="muted quiet">{t("so_none")}</p>
          )}
        </Card>
      </div>
    </div>
  );
}
