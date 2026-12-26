import { useMemo, useState } from "react";
import { LuUserSearch } from "react-icons/lu";
import { api, fmtTime, isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";
import { applyDirection, movieDocument } from "../lib/movie.js";
import { useJob } from "./JobPanel.jsx";
import { Button } from "./kit.jsx";
import { JobLine } from "./MovieStudio.jsx";
import { ErrorBox, Field, Toggle } from "./ui.jsx";

const NOBODY = "-";

/** Speech times from a second subtitle in the picture. First a look, then the change. */
function SpeechTimes({ root, authorized, resync, jobs }) {
  const { t } = useI18n();
  const live = useLive(root + "/speech-times", 20000);
  const [band, setBand] = useState({ top: 81, bottom: 85 });
  const [add, setAdd] = useState(false);
  const [started, setStarted] = useState(null);
  const [error, fail] = useState(null);
  const { job, error: lost } = useJob(started || jobs?.find((j) => j.kind === "dub_times")?.id);
  const last = live.data;
  const start = async (change) => {
    if (change && !(await ask(t("st_sure")))) return;
    fail(null);
    try {
      const body = { authorized, ...band, apply: change, add };
      await resync(async () => setStarted((await api(root + "/speech-times", { method: "POST", json: body })).id));
    } catch (e) {
      fail(e);
    }
  };
  return (
    <details>
      <summary>{t("st_title")}</summary>
      <div className="stack">
        <p className="muted small">{t("st_help")}</p>
        <div className="row gap wrap">
          {["top", "bottom"].map((key) => (
            <Field label={t(`pt_${key}`)} key={key}>
              <input type="number" min="0" max="100" step="0.5" value={band[key]} onChange={(e) => setBand({ ...band, [key]: +e.target.value })} />
            </Field>
          ))}
          <Button variant="secondary" disabled={!authorized || isActive(job)} onClick={() => start(false)}>{t("st_look")}</Button>
          <Button variant="secondary" disabled={!authorized || isActive(job) || !last?.at} onClick={() => start(true)}>{t("st_apply")}</Button>
        </div>
        <Toggle checked={add} onChange={setAdd} label={t("st_add")} />
        <JobLine job={job} error={lost} />
        <ErrorBox error={error} />
        {last?.at && (
          <>
            <p>{t(last.applied ? "st_done" : "st_would", { n: last.moved.length, cut: last.cut.length, none: last.without.length })}</p>
            {last.missing.length > 0 && (
              <details>
                <summary>{t("st_missing", { n: last.missing.length })}</summary>
                <ul className="notes small">
                  {last.missing.map((x) => (
                    <li key={x.start}>{fmtTime(x.start)} · {(x.end - x.start).toFixed(1)} s · {x.text || t("st_no_text")}</li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </div>
    </details>
  );
}

/** Faces, moving mouths, voices and the conversation name the speaker of each line. A person's word always wins. */
export default function Recognition({ root, jobs, authorized, need, draft, anime, apply, resync }) {
  const { t } = useI18n();
  const live = useLive(root + "/recognition", 20000);
  const [cloud, allow] = useState(false);
  const [started, setStarted] = useState(null);
  const [error, fail] = useState(null);
  const { job, error: lost } = useJob(started || jobs?.find((j) => j.kind === "dub_people")?.id);
  const result = job?.status === "done" ? job.result : null;
  const pending = useMemo(() => (result ? applyDirection(movieDocument(draft, anime), result) : { count: 0 }), [result, draft, anime]);
  const people = live.data?.people || [];
  const characters = draft.movie?.characters || [];
  const run = async (work) => {
    fail(null);
    try {
      await work();
    } catch (e) {
      fail(e);
    }
  };
  const start = () =>
    run(async () => {
      if (cloud && !(await need("cloud"))) return;
      await resync(async () => setStarted((await api(root + "/recognition", { method: "POST", json: { authorized, cloud } })).id));
    });
  const name = (person, value) =>
    run(async () => {
      await api(`${root}/recognition/people/${person}`, { method: "PUT", json: { character: value === NOBODY ? null : value } });
      await live.refresh();
    });
  return (
    <div className="stack">
      <p className="muted">{t("rg_help")}</p>
      <Toggle checked={cloud} onChange={allow} label={t("rg_cloud")} />
      <div className="row gap wrap">
        <Button icon={LuUserSearch} disabled={!authorized || isActive(job)} onClick={start}>{t("rg_start")}</Button>
      </div>
      <JobLine job={job} error={lost} />
      <ErrorBox error={error || live.error} />
      {result && <p>{t("rg_done", { move: Object.keys(result.speakers).length, sure: result.sure.length, same: result.confirmed.length, open: result.undecided.length })}</p>}
      {result?.failed?.length > 0 && <p className="warn small">{t("mv_left", { n: result.failed.reduce((n, x) => n + x.cues.length, 0) })} {result.failed[0].error}</p>}
      {pending.count > 0 && (
        <div className="row gap wrap" role="status">
          <span>{t("mv_proposal", { n: pending.count })}</span>
          <Button onClick={() => apply(pending.movie)}>{t("mv_use")}</Button>
        </div>
      )}
      {people.length > 0 && (
        <>
          <p className="muted small">{t("rg_faces")}</p>
          <ul className="rg-people">
            {people.map((x, i) => (
              <li key={x.id}>
                <div className="row gap-s">
                  {Array.from({ length: x.pictures }, (_, n) => (
                    <img key={n} src={`${root}/recognition/${x.id}/${n}.jpg?at=${live.data.at}`} alt="" width="60" height="75" loading="lazy" />
                  ))}
                </div>
                <Field label={t("rg_face", { n: i + 1 })} hint={`${t(x.by_owner ? "rg_yours" : x.character ? "rg_guess" : "rg_open")} · ${t("rg_seen", { s: Math.round(x.seconds), at: fmtTime(x.first) })}`}>
                  <select value={x.character || (x.by_owner ? NOBODY : "")} onChange={(e) => name(x.id, e.target.value)}>
                    <option value="" disabled>{t("rg_choose")}</option>
                    {characters.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                    <option value={NOBODY}>{t("rg_nobody")}</option>
                  </select>
                </Field>
              </li>
            ))}
          </ul>
        </>
      )}
      <SpeechTimes root={root} authorized={authorized} resync={resync} jobs={jobs} />
    </div>
  );
}
