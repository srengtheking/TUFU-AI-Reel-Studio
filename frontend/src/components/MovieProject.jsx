import { useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { useLive } from "../lib/live.js";
import { ask } from "../lib/confirm.jsx";
import {
  castCharacter,
  divideCue,
  editorPatch,
  movieDocument,
  readings,
  recast,
  regenerate,
  setDelivery,
  splitCharacter,
} from "../lib/movie.js";
import { Button, Card } from "./kit.jsx";
import {
  Audition,
  DeliveryEditor,
  SavedReports,
  SceneBoard,
  Section,
} from "./MovieStudio.jsx";
import { ErrorBox, Field, Toggle } from "./ui.jsx";
import { JobPanel } from "./JobPanel.jsx";
import FilmStatus from "./FilmStatus.jsx";
import WorkMode from "./WorkMode.jsx";
import Recognition from "./Recognition.jsx";
import ReviewCenter from "./ReviewCenter.jsx";

const root = "/api/assistant/dubbing-projects";

function History({ id }) {
  const { t } = useI18n();
  const { data, refresh, error } = useLive(
    root + "/" + id + "?history_only=true",
    4000,
  );
  const [issue, fail] = useState(null);
  const [show, inspect] = useState(null);
  async function control(job, action) {
    fail(null);
    try {
      await api(root + "/" + id + "/jobs/" + job.id + "/" + action, {
        method: "POST",
      });
      refresh();
    } catch (e) {
      fail(e);
    }
  }
  return (
    <details>
      <summary>{t("mv_history")}</summary>
      <ErrorBox error={issue || error} />
      {Object.entries(data?.stages || {}).map(([key, n]) => (
        <p key={key}>
          {t(`mv_${key}`)} · {n}
        </p>
      ))}
      {data?.jobs.map((j) => (
        <div className="row gap wrap" key={j.id}>
          <Button variant="ghost" onClick={() => inspect(j.id)}>
            {new Date(j.updated_at * 1000).toLocaleString()} · {t(j.status)} ·{" "}
            {j.progress}%
          </Button>
          {["queued", "running"].includes(j.status) && (
            <Button
              disabled={j.held && j.status === "running"}
              onClick={() => control(j, j.held ? "resume" : "pause")}
            >
              {t(j.held ? "mv_resume" : "mv_pause")}
            </Button>
          )}
          {j.status === "failed" && (
            <Button onClick={() => control(j, "retry")}>{t("mv_retry")}</Button>
          )}
        </div>
      ))}
      {show && <JobPanel key={show} id={show} />}
    </details>
  );
}

export default function MovieProject({
  draft,
  anime = false,
  change,
  restore,
  reveal,
}) {
  const { t } = useI18n();
  const { data, refresh, error } = useLive(root, 20000);
  const [selected, select] = useState("");
  const [busy, wait] = useState(false);
  const [issue, fail] = useState(null);
  const [actorId, choose] = useState("");
  const [other, target] = useState("");
  const [index, jump] = useState(1);
  const [sceneIndex, sceneAt] = useState(0);
  const [cut, setCut] = useState("");
  const [newName, name] = useState("");
  const [term, word] = useState("");
  const [reading, pronounce] = useState("");
  const [authorized, confirm] = useState(false);
  const [online, consent] = useState(false);
  const rights = { authorized, online };
  const project = draft.movie;
  const id = project?.id;
  const actor =
    project?.characters?.find((c) => c.id === actorId) ||
    project?.characters?.[0];
  const rows = anime ? draft.lines : draft.segments;
  const cue = rows[index - 1];
  function show(at) {
    jump(at + 1);
    reveal?.(at);
  }
  const live = useLive(
    id ? root + "/" + id + "?history_only=true" : root,
    id ? 4000 : 20000,
  );
  const scene = project?.scenes?.[sceneIndex];
  async function run(fn) {
    wait(true);
    fail(null);
    try {
      await fn();
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  function apply(doc, pid = id) {
    change(editorPatch(doc, anime, pid));
  }
  async function open() {
    if (!(await ask(t("mv_replace")))) return;
    const { movie } = await api(root + "/" + selected);
    if (anime && movie.target !== "km") throw new Error(t("mv_khmer"));
    restore(editorPatch(movie, anime, selected));
    choose("");
    target("");
    jump(1);
    sceneAt(0);
  }
  async function save(copy) {
    const doc = movieDocument(draft, anime);
    const update = id && !copy;
    if (copy) doc.production = false; // a new film is tested first
    const result = await api(update ? root + "/" + id : root, {
      method: update ? "PUT" : "POST",
      json: doc,
    });
    if (copy)
      doc.characters = doc.characters.map((c) => ({
        ...c,
        analysis_id: null,
        group: null,
        links: [],
        engine: "",
      }));
    apply({ ...doc, revision: result.revision }, result.id);
    select(result.id);
    refresh();
  }
  /** Work that changes the saved project: first the open changes are saved, afterwards the saved project is shown. */
  async function resync(work) {
    await save(false);
    await work();
    const { movie } = await api(root + "/" + id);
    apply(movie);
    refresh();
  }
  function meta(patch) {
    change({ movie: { ...project, ...patch } });
  }
  function editActor(key, value) {
    const doc = movieDocument(draft, anime);
    if (
      key === "name" &&
      (!value.trim() ||
        doc.characters.some(
          (c) => c.id !== actor.id && c.name === value.trim(),
        ))
    )
      return;
    const updated = doc.characters.map((c) =>
      c.id === actor.id ? { ...c, [key]: value } : c,
    );
    apply({ ...doc, characters: updated });
  }
  function move(mode) {
    const doc = movieDocument(draft, anime);
    const line = doc.lines[index - 1];
    if (mode === "split") {
      const next = splitCharacter(doc, line.id, newName);
      if (next === doc) throw new Error(t("mv_unique"));
      apply(next);
      choose(next.characters.at(-1).id);
      name("");
    } else if (mode === "merge") {
      apply(recast(doc, actor.id, other));
      choose(other);
      target("");
    } else apply(recast(doc, line.character, actor.id, line.id));
  }
  const canSave =
    !!draft.title?.trim() && !!(anime ? draft.asset_id : draft.asset);
  return (
    <Card title={t("mv_title")}>
      <div className="row gap wrap">
        <Field label={t("mv_saved")}>
          <select value={selected} onChange={(e) => select(e.target.value)}>
            <option value="">—</option>
            {data?.map((x) => (
              <option key={x.id} value={x.id}>
                {x.title} · {new Date(x.updated * 1000).toLocaleString()}
              </option>
            ))}
          </select>
        </Field>
        <Button disabled={!selected || busy} onClick={() => run(open)}>
          {t("mv_open")}
        </Button>
        <Field label={t("mv_name")}>
          <input
            maxLength={160}
            value={draft.title || ""}
            onChange={(e) => change({ title: e.target.value })}
          />
        </Field>
        <Button
          busy={busy}
          disabled={!canSave}
          onClick={() => run(() => save(false))}
        >
          {t("mv_save")}
        </Button>
        {id && (
          <Button
            variant="secondary"
            disabled={!canSave || busy}
            onClick={() => run(() => save(true))}
          >
            {t("mv_copy")}
          </Button>
        )}
      </div>
      <ErrorBox error={issue || error} />
      {!id && <p className="muted">{t("mv_hint")}</p>}
      {id && (
        <>
          <WorkMode key={"mode" + id} project={id} changed={(x) => meta({ production: x.production, ...(draft.movie.revision === x.revision - 1 && { revision: x.revision }) })} />
          <FilmStatus key={"status" + id} root={root + "/" + id} />
          <History key={id} id={id} />
          <Toggle
            checked={authorized}
            onChange={confirm}
            label={t("mv_rights")}
          />
          <Toggle
            checked={online}
            onChange={consent}
            label={t("mv_online")}
          />
          {(anime || draft.target === "km") && (
            <Section key={"board" + id} title={t("mv_board")}>
              <SceneBoard
                root={root + "/" + id}
                jobs={live.data?.jobs}
                rights={rights}
                draft={draft}
                anime={anime}
                apply={(doc) => apply(doc)}
                save={() => save(false)}
                jumpTo={(start) => {
                  const at = rows.findIndex((x) => x.start >= start);
                  if (at >= 0) show(at);
                }}
              />
            </Section>
          )}
          <Section key={"people" + id} title={t("rg_title")}>
            <Recognition
              root={root + "/" + id}
              jobs={live.data?.jobs}
              authorized={authorized}
              draft={draft}
              anime={anime}
              apply={(doc) => apply(doc)}
              resync={resync}
            />
          </Section>
          <Section key={"review" + id} title={t("rc_title")}>
            <ReviewCenter
              root={root + "/" + id}
              characters={project?.characters || []}
              authorized={authorized}
              online={online}
              resync={resync}
              jumpTo={(start) => {
                const at = rows.findIndex((x) => x.start >= start);
                if (at >= 0) show(at);
              }}
            />
          </Section>
          <Section key={"reports" + id} title={t("mv_reports")}>
            <SavedReports
              root={root + "/" + id}
              jumpTo={show}
            />
          </Section>
          <details>
            <summary>{t("mv_story")}</summary>
            <div className="grid-2">
              {["plot", "genre", "tone"].map((k) => (
                <Field key={k} label={t(`mv_${k}`)}>
                  <textarea
                    value={project[k] || ""}
                    maxLength={k === "plot" ? 4000 : 80}
                    onChange={(e) => meta({ [k]: e.target.value })}
                  />
                </Field>
              ))}
              <Field label={t("mv_scene")}>
                <select
                  value={sceneIndex}
                  onChange={(e) => sceneAt(+e.target.value)}
                >
                  {project.scenes.map((x, i) => (
                    <option key={x.id} value={i}>
                      #{i + 1} · {x.start}s
                    </option>
                  ))}
                </select>
              </Field>
              {scene && (
                <Field label={t("an_start")}>
                  <input
                    type="number"
                    min="0"
                    max="10800"
                    step=".01"
                    value={scene.start}
                    onChange={(e) =>
                      meta({
                        scenes: project.scenes.map((x) =>
                          x.id === scene.id
                            ? { ...x, start: +e.target.value }
                            : x,
                        ),
                      })
                    }
                  />
                </Field>
              )}
              {scene && (
                <Field label={t("mv_summary")}>
                  <textarea
                    maxLength={1200}
                    value={scene.summary}
                    onChange={(e) =>
                      meta({
                        scenes: project.scenes.map((x) =>
                          x.id === scene.id
                            ? { ...x, summary: e.target.value }
                            : x,
                        ),
                      })
                    }
                  />
                </Field>
              )}
            </div>
            <div className="row gap wrap">
              <Field label={t("mv_term")}>
                <input
                  maxLength={80}
                  value={term}
                  onChange={(e) => word(e.target.value)}
                />
              </Field>
              <Field label={t("mv_reading")}>
                <input
                  maxLength={500}
                  value={reading}
                  onChange={(e) => pronounce(e.target.value)}
                />
              </Field>
              <Button
                disabled={!term.trim() || !reading.trim()}
                onClick={() => {
                  meta({
                    glossary: {
                      ...project.glossary,
                      [term.trim()]: reading.trim(),
                    },
                  });
                  word("");
                  pronounce("");
                }}
              >
                {t("mv_add")}
              </Button>
            </div>
            {Object.entries(project.glossary || {}).map(([key, value]) => (
              <div className="row gap wrap" key={key}>
                <Button
                  variant="ghost"
                  onClick={() => {
                    word(key);
                    pronounce(value);
                  }}
                >
                  {key} · {value}
                </Button>
                <Button
                  variant="ghost"
                  onClick={async () => {
                    if (await ask(t("mv_remove"))) {
                      const next = { ...project.glossary };
                      delete next[key];
                      meta({ glossary: next });
                    }
                  }}
                >
                  {t("mv_remove")}
                </Button>
              </div>
            ))}
          </details>
          {actor && (
            <details>
              <summary>{t("mv_cast")}</summary>
              {actor.group && (
                <p>
                  {t("mv_review")} · S{actor.group} · {actor.engine} ·{" "}
                  {actor.characteristics}
                </p>
              )}
              <div className="grid-2">
                <Field label={t("an_speaker")}>
                  <select
                    value={actor.id}
                    onChange={(e) => {
                      choose(e.target.value);
                      target("");
                    }}
                  >
                    {project.characters.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </Field>
                {[
                  "name",
                  "identity",
                  "personality",
                  "relationships",
                  "pronouns",
                  "style",
                  "emotion",
                ].map((k) => (
                  <Field key={k} label={t(`mv_${k}`)}>
                    <input
                      maxLength={["name", "emotion"].includes(k) ? 80 : 500}
                      value={actor[k] || ""}
                      onChange={(e) => editActor(k, e.target.value)}
                    />
                  </Field>
                ))}
                <Field label={t("mv_says")} hint={t("mv_says_help")}>
                  <textarea
                    key={actor.id}
                    rows={3}
                    defaultValue={Object.entries(actor.says || {}).map((x) => x.join(" = ")).join("\n")}
                    onBlur={(e) => editActor("says", readings(e.target.value))}
                  />
                </Field>
                <Field label={t("mv_into")}>
                  <select
                    value={other}
                    onChange={(e) => target(e.target.value)}
                  >
                    <option value="">—</option>
                    {project.characters
                      .filter((c) => c.id !== actor.id)
                      .map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                  </select>
                </Field>
              </div>
              <Audition
                key={actor.id}
                id={id}
                actor={actor}
                anime={anime}
                rights={rights}
                line={rows.find(
                  (x) =>
                    x.character_id === actor.id &&
                    !x.recording &&
                    x.text?.trim(),
                )}
                cast={(voice) =>
                  apply(
                    castCharacter(movieDocument(draft, anime), actor.id, voice),
                  )
                }
              />
              <div className="row gap wrap">
                <Button
                  disabled={!other || other === actor.id}
                  onClick={async () => {
                    if (await ask(t("mv_merge_warn"))) move("merge");
                  }}
                >
                  {t("mv_merge")}
                </Button>
                {
                  <Button
                    onClick={() =>
                      apply(regenerate(movieDocument(draft, anime), actor.id))
                    }
                  >
                    {t("mv_regen_actor")} · {actor.generation || 0}
                  </Button>
                }
              </div>
              <Field label={t("mv_line")}>
                <input
                  type="number"
                  min={1}
                  max={rows.length}
                  value={index}
                  onChange={(e) => jump(+e.target.value)}
                />
              </Field>
              {cue && (
                <>
                  <p>
                    {cue.speaker} · {cue.start}s – {cue.end}s · {cue.source} →{" "}
                    {cue.text}
                  </p>
                  {cue.cue_id && (
                    <DeliveryEditor
                      root={root + "/" + id}
                      row={cue}
                      lines={rows}
                      change={(changes) =>
                        apply(setDelivery(movieDocument(draft, anime), changes))
                      }
                    />
                  )}
                  <div className="row gap wrap">
                    <Button
                      disabled={project.scenes.some(
                        (s) => s.start === cue.start,
                      )}
                      onClick={() => {
                        const scenes = [
                          ...project.scenes,
                          {
                            id: crypto.randomUUID().replaceAll("-", ""),
                            start: cue.start,
                            summary: "",
                          },
                        ].sort((a, b) => a.start - b.start);
                        meta({ scenes });
                        sceneAt(scenes.findIndex((s) => s.start === cue.start));
                      }}
                    >
                      {t("mv_scene_start")}
                    </Button>
                    {!cue.recording && (
                      <>
                        <Field label={t("mv_boundary")}>
                          <input
                            type="number"
                            step=".01"
                            min={cue.start}
                            max={cue.end}
                            value={cut}
                            onChange={(e) => setCut(e.target.value)}
                          />
                        </Field>
                        <Button
                          disabled={!(+cut > cue.start && +cut < cue.end)}
                          onClick={async () => {
                            if (!(await ask(t("mv_divide_warn")))) return;
                            apply(
                              divideCue(
                                movieDocument(draft, anime),
                                index - 1,
                                +cut,
                              ),
                            );
                            setCut("");
                          }}
                        >
                          {t("mv_divide")}
                        </Button>
                      </>
                    )}
                  </div>
                  <div className="row gap wrap">
                    <Button onClick={() => move("assign")}>
                      {t("mv_assign")} · {actor.name}
                    </Button>
                    <Field label={t("mv_new")}>
                      <input
                        value={newName}
                        maxLength={80}
                        onChange={(e) => name(e.target.value)}
                      />
                    </Field>
                    <Button
                      disabled={!newName.trim()}
                      onClick={() => run(() => move("split"))}
                    >
                      {t("mv_split")}
                    </Button>
                    {!cue.recording && (
                      <Button
                        onClick={() => {
                          const doc = movieDocument(draft, anime);
                          apply(regenerate(doc, null, doc.lines[index - 1].id));
                        }}
                      >
                        {t("mv_regen")} · {cue.generation || 0}
                      </Button>
                    )}
                  </div>
                </>
              )}
            </details>
          )}
        </>
      )}
    </Card>
  );
}
