import { usePermissions } from "../lib/permissions.js";
import ProjectPermissions from "../components/ProjectPermissions.jsx";
import { useEffect, useState } from "react";
import {
  LuArchive,
  LuArrowLeft,
  LuCheck,
  LuDownload,
  LuPencil,
  LuRefreshCw,
  LuScissors,
  LuSend,
  LuTrash2,
  LuX,
} from "react-icons/lu";
import { api, fmtDate, fmtTime, isActive } from "../api.js";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Loaded,
  PageHead,
  Segmented,
  VideoPlayer,
} from "../components/kit.jsx";
import ScriptEditor from "../components/ScriptEditor.jsx";
import EpisodeLook from "../components/EpisodeLook.jsx";
import DailyProduction from "../components/DailyProduction.jsx";
import WorkMode from "../components/WorkMode.jsx";
import {
  ErrorBox,
  Field,
  Progress,
  Select,
  Toggle,
  useAssets,
  useToast,
} from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { cutsAfter, parseTime } from "../lib/episodes.js";
import { useLive } from "../lib/live.js";

const root = "/api/assistant/episodes";
const LENGTHS = [5, 10, 15, 20, 30];
const TONES = {
  done: "ok",
  running: "warn",
  queued: "warn",
  failed: "bad",
  cancelled: "bad",
  planned: "",
};

function Division({ value, change }) {
  const { t } = useI18n();
  const custom = !LENGTHS.includes(value.minutes);
  const timed = value.mode === "smart" || value.mode === "fixed";
  return (
    <div className="stack">
      <Segmented
        label={t("ep_mode")}
        value={value.mode}
        onChange={(mode) => change({ ...value, mode })}
        options={["smart", "fixed", "manual", "full"].map((x) => ({
          value: x,
          label: t(`ep_m_${x}`),
        }))}
      />
      <p className="muted small">{t(`ep_h_${value.mode}`)}</p>
      {timed && (
        <div className="row gap wrap">
          <Field label={t("ep_length")}>
            <Select
              value={custom ? "custom" : String(value.minutes)}
              onChange={(v) =>
                change({ ...value, minutes: v === "custom" ? 12 : Number(v) })
              }
              options={[
                ...LENGTHS.map((n) => ({
                  value: String(n),
                  label: t("ep_minutes", { n }),
                })),
                { value: "custom", label: t("ep_custom") },
              ]}
            />
          </Field>
          {custom && (
            <Field label={t("ep_custom_minutes")}>
              <input
                type="number"
                min={0.5}
                max={180}
                step={0.5}
                value={value.minutes}
                onChange={(e) =>
                  change({ ...value, minutes: Number(e.target.value) })
                }
              />
            </Field>
          )}
        </div>
      )}
    </div>
  );
}

function NewPlan({ open }) {
  const { t } = useI18n();
  const { assets } = useAssets("video");
  const projects = useLive("/api/assistant/dubbing-projects", 20000);
  const [source, setSource] = useState("");
  const [title, setTitle] = useState("");
  const [division, divide] = useState({ mode: "smart", minutes: 10 });
  const [busy, wait] = useState(false);
  const [error, fail] = useState(null);
  const [kind, id] = source.split(":");
  const project = kind === "project" && projects.data?.find((x) => x.id === id);
  const asset = kind === "video" && assets.find((x) => x.id === id);
  const name =
    title ||
    project?.title ||
    asset?.original_name?.replace(/\.[^.]+$/, "") ||
    "";
  async function create() {
    wait(true);
    fail(null);
    try {
      const json = {
        title: name.slice(0, 160),
        asset_id: project ? project.asset_id : id,
        project_id: project ? id : null,
        audio_index: project?.audio_index || 0,
        ...division,
      };
      open((await api(root, { method: "POST", json })).id);
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  return (
    <Card title={t("ep_new")}>
      <div className="stack">
        <Field label={t("ep_source")} hint={t("ep_source_help")}>
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">{t("ep_choose")}</option>
            <optgroup label={t("ep_projects")}>
              {(projects.data || []).map((x) => (
                <option key={x.id} value={`project:${x.id}`}>
                  {x.title}
                </option>
              ))}
            </optgroup>
            <optgroup label={t("ep_videos")}>
              {assets.map((x) => (
                <option key={x.id} value={`video:${x.id}`}>
                  {x.original_name} · {fmtTime(x.duration)}
                </option>
              ))}
            </optgroup>
          </select>
        </Field>
        <Field label={t("ep_title")}>
          <input
            value={title}
            maxLength={160}
            placeholder={name}
            onChange={(e) => setTitle(e.target.value)}
          />
        </Field>
        <Division value={division} change={divide} />
        <ErrorBox error={error || projects.error} />
        <div>
          <Button
            icon={LuScissors}
            busy={busy}
            disabled={!source || !name.trim()}
            onClick={create}
          >
            {t("ep_plan")}
          </Button>
        </div>
      </div>
    </Card>
  );
}

function Texts({ part, save }) {
  const { t } = useI18n();
  const [draft, edit] = useState(null);
  const now = draft || {
    title: part.title,
    description: part.description,
    summary: part.summary,
    hashtags: part.hashtags.join(" "),
  };
  const set = (key) => (e) => edit({ ...now, [key]: e.target.value });
  return (
    <details>
      <summary>{t("ep_texts")}</summary>
      <div className="stack">
        {part.text_note && (
          <p className="warn small">
            {t("ep_text_check")} {part.text_note}
          </p>
        )}
        <Field label={t("ep_ep_title")}>
          <input
            lang="km"
            maxLength={160}
            value={now.title}
            onChange={set("title")}
          />
        </Field>
        <Field label={t("ep_description")}>
          <textarea
            lang="km"
            rows={3}
            maxLength={3000}
            value={now.description}
            onChange={set("description")}
          />
        </Field>
        <Field label={t("ep_summary")}>
          <textarea
            lang="km"
            rows={3}
            maxLength={1500}
            value={now.summary}
            onChange={set("summary")}
          />
        </Field>
        <Field label={t("ep_hashtags")}>
          <input value={now.hashtags} onChange={set("hashtags")} />
        </Field>
        <div>
          <Button
            small
            variant="secondary"
            disabled={!draft}
            onClick={async () => {
              if (
                await save({
                  ...now,
                  hashtags: now.hashtags
                    .split(/\s+/)
                    .filter(Boolean)
                    .slice(0, 20),
                })
              )
                edit(null);
            }}
          >
            {t("save")}
          </Button>
        </div>
      </div>
    </details>
  );
}

function Episode({ part, last, busy, act, make, move, telegram, script, editing }) {
  const { t } = useI18n();
  const [end, setEnd] = useState("");
  const [show, open] = useState(false);
  const video = Object.entries(part.downloads || {}).find(([name]) =>
    name.endsWith(".mp4"),
  )?.[1];
  const cover = part.downloads?.["cover.jpg"];
  const at = parseTime(end);
  async function reject() {
    const note = await ask(t("ep_reject_why"), { input: { value: part.note } });
    if (note !== null) act({ review: "rejected", note: note.slice(0, 500) });
  }
  return (
    <article className="ep-item" aria-label={`EP${part.number}`}>
      <div className="ep-cover">
        {cover ? (
          <img src={cover} alt="" loading="lazy" />
        ) : (
          <span>{part.number}</span>
        )}
      </div>
      <div className="stack">
        <div className="row gap wrap">
          <strong>
            EP{String(part.number).padStart(2, "0")}
            {part.title && (
              <>
                {" "}
                · <span lang="km">{part.title}</span>
              </>
            )}
          </strong>
          <Badge tone={TONES[part.state]}>
            {t(`ep_s_${part.held ? "held" : part.state}`)}
          </Badge>
          {part.review && (
            <Badge tone={part.review === "approved" ? "ok" : "bad"}>
              {t(`ep_r_${part.review}`)}
            </Badge>
          )}
          <span className="muted small">
            {fmtTime(part.start)} - {fmtTime(part.end)} ·{" "}
            {fmtTime(part.end - part.start)}
          </span>
        </div>
        {part.crosses && <p className="warn small">{t("ep_crosses")}</p>}
        {part.held && <p className="warn small">{t("ep_held")}</p>}
        {part.review === "rejected" && part.note && (
          <p className="small">{part.note}</p>
        )}
        {part.state === "running" && (
          <Progress value={part.progress} label={part.message} />
        )}
        {part.error && <p className="danger-text small">{part.error}</p>}
        {part.state === "done" && part.flags > 0 && (
          <p className="small">{t("ep_flags", { n: part.flags })}</p>
        )}
        {part.state === "done" && part.who_open > 0 && (
          <p className="small">{t("ep_who_open", { n: part.who_open })}</p>
        )}
        <div className="row gap wrap">
          {script && (
            <Button
              small
              variant="secondary"
              icon={LuPencil}
              aria-expanded={editing}
              onClick={script}
            >
              {t("ep_script")}
            </Button>
          )}
          {video && (
            <Button
              small
              variant="secondary"
              aria-expanded={show}
              onClick={() => open(!show)}
            >
              {t(show ? "ep_close" : "ep_watch")}
            </Button>
          )}
          {video && !part.held && (
            <Button
              small
              variant="secondary"
              icon={LuCheck}
              disabled={busy || part.review === "approved"}
              onClick={() => act({ review: "approved", note: "" })}
            >
              {t("ep_approve")}
            </Button>
          )}
          {video && (
            <Button
              small
              variant="secondary"
              icon={LuX}
              disabled={busy}
              onClick={reject}
            >
              {t("ep_reject")}
            </Button>
          )}
          {video && !part.held && !part.review && (
            <Button
              small
              variant="ghost"
              icon={LuSend}
              disabled={busy}
              onClick={telegram}
            >
              {t("ep_telegram")}
            </Button>
          )}
          <Button
            small
            variant="ghost"
            icon={LuRefreshCw}
            disabled={busy || isActive({ status: part.state })}
            onClick={() => make([part.id])}
          >
            {t(part.state === "planned" ? "ep_make" : "ep_again")}
          </Button>
        </div>
        {show && video && (
          <div className="ep-player">
            <VideoPlayer src={video} label={part.file} />
          </div>
        )}
        {Object.keys(part.downloads || {}).length > 0 && (
          <details>
            <summary>{t("ep_files")}</summary>
            <ul className="notes">
              {Object.entries(part.downloads).map(([name, url]) => (
                <li key={name}>
                  <a href={url} download={name}>
                    <LuDownload aria-hidden="true" /> {name}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        )}
        <Texts
          key={`${part.title}${part.description}${part.summary}`}
          part={part}
          save={act}
        />
        {!last && (
          <details>
            <summary>{t("ep_boundary")}</summary>
            <div className="row gap wrap">
              <Field label={t("ep_end_at")} hint={t("ep_end_help")}>
                <input
                  value={end}
                  placeholder={fmtTime(part.end)}
                  onChange={(e) => setEnd(e.target.value)}
                />
              </Field>
              <Button
                small
                variant="secondary"
                disabled={busy || at === null}
                onClick={() => move(part, at)}
              >
                {t("ep_move")}
              </Button>
              <Button
                small
                variant="ghost"
                disabled={busy}
                onClick={() => move(part, null)}
              >
                {t("ep_join")}
              </Button>
            </div>
          </details>
        )}
      </div>
    </article>
  );
}

function Manager({ id, back }) {
  const { t } = useI18n();
  const toast = useToast();
  const live = useLive(`${root}/${id}`, (d) =>
    d &&
    (isActive(d.work) || d.parts.some((x) =>
        [x, ...Object.values(x.looks)].some((y) =>
          isActive({ status: y.state }),
        ),
      ))
      ? 3000
      : 12000,
  );
  const plan = live.data;
  const [error, fail] = useState(null);
  const [busy, wait] = useState(false);
  // Episodes of a movie project use its saved permissions; a video without a project confirms here.
  const project = plan?.project_id;
  const saved = usePermissions(project);
  const [confirmed, allow] = useState(false);
  const rights = project ? saved.media : confirmed;
  const online = saved.speech;
  const [source, choose] = useState("");
  const [division, divide] = useState(null);
  const [script, setScript] = useState("");
  const [unsaved, dirty] = useState(false);
  const [list, filter] = useState("all");
  const kind = source || (plan?.project_id ? "project" : "original");
  useEffect(() => {
    divide(null);
  }, [plan?.revision]);

  async function run(fn) {
    wait(true);
    fail(null);
    try {
      await fn();
      live.refresh();
      return true;
    } catch (e) {
      fail(e);
      return false;
    } finally {
      wait(false);
    }
  }
  const redivide = (body) =>
    run(() =>
      api(`${root}/${id}/divide`, {
        method: "POST",
        json: { revision: plan.revision, minutes: plan.minutes, ...body },
      }),
    );
  const make = (parts, from = kind) =>
    run(async () => {
      if (!rights) throw new Error(t("ep_need_rights"));
      await api(`${root}/${id}/make`, {
        method: "POST",
        json: {
          source: from,
          film_job: from === "film" ? plan.films[0] : null,
          parts,
          authorized: rights,
          online_voice: online,
        },
      });
      toast(t("ep_started"));
    });
  async function move(part, at) {
    const cuts = cutsAfter(plan.parts, part.id, at);
    if (
      plan.parts.some((x) => x.state === "done") &&
      !(await ask(t("ep_move_sure")))
    )
      return;
    redivide({ mode: "manual", cuts });
  }
  async function write() {
    const written = plan.parts.some((x) => x.title || x.description || x.summary);
    if (written && !(await ask(t("perm_replace_texts")))) return;
    if (await saved.need("cloud"))
      run(() =>
        api(`${root}/${id}/texts`, { method: "POST", json: { consent: true } }),
      );
  }
  async function remove() {
    if (await ask(t("ep_delete_sure"), { danger: true }))
      if (await run(() => api(`${root}/${id}`, { method: "DELETE" }))) back();
  }
  /** Open the script of an episode, or close it with "". Unsaved words are never lost without a question. */
  async function openScript(part) {
    if (unsaved && !(await ask(t("se_discard_sure"), { danger: true }))) return;
    dirty(false);
    setScript(part);
  }
  const LISTS = {
    all: () => true,
    ready: (x) => x.state === "done" && !x.review,
    pending: (x) => x.state !== "done",
    approved: (x) => x.review === "approved",
  };
  const chosen = plan?.parts.find((x) => x.id === script);
  const film = Object.entries(chosen?.downloads || {}).find(([name]) =>
    name.endsWith(".mp4"),
  )?.[1];
  const done =
    plan?.parts.filter((x) => x.state === "done" && !x.held).length || 0;
  const open =
    plan?.parts
      .filter((x) => !["done", "running", "queued"].includes(x.state))
      .map((x) => x.id) || [];
  const shape =
    division || (plan && { mode: plan.mode, minutes: plan.minutes });
  return (
    <>
      <PageHead
        title={plan?.title || t("n_episodes")}
        text={
          plan?.duration
            ? `${fmtTime(plan.duration)} · ${t("ep_count", { n: plan.parts.length })}`
            : ""
        }
      >
        <Button variant="ghost" icon={LuArrowLeft} onClick={async () => {
            if (!unsaved || (await ask(t("se_discard_sure"), { danger: true }))) back();
          }}>
          {t("back")}
        </Button>
      </PageHead>
      <ErrorBox error={error} />
      <Loaded live={live}>
        {() => (
          <div className="stack">
            {isActive(plan.work) && (
              <Card>
                <Progress
                  value={plan.work.progress}
                  label={plan.work.message}
                />
              </Card>
            )}
            {plan.work?.status === "failed" && (
              <p className="danger-text" role="alert">
                {plan.work.error}
              </p>
            )}
            {plan.parts.length > 0 && (
              <>
                <Card title={t("ep_division")}>
                  <div className="stack">
                    <div className="mv-timeline" aria-hidden="true">
                      {plan.parts.map((x) => (
                        <i
                          key={x.id}
                          className={TONES[x.state]}
                          style={{ flexGrow: x.end - x.start }}
                        />
                      ))}
                    </div>
                    <Division value={shape} change={divide} />
                    {division && (
                      <div>
                        <Button
                          variant="secondary"
                          disabled={busy}
                          onClick={() =>
                            redivide(
                              division.mode === "manual"
                                ? { mode: "manual", cuts: plan.cuts }
                                : division,
                            )
                          }
                        >
                          {t("ep_apply")}
                        </Button>
                      </div>
                    )}
                  </div>
                </Card>
                {plan.project_id && <WorkMode project={plan.project_id} />}
                {plan.project_id && <ProjectPermissions project={plan.project_id} />}
                <DailyProduction id={id} project={plan.project_id} />
                <Card title={t("ep_making")}>
                  <div className="stack">
                    <Segmented
                      label={t("ep_from")}
                      value={kind}
                      onChange={choose}
                      options={[
                        {
                          value: "project",
                          label: t("ep_f_project"),
                          disabled: !plan.project_id,
                        },
                        {
                          value: "film",
                          label: t("ep_f_film"),
                          disabled: !plan.films.length,
                        },
                        { value: "original", label: t("ep_f_original") },
                      ]}
                    />
                    <p className="muted small">{t(`ep_fh_${kind}`)}</p>
                    {!project && (
                      <Toggle
                        checked={rights}
                        onChange={allow}
                        label={t("ep_rights")}
                      />
                    )}
                    {project && !rights && (
                      <p className="warn small">{t("perm_first")}</p>
                    )}
                    <p aria-live="polite">
                      {t("ep_done_of", { n: done, all: plan.parts.length })}
                    </p>
                    <div className="row gap wrap">
                      <Button
                        icon={LuScissors}
                        disabled={busy || !rights || !open.length}
                        onClick={() => make(open)}
                      >
                        {t("ep_make_all", { n: open.length })}
                      </Button>
                      <Button
                        variant="secondary"
                        disabled={
                          busy || !plan.project_id || !rights || isActive(plan.work)
                        }
                        onClick={write}
                      >
                        {t("ep_write")}
                      </Button>
                      {done > 0 && (
                        <a
                          className="button ghost"
                          href={`${root}/${id}/zip`}
                          download
                        >
                          <LuArchive aria-hidden="true" />{" "}
                          {t("ep_zip", { n: done })}
                        </a>
                      )}
                      <Button
                        variant="ghost"
                        icon={LuTrash2}
                        disabled={busy}
                        onClick={remove}
                      >
                        {t("ep_delete")}
                      </Button>
                    </div>
                  </div>
                </Card>
                <EpisodeLook
                  plan={plan}
                  rights={rights}
                  busy={busy}
                  make={(json) =>
                    run(async () => {
                      await api(`${root}/${id}/look`, {
                        method: "POST",
                        json: { ...json, authorized: rights },
                      });
                      toast(t("el_started"));
                    })
                  }
                />
                <div className={chosen ? "se-split" : undefined}>
                <section className="stack" aria-label={t("n_episodes")}>
                  <Segmented
                    label={t("rc_show")}
                    value={list}
                    onChange={filter}
                    options={Object.keys(LISTS).map((k) => ({
                      value: k,
                      label: `${t(`ep_l_${k}`)} (${plan.parts.filter(LISTS[k]).length})`,
                    }))}
                  />
                  {plan.parts.filter(LISTS[list]).map((x) => (
                    <Episode
                      key={x.id}
                      part={x}
                      last={x.id === plan.parts.at(-1).id}
                      editing={script === x.id}
                      script={
                        plan.project_id
                          ? () => openScript(script === x.id ? "" : x.id)
                          : null
                      }
                      busy={busy}
                      make={make}
                      move={move}
                      act={(json) =>
                        run(() =>
                          api(`${root}/${id}/parts/${x.id}`, {
                            method: "PATCH",
                            json,
                          }),
                        )
                      }
                      telegram={() =>
                        run(async () => {
                          await api(`${root}/${id}/parts/${x.id}/telegram`, {
                            method: "POST",
                          });
                          toast(t("ep_telegram_sent"));
                        })
                      }
                    />
                  ))}
                </section>
                {chosen && plan.project_id && (
                  <ScriptEditor
                    key={chosen.id}
                    project={plan.project_id}
                    part={chosen}
                    video={film}
                    rights={rights}
                    online={online}
                    busy={busy}
                    make={(parts) => make(parts, "project")}
                    close={() => openScript("")}
                    dirty={dirty}
                  />
                )}
                </div>
              </>
            )}
          </div>
        )}
      </Loaded>
    </>
  );
}

export default function Episodes() {
  const { t } = useI18n();
  const plans = useLive(root, 15000);
  const [id, open] = useState("");
  if (id)
    return (
      <Manager
        key={id}
        id={id}
        back={() => {
          open("");
          plans.refresh();
        }}
      />
    );
  return (
    <>
      <PageHead title={t("n_episodes")} text={t("ep_intro")} />
      <div className="stack">
        <NewPlan open={open} />
        <Card title={t("ep_saved")}>
          <Loaded
            live={plans}
            isEmpty={(d) => !d.length}
            empty={<EmptyState icon={LuScissors} title={t("ep_none")} />}
          >
            {() => (
              <ul className="ep-plans">
                {(plans.data || []).map((x) => (
                  <li key={x.id}>
                    <Button variant="ghost" onClick={() => open(x.id)}>
                      {x.title}
                    </Button>
                    <span className="muted small">
                      {t("ep_count", { n: x.episodes })} · {fmtDate(x.updated)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Loaded>
        </Card>
      </div>
    </>
  );
}
