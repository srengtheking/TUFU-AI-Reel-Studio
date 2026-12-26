import { useEffect, useMemo, useState } from "react";
import { api, fmtTime, isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";
import { applyDirection, correctLine, engineOf, movieDocument, openFindings } from "../lib/movie.js";
import { useJob } from "./JobPanel.jsx";
import { Badge, Button, DataTable } from "./kit.jsx";
import QualityReport from "./QualityReport.jsx";
import { ErrorBox, Field, Progress, Toggle } from "./ui.jsx";

const TONES = { ready: "ok", failed: "bad", untranslated: "warn", uncast: "warn", outdated: "warn", waiting: "", empty: "" };
const EMOTIONS = ["neutral", "happy", "sad", "angry", "fearful", "surprised", "disgusted", "calm", "excited"];
const STYLES = ["whispering", "shouting", "crying", "laughing", "breathy", "hesitant", "fighting", "romantic", "sarcastic", "exhausted"];
const NEUTRAL = { emotion: "", intensity: 0.5, styles: [], pace: 0 };
// The server uses the same table (CONTROLS in app/assistant/voice_director.py).
const CONTROLS = { voxcpm: ["emotion", "intensity", "styles", "pace"], edge: ["pace"], recording: [] };
const PAGE = 20;

/** Load the content only while the section is open: a long film is not polled in the background. */
export function Section({ title, id, children }) {
  const [open, setOpen] = useState(false);
  return (
    <details id={id} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>{title}</summary>
      {open && children}
    </details>
  );
}

export function JobLine({ job, error }) {
  const { t } = useI18n();
  if (error) return <ErrorBox error={error} />;
  if (!job) return null;
  if (isActive(job))
    return (
      <div role="status">
        <Progress value={job.progress} label={job.title} />
        <p>{job.message || t("queued")}</p>
      </div>
    );
  return job.status === "failed" ? <ErrorBox error={job.error} /> : null;
}

/** The second opinion on the Khmer. It can be wrong, so a person takes over each correction. */
function Findings({ rows, checked, jumpTo, use }) {
  const { t } = useI18n();
  return (
    <div className="stack">
      <p aria-live="polite">{t("mv_checked", { n: checked, open: rows.length })}</p>
      <ul className="stack">
        {rows.slice(0, 100).map((x) => (
          <li key={x.id} className="stack">
            <div className="row gap-s wrap">
              <Button small variant="ghost" onClick={() => jumpTo(x.start)}>{fmtTime(x.start)}</Button>
              <Badge tone={x.severity === "error" ? "bad" : "warn"}>{t(`mv_r_${x.kind}`)}</Badge>
              <span className="muted small">{x.source}</span>
            </div>
            <p lang="km">{x.text}</p>
            <p className="small">{x.why}</p>
            {x.better && <div className="row gap wrap"><strong lang="km">{x.better}</strong><Button small variant="secondary" onClick={() => use(x)}>{t("mv_correct")}</Button></div>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Scenes with their state, Khmer drafts, story notes and voice takes. Every action first saves the project. */
export function SceneBoard({ root, jobs, draft, anime, save, apply, jumpTo, rights }) {
  const { t } = useI18n();
  const { data, refresh, error } = useLive(root + "/scenes", 8000);
  const [issue, fail] = useState(null);
  const [busy, wait] = useState(false);
  const [page, setPage] = useState(0);
  const latest = (kind) => jobs?.find((j) => j.kind === kind)?.id;
  const [started, setStarted] = useState({});
  const direction = useJob(started.director || latest("dub_director"));
  const takes = useJob(started.voices || latest("dub_voices"));
  const result = direction.job?.status === "done" ? direction.job.result : null;
  const findings = useMemo(() => openFindings(movieDocument(draft, anime), result), [draft, anime, result]);
  const pending = useMemo(() => (result ? applyDirection(movieDocument(draft, anime), result) : { count: 0 }), [draft, anime, result]);
  const working = busy || isActive(direction.job) || isActive(takes.job);
  useEffect(() => {
    refresh();
  }, [takes.job?.status, direction.job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  async function start(action, body) {
    wait(true);
    fail(null);
    try {
      if (action === "director" && !(await rights.need("cloud"))) return;
      await save();
      const json = action === "director" ? { ...body, consent: true, authorized: rights.authorized, online_voice: rights.online } : { ...body, authorized: rights.authorized, online_voice: rights.online };
      const job = await api(root + "/" + action, { method: "POST", json });
      setStarted((old) => ({ ...old, [action]: job.id }));
      refresh();
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  const scenes = data?.scenes || [];
  const total = scenes.reduce((n, x) => n + x.lines, 0);
  const count = (state) => scenes.reduce((n, x) => n + (x.counts[state] || 0), 0);
  const offset = Math.min(page, Math.max(0, Math.ceil(scenes.length / PAGE) - 1)) * PAGE;
  const columns = [
    { key: "n", label: t("mv_scene"), render: (x) => (
      <Button small variant="ghost" onClick={() => jumpTo(x.start)}>#{scenes.indexOf(x) + 1} · {fmtTime(x.start)}</Button>
    ) },
    { key: "characters", label: t("an_speaker"), render: (x) => x.characters.join(", ") },
    { key: "lines", label: t("mv_lines"), align: "right" },
    { key: "state", label: t("mv_state"), render: (x) => <>
      <Badge tone={TONES[x.state]}>{t(`mv_s_${x.state}`)}</Badge>
      {x.problems.map((p) => <p className="small" key={p.cue}>{fmtTime(p.at)} · {t(`mv_p_${(p.problem || "synthesis")}`)} {p.speed ? p.speed + "×" : p.detail}</p>)}
    </> },
    { key: "act", label: t("mv_actions"), render: (x) => (
      <div className="row gap-s wrap">
        <Button small variant="secondary" disabled={working || !rights.authorized || !x.counts.untranslated} onClick={() => start("director", { task: "translate", scenes: [x.id] })}>{t("mv_draft")}</Button>
        <Button small variant="secondary" disabled={working || !rights.authorized || x.state === "ready" || x.state === "empty"} onClick={() => start("voices", { scenes: [x.id] })}>{t("mv_speak")}</Button>
      </div>
    ) },
  ];
  return (
    <div className="stack">
      <p className="muted">{t("mv_board_help")}</p>
      <ErrorBox error={issue || error} />
      {scenes.length > 0 && <>
        <div className="mv-timeline" aria-hidden="true">
          {scenes.map((x) => <i key={x.id} className={TONES[x.state]} style={{ flexGrow: Math.max(1, x.end - x.start) }} />)}
        </div>
        <p aria-live="polite">{t("mv_s_ready")} {count("ready")} / {total} · {t("mv_s_untranslated")} {count("untranslated")} · {t("mv_s_failed")} {count("failed")} · {t("mv_s_outdated")} {count("outdated")}</p>
      </>}
      <div className="row gap wrap">
        <Button variant="secondary" disabled={working || !rights.authorized || !total} onClick={() => start("director", { task: "story" })}>{t("mv_story_draft")}</Button>
        <Button variant="secondary" disabled={working || !rights.authorized || !count("untranslated")} onClick={() => start("director", { task: "translate" })}>{t("mv_draft_all")}</Button>
        <Button disabled={working || !rights.authorized || !total} onClick={() => start("voices", {})}>{t("mv_speak_all")}</Button>
        {count("failed") > 0 && <Button variant="secondary" disabled={working || !rights.authorized || !count("failed")} onClick={() => start("voices", { failed_only: true })}>{t("mv_speak_failed")}</Button>}
        {count("failed") > 0 && <Button variant="secondary" disabled={working || !rights.authorized || !count("failed")} onClick={() => start("director", { task: "fit" })}>{t("mv_fit")}</Button>}
      </div>
      <details className="more-options">
        <summary>{t("mst_more_board")}</summary>
        <div className="row gap wrap">
          <Button variant="secondary" disabled={working || !rights.authorized || !scenes.some((x) => x.review)} onClick={() => start("director", { task: "speakers" })}>{t("mv_who")}</Button>
          <Button variant="secondary" disabled={working || !rights.authorized || !total || count("untranslated") === total} onClick={() => start("director", { task: "review" })}>{t("mv_check")}</Button>
          <Button variant="secondary" disabled={working || !rights.authorized || !total || count("untranslated") === total} onClick={() => start("director", { task: "act" })}>{t("mv_act")}</Button>
          <Button variant="secondary" disabled={working || !rights.authorized || !count("ready")} onClick={() => start("director", { task: "fit", ends: true })}>{t("mv_ends")}</Button>
        </div>
      </details>
      <JobLine {...direction} />
      {result?.task === "speakers" && <p>{t("mv_who_done", { move: Object.keys(result.speakers).length, same: result.confirmed.length, sure: Object.keys(result.speakers).filter((x) => result.sure?.includes(x)).length, open: result.undecided.length })}</p>}
      {result && pending.count > 0 && <div className="row gap wrap" role="status">
        <span>{t("mv_proposal", { n: pending.count })}</span>
        <Button onClick={() => apply(pending.movie)}>{t("mv_use")}</Button>
      </div>}
      {result?.failed?.length > 0 && <p className="warn small">{t("mv_left", { n: result.failed.reduce((n, x) => n + x.cues.length, 0) })} {result.failed[0].error}</p>}
      {result?.task === "fit" && result.held?.length > 0 && <p className="warn small">{t("mv_fit_held", { n: result.held.length })}</p>}
      {["review", "fit"].includes(result?.task) && <Findings rows={findings} checked={result.checked} jumpTo={jumpTo} use={(x) => apply(correctLine(movieDocument(draft, anime), x))} />}
      <JobLine {...takes} />
      {scenes.length > PAGE && <div className="row gap wrap">
        <Button small variant="ghost" disabled={!offset} onClick={() => setPage(offset / PAGE - 1)}>{t("back")}</Button>
        <span>{offset + 1} - {Math.min(offset + PAGE, scenes.length)} / {scenes.length}</span>
        <Button small variant="ghost" disabled={offset + PAGE >= scenes.length} onClick={() => setPage(offset / PAGE + 1)}>{t("next")}</Button>
      </div>}
      <DataTable label={t("mv_board")} columns={columns} rows={scenes.slice(offset, offset + PAGE)} />
    </div>
  );
}

/** Speak one real line of the character with the chosen voice. Nothing is stored in the project. */
export function Audition({ id, actor, line, anime, cast, rights }) {
  const { t } = useI18n();
  const [presets, setPresets] = useState([]);
  const [issue, fail] = useState(null);
  const [busy, wait] = useState(false);
  const [sample, setSample] = useState(null);
  useEffect(() => {
    api("/api/voices/presets").then((rows) => setPresets(rows.filter((p) => p.engine === "voxcpm"))).catch(fail);
  }, []);
  const key = JSON.stringify([actor.id, actor.voice, line?.text, line?.delivery, line?.emotion]);
  useEffect(() => () => sample && URL.revokeObjectURL(sample.url), [sample]);
  const names = anime ? { Piseth: "Piseth", Sreymom: "Sreymom" } : { male: "Piseth", female: "Sreymom" };
  const chosen = { male: anime ? "Piseth" : "male", female: anime ? "Sreymom" : "female", Piseth: anime ? "Piseth" : "male", Sreymom: anime ? "Sreymom" : "female" }[actor.voice] || actor.voice || "";
  const preset = presets.find((p) => p.id === chosen);
  async function listen() {
    wait(true);
    fail(null);
    try {
      const json = { project_id: id, authorized: rights.authorized, online_voice: rights.online, line: {
        speaker: actor.name, text: line.text, source: (line.source || "").slice(0, 1000), start: line.start, end: line.end, emotion: line.emotion || "", delivery: line.delivery || null,
        preset: chosen.length === 32 ? chosen : null, voice: names[chosen] || null } };
      const res = await api("/api/assistant/anime/preview", { method: "POST", json });
      setSample({ key, url: URL.createObjectURL(await res.blob()) });
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  return (
    <div className="stack">
      <Field label={t("mv_voice")}>
        <select value={chosen} onChange={(e) => cast(e.target.value)}>
          <option value="" disabled>{t("an_voice")}</option>
          {Object.entries(names).map(([value, name]) => <option key={value} value={value}>Edge · {name}</option>)}
          {presets.map((p) => <option key={p.id} value={p.id} disabled={p.cloned && !p.consent?.trim()}>VoxCPM2 · {p.name}</option>)}
        </select>
      </Field>
      {preset && <p className="small">{preset.cloned ? t("mv_consent") + " · " + (preset.consent?.trim() || t("mv_no_consent")) : t("mv_designed")}</p>}
      <div className="row gap wrap">
        <Button variant="secondary" busy={busy} disabled={!chosen || !line || !rights.authorized} onClick={listen}>{t("mv_audition")}</Button>
        {!line && <span className="muted small">{t("mv_no_sample")}</span>}
        {sample?.key === key && <audio controls src={sample.url} aria-label={t("mv_audition") + " " + actor.name} />}
      </div>
      <ErrorBox error={issue} />
    </div>
  );
}

/** Emotion, intensity and manner of one line, with an honest note about what the chosen voice can use. */
export function DeliveryEditor({ root, row, lines, change }) {
  const { t } = useI18n();
  const [suggestions, setSuggestions] = useState(null);
  const [issue, fail] = useState(null);
  const now = row.delivery || NEUTRAL;
  const uses = CONTROLS[engineOf(row)];
  const set = (patch) => change({ [row.cue_id]: { ...now, ...patch } });
  const proposal = suggestions?.[row.cue_id];
  const open = suggestions ? lines.filter((x) => !x.delivery && suggestions[x.cue_id]) : [];
  const unused = [["emotion", now.emotion && now.emotion !== "neutral"], ["styles", now.styles.length > 0], ["pace", now.pace !== 0]]
    .filter(([key, set_]) => set_ && !uses.includes(key)).map(([key]) => t(`mv_d_${key}`));
  return (
    <div className="stack">
      <div className="grid-2">
        <Field label={t("mv_d_emotion")}>
          <select value={now.emotion} onChange={(e) => set({ emotion: e.target.value })}>
            <option value="">—</option>
            {EMOTIONS.map((x) => <option key={x} value={x}>{t(`mv_e_${x}`)}</option>)}
          </select>
        </Field>
        <Field label={t("mv_d_intensity") + " · " + Math.round(now.intensity * 100) + "%"}>
          <input type="range" min="0" max="1" step=".05" value={now.intensity} disabled={!now.emotion} onChange={(e) => set({ intensity: +e.target.value })} />
        </Field>
        <Field label={t("mv_d_pace") + " · " + now.pace + "%"}>
          <input type="range" min="-30" max="30" step="5" value={now.pace} onChange={(e) => set({ pace: +e.target.value })} />
        </Field>
      </div>
      <div className="row gap wrap" role="group" aria-label={t("mv_d_styles")}>
        {STYLES.map((x) => <Toggle key={x} label={t(`mv_y_${x}`)} checked={now.styles.includes(x)}
          onChange={(on) => set({ styles: on ? [...now.styles, x].slice(-3) : now.styles.filter((y) => y !== x) })} />)}
      </div>
      {engineOf(row) === "voxcpm" && (now.emotion || now.styles.length > 0) && <p className="muted small">{t("mv_acting_weak")}</p>}
      {unused.length > 0 && <p className="warn small">{t("mv_unused", { x: unused.join(", ") })}</p>}
      <div className="row gap wrap">
        <Button small variant="secondary" onClick={() => api(root + "/delivery").then((x) => setSuggestions(x.suggestions)).catch(fail)}>{t("mv_suggest")}</Button>
        {row.delivery && <Button small variant="ghost" onClick={() => change({ [row.cue_id]: null })}>{t("mv_clear")}</Button>}
        {proposal && <Button small onClick={() => change({ [row.cue_id]: proposal.delivery })}>
          {t("mv_use")} · {[proposal.delivery.emotion && t(`mv_e_${proposal.delivery.emotion}`), ...proposal.delivery.styles.map((x) => t(`mv_y_${x}`))].filter(Boolean).join(", ") || proposal.delivery.pace + "%"}
        </Button>}
        {open.length > 0 && <Button small variant="secondary" onClick={() => change(Object.fromEntries(open.map((x) => [x.cue_id, suggestions[x.cue_id].delivery])))}>
          {t("mv_use_all", { n: open.length })}</Button>}
        {suggestions && !Object.keys(suggestions).length && <span className="muted small">{t("mv_no_suggestion")}</span>}
      </div>
      {suggestions && <p className="muted small">{t("mv_estimate")}</p>}
      <ErrorBox error={issue} />
    </div>
  );
}

export function SavedReports({ root, jumpTo }) {
  const { t } = useI18n();
  const { data, error } = useLive(root + "/reports", 30000);
  const [chosen, choose] = useState("");
  const row = data?.find((x) => x.id === chosen) || data?.[0];
  if (error) return <ErrorBox error={error} />;
  if (!row) return <p className="muted">{t("mv_no_report")}</p>;
  return (
    <div className="stack">
      <Field label={t("mv_reports")}>
        <select value={row.id} onChange={(e) => choose(e.target.value)}>
          {data.map((x) => <option key={x.id} value={x.id}>{new Date(x.updated * 1000).toLocaleString()}</option>)}
        </select>
      </Field>
      <QualityReport key={row.id} report={row.report} jumpTo={jumpTo} />
    </div>
  );
}
