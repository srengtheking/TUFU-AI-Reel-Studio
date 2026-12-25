import { useEffect, useState } from "react";
import { LuAudioLines, LuCheck, LuRefreshCw, LuX } from "react-icons/lu";
import { api, fmtTime } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";
import { Badge, Button, Loaded, Segmented } from "./kit.jsx";
import { ErrorBox, Field } from "./ui.jsx";

const PAGE = 20;
export const CLASS_TONES = {
  failed: "bad",
  review: "warn",
  unverified: "warn",
  repaired: "busy",
  passed: "ok",
  open: "",
};
const FLAGS = [
  "silent",
  "long",
  "synthesis",
  "unreadable",
  "rewritten",
  "similarity",
  "wording",
  "pronunciation",
  "distorted",
  "flat",
  "register",
  "unsteady",
  "fast",
  "unchecked",
];
const SHOW = {
  todo: (x) =>
    (["failed", "review", "unverified"].includes(x.class) ||
      x.flags.includes("unchecked")) &&
    !x.decision,
  who: (x) => x.who_open,
  all: () => true,
  accepted: (x) => x.decision === "accepted",
  rejected: (x) => x.decision === "rejected",
};

/** What the automatic checks say next to what a person decided. Only the person can accept a line. */
/** Both sounds on one time axis. The band is the time in which the original speech is. */
export function Wave({ url }) {
  const { t } = useI18n();
  const [data, setData] = useState(null);
  const [error, fail] = useState(null);
  useEffect(() => {
    api(url).then(setData).catch(fail);
  }, [url]);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <p className="small muted">{t("loading")}</p>;
  const [a, b] = data.speech.map((x) => (x / data.seconds) * 320);
  return (
    <figure className="rc-wave">
      {["original", "khmer"].map((kind) => (
        <svg key={kind} viewBox="0 0 320 44" preserveAspectRatio="none" role="img" aria-label={t(`rc_${kind}`)}>
          <rect className="speech" x={a} y="0" width={Math.max(1, b - a)} height="44" />
          {data[kind].map((v, i) => (
            <rect key={i} className={kind} x={i * 2} y={22 - v * 0.21} width="1.4" height={Math.max(0.6, v * 0.42)} />
          ))}
        </svg>
      ))}
      <figcaption className="small muted">{t("rc_wave_help")}</figcaption>
    </figure>
  );
}

export default function ReviewCenter({ root, jumpTo, characters = [], authorized, online, resync }) {
  const { t } = useI18n();
  const live = useLive(root + "/review", 30000);
  const people = useLive(root + "/recognition", 60000);
  const seen = people.data;
  const [waves, openWave] = useState([]);
  const nameOf = (id) => characters.find((c) => c.id === id)?.name || "?";
  const evidence = (x) => {
    const e = seen?.lines?.[x.id];
    if (!e) return "";
    if (e.confirmed) return t("rc_who_you");
    const parts = [];
    if (e.moving?.length) parts.push(t("rc_who_mouth", { who: e.moving.map(nameOf).join(", ") }));
    else parts.push(t(e.still?.length ? "rc_who_still" : "rc_who_hidden", { who: (e.still || []).map(nameOf).join(", ") }));
    const [who, like] = Object.entries(e.like || {}).sort((p, q) => q[1] - p[1])[0] || [];
    if (who) parts.push(t("rc_who_voice", { who: nameOf(who), n: like }));
    if (e.said) parts.push(t("rc_who_said", { who: nameOf(e.said) }));
    parts.push(t(e.sure ? "rc_who_sure" : "rc_who_unsure"));
    return parts.join(" · ");
  };
  async function change(x, work) {
    wait(x.id);
    fail(null);
    try {
      await resync(work);
      await Promise.all([live.refresh(), people.refresh()]);
    } catch (e) {
      fail(e);
    } finally {
      wait("");
    }
  }
  const assign = (x, character) => change(x, () => api(`${root}/recognition/lines/${x.id}`, { method: "PUT", json: { character } }));
  const again = (x) => change(x, () => api(`${root}/review/${x.id}/again`, { method: "POST", json: { authorized, online_voice: online } }));
  const [show, setShow] = useState("todo");
  const [speaker, setSpeaker] = useState("");
  const [page, setPage] = useState(0);
  const [error, fail] = useState(null);
  const [busy, wait] = useState("");
  async function decide(x, verdict) {
    const note =
      verdict === "rejected"
        ? await ask(t("rc_why"), { input: { value: x.note } })
        : "";
    if (note === null) return;
    wait(x.id);
    fail(null);
    try {
      await api(`${root}/review/${x.id}`, {
        method: "PUT",
        json: { verdict, note: note.slice(0, 500) },
      });
      await live.refresh();
    } catch (e) {
      fail(e);
    } finally {
      wait("");
    }
  }
  return (
    <Loaded live={live}>
      {(data) => {
        const people = [...new Set(data.lines.map((x) => x.speaker))].sort();
        const rows = data.lines.filter(
          (x) => SHOW[show](x) && (!speaker || x.speaker === speaker),
        );
        const offset =
          Math.min(page, Math.max(0, Math.ceil(rows.length / PAGE) - 1)) * PAGE;
        return (
          <div className="stack">
            <p className="muted">{t("rc_help")}</p>
            <div className="row gap-s wrap" aria-live="polite">
              {Object.entries(data.classes)
                .filter(([, n]) => n)
                .map(([k, n]) => (
                  <Badge key={k} tone={CLASS_TONES[k]}>
                    {t(`rc_c_${k}`)} {n}
                  </Badge>
                ))}
              <span>
                {t("rc_person", {
                  yes: data.decisions.accepted,
                  no: data.decisions.rejected,
                  all: data.lines.length,
                })}
              </span>
              <span>
                {t("rc_pending", {
                  n: data.pending,
                  m: data.unchecked,
                  w: data.who_open,
                })}
              </span>
            </div>
            <div className="row gap wrap">
              <Segmented
                label={t("rc_show")}
                value={show}
                onChange={(x) => {
                  setShow(x);
                  setPage(0);
                }}
                options={Object.keys(SHOW).map((x) => ({
                  value: x,
                  label: t(`rc_${x}`),
                }))}
              />
              <Field label={t("an_speaker")} inline>
                <select
                  value={speaker}
                  onChange={(e) => {
                    setSpeaker(e.target.value);
                    setPage(0);
                  }}
                >
                  <option value="">{t("rc_everybody")}</option>
                  {people.map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </Field>
            </div>
            <ErrorBox error={error} />
            {!rows.length && <p className="muted">{t("rc_nothing")}</p>}
            <ul className="rc-lines">
              {rows.slice(offset, offset + PAGE).map((x) => (
                <li key={x.id} aria-label={`${x.speaker} ${fmtTime(x.start)}`}>
                  <div className="row gap-s wrap">
                    <Button
                      small
                      variant="ghost"
                      onClick={() => jumpTo(x.start)}
                    >
                      {fmtTime(x.start)}
                    </Button>
                    <strong>{x.speaker}</strong>
                    <Badge tone={CLASS_TONES[x.class]}>
                      {t(`rc_c_${x.class}`)}
                    </Badge>
                    {x.flags.map((f) => (
                      <span className="small muted" key={f}>
                        {FLAGS.includes(f) ? t(`aq_${f}`) : f}
                      </span>
                    ))}
                    {x.late > 0.3 && <span className="small warn">{t("rc_late", { s: x.late })}</span>}
                    {x.late < -0.8 && <span className="small muted">{t("rc_early", { s: -x.late })}</span>}
                    {x.decision && (
                      <Badge tone={x.decision === "accepted" ? "ok" : "bad"}>
                        {t(`rc_${x.decision}`)}
                      </Badge>
                    )}
                  </div>
                  <p lang="km">{x.text || "—"}</p>
                  {x.source && <p className="small muted">{x.source}</p>}
                  {x.flags.includes("pronunciation") && (
                    <p className="small">
                      {t("aq_heard")}: <span lang="km">{x.heard}</span>
                    </p>
                  )}
                  {characters.length > 1 && (
                    <div className="row gap-s wrap">
                      <Field label={t("rc_speaks")} inline>
                        <select value={x.character} disabled={!!busy} onChange={(e) => assign(x, e.target.value)}>
                          {characters.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                        </select>
                      </Field>
                      {x.who_open && (
                        <Button small variant="ghost" disabled={!!busy} onClick={() => assign(x, x.character)}>{t("rc_right")}</Button>
                      )}
                      <Button small variant="ghost" icon={LuRefreshCw} disabled={!!busy || !authorized || !x.text} onClick={() => again(x)}>{t("rc_again")}</Button>
                      {x.playable && !waves.includes(x.id) && (
                        <Button small variant="ghost" icon={LuAudioLines} onClick={() => openWave([...waves, x.id])}>{t("rc_wave")}</Button>
                      )}
                    </div>
                  )}
                  {evidence(x) && <p className="small muted">{evidence(x)}</p>}
                  {x.playable && waves.includes(x.id) && <Wave url={`${root}/review/${x.id}/wave`} />}
                  {x.decision === "rejected" && x.note && (
                    <p className="small">{x.note}</p>
                  )}
                  {x.playable ? (
                    <div className="row gap wrap">
                      {["khmer", "original"].map((kind) => (
                        <label className="rc-sound small" key={kind}>
                          {t(`rc_${kind}`)}
                          <audio
                            controls
                            preload="none"
                            src={`${root}/review/${x.id}/${kind}.mp3`}
                          />
                        </label>
                      ))}
                      <Button
                        small
                        variant="secondary"
                        icon={LuCheck}
                        disabled={busy === x.id || x.decision === "accepted"}
                        onClick={() => decide(x, "accepted")}
                      >
                        {t("rc_accept")}
                      </Button>
                      <Button
                        small
                        variant="secondary"
                        icon={LuX}
                        disabled={busy === x.id}
                        onClick={() => decide(x, "rejected")}
                      >
                        {t("rc_reject")}
                      </Button>
                    </div>
                  ) : (
                    <p className="small muted">{t("rc_not_mixed")}</p>
                  )}
                </li>
              ))}
            </ul>
            {rows.length > PAGE && (
              <div className="row gap wrap">
                <Button
                  small
                  variant="ghost"
                  disabled={!offset}
                  onClick={() => setPage(offset / PAGE - 1)}
                >
                  {t("back")}
                </Button>
                <span>
                  {offset + 1} - {Math.min(offset + PAGE, rows.length)} /{" "}
                  {rows.length}
                </span>
                <Button
                  small
                  variant="ghost"
                  disabled={offset + PAGE >= rows.length}
                  onClick={() => setPage(offset / PAGE + 1)}
                >
                  {t("next")}
                </Button>
              </div>
            )}
            {data.scenes.length > 1 && (
              <details>
                <summary>{t("rc_scenes")}</summary>
                <ul className="notes small">
                  {data.scenes.map((x) => (
                    <li key={x.number}>
                      {t("mv_scene")} {x.number} · {fmtTime(x.start)} ·{" "}
                      {t("mv_lines")} {x.lines} ·{" "}
                      {Object.entries(x.classes)
                        .map(([k, n]) => `${t(`rc_c_${k}`)} ${n}`)
                        .join(" · ")}{" "}
                      · {t("rc_accepted")} {x.accepted}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        );
      }}
    </Loaded>
  );
}
