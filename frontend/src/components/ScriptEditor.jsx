import { useEffect, useRef, useState } from "react";
import { LuAudioLines, LuCheck, LuDownload, LuPlay, LuRefreshCw, LuX } from "react-icons/lu";
import { api, fmtTime, isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";
import { conflicts, edit, FILTERS, toSrt, withTexts } from "../lib/script.js";
import { useJob } from "./JobPanel.jsx";
import { Badge, Button, Loaded, Segmented } from "./kit.jsx";
import { CLASS_TONES, Wave } from "./ReviewCenter.jsx";
import { ErrorBox, Field, Progress, useToast } from "./ui.jsx";

/** Correct the Khmer words and the speaker of one episode. Only changed lines are spoken again. */
export default function ScriptEditor({ project, part, video, rights, online, busy, make, close, dirty }) {
  const { t } = useI18n();
  const toast = useToast();
  const root = `/api/assistant/dubbing-projects/${project}`;
  const live = useLive(root + "/review", 30000);
  const film = useLive(root, 60000);
  const people = film.data?.movie?.characters || [];
  const player = useRef(null);
  const stop = useRef(null);
  const [edits, change] = useState({});
  const [show, filter] = useState("all");
  const [open, choose] = useState("");
  const [working, wait] = useState(false);
  const [error, fail] = useState(null);
  const [voices, setVoices] = useState({ id: "", then: false });
  const speech = useJob(voices.id);
  const count = Object.keys(edits).length;
  const locked = busy || working || isActive(speech.job) || isActive({ status: part.state });
  const name = `EP${String(part.number).padStart(2, "0")}`;

  useEffect(() => {
    dirty(count > 0);
    const warn = (e) => e.preventDefault();
    if (count) window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [count]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!speech.job || isActive(speech.job)) return;
    live.refresh();
    if (speech.job.status === "done" && voices.then) make([part.id]);
    setVoices((x) => ({ ...x, then: false }));
  }, [speech.job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    live.refresh(); // a new copy has new measurements and sounds
  }, [part.state, part.job]); // eslint-disable-line react-hooks/exhaustive-deps

  async function run(work) {
    wait(true);
    fail(null);
    try {
      await work();
    } catch (e) {
      fail(e);
    } finally {
      await Promise.all([live.refresh(), film.refresh()]);
      wait(false);
    }
  }
  /** The newest saved film is read first, so work done elsewhere is never overwritten. */
  async function store() {
    if (!count) return;
    const { movie } = await api(root);
    if (conflicts(movie, edits).length) throw new Error(t("se_conflict"));
    if (Object.values(edits).some((x) => !x.text.trim() && x.was.text.trim())) throw new Error(t("se_empty"));
    if (Object.values(edits).some((x) => x.text !== x.was.text)) await api(root, { method: "PUT", json: withTexts(movie, edits) });
    for (const [id, x] of Object.entries(edits))
      if (x.character !== x.was.character) await api(`${root}/recognition/lines/${id}`, { method: "PUT", json: { character: x.character } });
    change({});
  }
  const speak = async (cues, then) => {
    const job = await api(root + "/voices", { method: "POST", json: { authorized: rights, online_voice: online, cues } });
    setVoices({ id: job.id, then });
  };
  const save = () => run(async () => {
    await store();
    toast(t("se_saved"));
  });
  const revoice = (x) => run(async () => {
    if (count) await store();
    if (edits[x.id]) return speak([x.id], false);
    const job = await api(`${root}/review/${x.id}/again`, { method: "POST", json: { authorized: rights, online_voice: online } });
    setVoices({ id: job.id, then: false });
  });
  const finish = (lines) => run(async () => {
    await store();
    await speak(lines.map((x) => x.id), true); // finished lines keep their take
  });
  const right = (x) => run(() => api(`${root}/recognition/lines/${x.id}`, { method: "PUT", json: { character: x.character } }));
  async function discard() {
    if (await ask(t("se_discard_sure"), { danger: true })) change({});
  }
  function play(x) {
    const v = player.current;
    if (!v) return;
    stop.current = x.end - part.start + 0.8;
    v.currentTime = Math.max(0, x.start - part.start - 0.3);
    v.play().catch(() => {});
  }
  function srt(lines) {
    const url = URL.createObjectURL(new Blob([toSrt(lines, part.start)], { type: "application/x-subrip" }));
    Object.assign(document.createElement("a"), { href: url, download: `${name}.km.srt` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <section className="card se" aria-label={t("se_title", { ep: name })}>
      <header className="row gap wrap">
        <h2>{t("se_title", { ep: name })}</h2>
        <Button small variant="ghost" icon={LuX} onClick={close}>{t("se_close")}</Button>
      </header>
      {video ? (
        <video ref={player} src={video} controls preload="metadata" playsInline aria-label={name}
          onTimeUpdate={(e) => {
            if (stop.current !== null && e.currentTarget.currentTime >= stop.current) {
              stop.current = null;
              e.currentTarget.pause();
            }
          }}
          onSeeking={(e) => {
            if (stop.current !== null && e.currentTarget.currentTime > stop.current) stop.current = null;
          }} />
      ) : <p className="muted small">{t("se_no_video")}</p>}
      <Loaded live={live}>
        {(data) => {
          const inside = data.lines.filter((x) => x.start >= part.start && x.start < part.end);
          const shown = inside.map((x) => ({ ...x, ...(edits[x.id] && { text: edits[x.id].text, character: edits[x.id].character }) }));
          const saved = Object.fromEntries(inside.map((x) => [x.id, x]));
          const rows = shown.filter((x) => FILTERS[show](x, edits));
          return (
            <>
              <Segmented label={t("rc_show")} value={show} onChange={filter}
                options={Object.keys(FILTERS).map((k) => ({ value: k, label: `${t(`se_${k}`)} (${inside.filter((x) => FILTERS[k](x, edits)).length})` }))} />
              {!rows.length && <p className="muted">{t("rc_nothing")}</p>}
              <ul className="rc-lines se-lines">
                {rows.map((x) => (
                  <li key={x.id} aria-label={`${name} ${fmtTime(x.start - part.start)}`}>
                    <div className="row gap-s wrap">
                      <span className="muted small">{fmtTime(x.start - part.start)} - {fmtTime(x.end - part.start)}</span>
                      {edits[x.id] ? <Badge tone="busy">{t("se_changed")}</Badge> : <Badge tone={CLASS_TONES[x.class]}>{t(`rc_c_${x.class}`)}</Badge>}
                      {x.who_open && <Badge tone="warn">{t("rc_who")}</Badge>}
                    </div>
                    <div className="row gap-s wrap">
                      <Field label={t("rc_speaks")} inline>
                        <select value={x.character} disabled={locked} onChange={(e) => change(edit(edits, saved[x.id], { character: e.target.value }))}>
                          {(people.length ? people : [{ id: x.character, name: x.speaker }]).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                        </select>
                      </Field>
                      {x.who_open && !edits[x.id] && <Button small variant="ghost" icon={LuCheck} disabled={locked} onClick={() => right(x)}>{t("rc_right")}</Button>}
                    </div>
                    {x.source && <p className="small">{x.source}</p>}
                    <textarea lang="km" rows={2} maxLength={2000} aria-label={t("se_khmer")} value={x.text} disabled={locked}
                      onChange={(e) => change(edit(edits, saved[x.id], { text: e.target.value }))} />
                    <div className="row gap-s wrap">
                      {video && <Button small variant="ghost" icon={LuPlay} onClick={() => play(x)}>{t("se_play")}</Button>}
                      {x.playable && <Button small variant="ghost" icon={LuAudioLines} aria-expanded={open === x.id} onClick={() => choose(open === x.id ? "" : x.id)}>{t("rc_wave")}</Button>}
                      <Button small variant="ghost" icon={LuRefreshCw} disabled={locked || !rights || !x.text.trim()} onClick={() => revoice(x)}>{t("rc_again")}</Button>
                    </div>
                    {open === x.id && x.playable && <Wave url={`${root}/review/${x.id}/wave`} />}
                  </li>
                ))}
              </ul>
              <footer className="stack">
                <ErrorBox error={error || film.error || speech.error || (speech.job?.status === "failed" && speech.job.error)} />
                {isActive(speech.job) && <Progress value={speech.job.progress} label={speech.job.message || t("queued")} />}
                {isActive(speech.job) && voices.then && <p className="small">{t("se_stay")}</p>}
                {!rights && <p className="muted small">{t("ep_need_rights")}</p>}
                <div className="row gap wrap">
                  <Button small variant="ghost" disabled={!count || locked} onClick={discard}>{t("se_discard")}</Button>
                  <Button small variant="ghost" icon={LuDownload} disabled={!inside.length} onClick={() => srt(shown)}>{t("se_srt")}</Button>
                  <Button small variant="secondary" icon={LuCheck} disabled={!count || locked} onClick={save}>{t("se_save")}</Button>
                  <Button small icon={LuRefreshCw} disabled={!rights || locked || !inside.length} onClick={() => finish(inside.filter((x) => (edits[x.id]?.text ?? x.text).trim()))}>{t("se_make")}</Button>
                </div>
              </footer>
            </>
          );
        }}
      </Loaded>
    </section>
  );
}
