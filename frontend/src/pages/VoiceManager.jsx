import { usePermissions } from "../lib/permissions.js";
import ProjectPermissions from "../components/ProjectPermissions.jsx";
import { useState } from "react";
import { LuLock, LuLockOpen, LuMic, LuRefreshCw, LuWand } from "react-icons/lu";
import { api, fmtDate, fmtTime, isActive } from "../api.js";
import { Badge, Button, Card, DataTable, EmptyState, Loaded, PageHead } from "../components/kit.jsx";
import { ErrorBox, Field, Progress, Select, Toggle, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";

const projects = "/api/assistant/dubbing-projects";
const KINDS = { stock: "warn", designed: "ok", cloned: "ok", recording: "", missing: "bad", none: "bad" };
const STATES = { ready: "ok", failed: "bad", untranslated: "warn", uncast: "warn", outdated: "warn", waiting: "", empty: "" };
const PAGE = 50;

/** The player loads its sound only after a click: a film has thousands of lines. */
function Sound({ label, src }) {
  const [open, setOpen] = useState(false);
  return open ? (
    <Field label={label}><audio controls autoPlay src={src} /></Field>
  ) : (
    <Button small variant="secondary" onClick={() => setOpen(true)}>{label}</Button>
  );
}

function Traits({ x }) {
  const { t } = useI18n();
  const facts = [
    x.pitch_hz && t("vm_hz", { n: x.pitch_hz }),
    x.pitch_spread != null && t("vm_moves", { n: x.pitch_spread }),
    x.pace && t("vm_pace", { n: x.pace }),
    x.level != null && t("vm_level", { n: x.level > 0 ? `+${x.level}` : x.level }),
  ].filter(Boolean);
  const moods = Object.keys(x.moods).map((m) => t(`mv_e_${m}`)).join(", ");
  return (
    <p className="muted small">
      {t("vm_measured")}: {facts.join(" · ") || t("vm_unmeasured")}
      {moods && ` · ${t("vm_moods")}: ${moods}`}
    </p>
  );
}

function Versions({ actor, entry, files, job, busy, choose }) {
  const { t } = useI18n();
  return (
    <ol className="dp-queue">
      {entry.versions.map((v, i) => {
        const facts = [
          v.pitch_hz && t("vm_hz", { n: v.pitch_hz }),
          v.shift != null && t("vm_shift", { n: v.shift > 0 ? `+${v.shift}` : v.shift }),
          v.clear != null && t("vm_clear", { n: Math.round(v.clear * 100) }),
          v.nearest_name && t("vm_near", { name: v.nearest_name, n: v.nearest }),
        ].filter(Boolean);
        return (
          <li key={v.file}>
            <div className="row gap wrap">
              <strong>{t("vm_version", { n: i + 1 })}</strong>
              {entry.best === i && <Badge tone="ok">{t("vm_best")}</Badge>}
              <span className="small" lang="en">{v.design}</span>
            </div>
            <span className="muted small">{facts.join(" · ")}</span>
            <div className="row gap wrap">
              <Sound label={`${t("vm_play_voice")} ${i + 1}`} src={files[v.file]} />
              <Button small disabled={busy || actor.locked} onClick={() => choose({ job, version: i })}>{t("vm_use")}</Button>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** The cleanest original speech of the character, for listening beside the Khmer voice. It never becomes a voice by itself. */
function References({ root }) {
  const { t } = useI18n();
  const [found, show] = useState(null);
  const [busy, wait] = useState(false);
  const [error, fail] = useState(null);
  async function look() {
    wait(true);
    fail(null);
    try {
      show(await api(root.url + "/references"));
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  return (
    <div className="stack">
      <div className="row gap wrap">
        <Button small variant="secondary" disabled={busy} onClick={look}>{t(busy ? "vm_ref_busy" : "vm_ref_find")}</Button>
        {found && <span className="small">{found.measured ? t("vm_ref_found", { good: found.good, n: found.measured }) : t("vm_ref_none")}</span>}
      </div>
      <ErrorBox error={error} />
      {found?.references.map((r) => (
        <div key={r.cue} className="row gap wrap">
          <span className="small">{fmtTime(r.start)} · {r.seconds} s · {t("vm_ref_clean", { n: Math.round(r.clean_db) })}{r.likeness != null && <> · {t("vm_ref_like", { n: r.likeness })}</>}</span>
          {r.problems.map((p) => <Badge key={p} tone="warn">{t(`vm_rp_${p}`)}</Badge>)}
          <Sound label={t("vm_play_clean")} src={`${root.base}/cast/clean/${r.cue}.mp3`} />
        </div>
      ))}
      {found?.measured > 0 && <p className="muted small">{t("vm_ref_rights")}</p>}
    </div>
  );
}

function Actor({ id, x, d, rights, need, busy, act }) {
  const { t } = useI18n();
  const [own, describe] = useState("");
  const root = `${projects}/${id}`;
  const entry = d.job?.characters[x.id];
  const working = busy || isActive(d.job);
  const change = async (json) =>
    (await ask(t("vm_change_sure", { name: x.name }))) && act(() => api(`${root}/cast/${x.id}`, { method: "PUT", json }));
  return (
    <Card title={x.name} className="vc-actor" actions={
      <Button small variant="ghost" icon={x.locked ? LuLockOpen : LuLock} disabled={working || (!x.locked && x.kind === "stock")}
        onClick={() => act(() => api(`${root}/cast/${x.id}`, { method: "PUT", json: { locked: !x.locked } }))}>
        {t(x.locked ? "vm_unlock" : "vm_lock")}
      </Button>}>
      <div className="stack">
        <div className="row gap wrap">
          {x.face && <img className="vc-face" src={`${root}/recognition/${x.face}`} alt="" width="48" height="60" loading="lazy" />}
          <Badge tone={KINDS[x.kind]}>{t(`vm_k_${x.kind}`)}</Badge>
          <span>{[x.preset_name, x.provider].filter(Boolean).join(" · ")}</span>
          <span className="muted small">{t("vm_lines", { n: x.lines, ready: x.ready })}</span>
          {x.failed > 0 && <Badge tone="bad">{t("vm_fail", { n: x.failed })}</Badge>}
          {x.to_listen > 0 && <Badge tone="warn">{t("vm_flagged", { n: x.to_listen })}</Badge>}
        </div>
        {x.design && <p className="small" lang="en">{x.design}</p>}
        {x.kind === "cloned" && <p className="small">{t("vm_permission")} · {x.consent}</p>}
        <Traits x={x.traits} />
        {x.wrong_register && <p className="small" role="alert">{t("vm_register", { n: Math.round(x.voice_hz) })}</p>}
        {x.consistency && <p className="muted small">{t("vm_steady", { m: x.consistency.median, l: x.consistency.lowest, n: x.consistency.takes })}</p>}
        {["designed", "cloned"].includes(x.kind) && <div><Sound key={x.voice} label={t("vm_play_voice")} src={`${root}/cast/${x.id}/voice.wav?v=${x.voice}`} /></div>}
        <References key={x.id} root={{ url: `${root}/cast/${x.id}`, base: root }} />
        {x.examples.map((e) => (
          <div key={e.cue} className="stack">
            <span className="small">{fmtTime(e.start)} · <span lang="km">{e.text}</span></span>
            <div className="row gap wrap">
              <Sound label={t("vm_play_original")} src={`${root}/cast/original/${e.cue}.mp3`} />
              {e.finished
                ? <Sound key={e.finished} label={t("vm_play_khmer")} src={`${root}/review/${e.cue}/khmer.mp3?job=${e.finished}`} />
                : <span className="muted small">{t("vm_no_khmer")}</span>}
            </div>
          </div>
        ))}
        <details open={!!entry && entry.before === x.voice && !entry.preset}>
          <summary>{t("vm_versions")}</summary>
          <div className="stack">
            {entry && <Versions actor={x} entry={entry} files={d.job.files} job={d.job.id} busy={working} choose={change} />}
            <div>
              <Button small variant="secondary" icon={LuWand} disabled={working || x.locked || !rights || !d.voxcpm}
                onClick={() => act(() => api(`${root}/cast`, { method: "POST", json: { authorized: rights, characters: [x.id] } }), t("vm_started"))}>
                {t("vm_make")}
              </Button>
            </div>
            <Field label={t("vm_saved")}>
              <select value={x.voice} disabled={working || x.locked} onChange={(e) => change({ voice: e.target.value })}>
                {!d.presets.some((p) => p.id === x.voice) && x.kind !== "stock" && <option value={x.voice}>{x.preset_name || "-"}</option>}
                {d.presets.map((p) => <option key={p.id} value={p.id}>{p.name}{p.cloned ? ` (${t("vm_cloned")})` : ""}</option>)}
                {["Sreymom", "Piseth"].map((v) => <option key={v} value={x.kind === "stock" && x.preset_name === v ? x.voice : v}>{t("vm_edge", { name: v })}</option>)}
              </select>
            </Field>
            <Field label={t("vm_own")} hint={t("vm_own_help")}>
              <input lang="en" maxLength={300} value={own} disabled={working || x.locked} onChange={(e) => describe(e.target.value)} />
            </Field>
            <div>
              <Button small variant="secondary" disabled={working || x.locked || own.trim().length < 8} onClick={async () => (await change({ design: own })) && describe("")}>{t("vm_own_use")}</Button>
            </div>
          </div>
        </details>
        {x.history.length > 0 && (
          <details>
            <summary>{t("vm_history")}</summary>
            <ul>{x.history.map((h) => <li key={h.at} className="small">{fmtDate(h.at)} · {h.name || t("vm_k_missing")}</li>)}</ul>
          </details>
        )}
        <div>
          <Button small variant="secondary" icon={LuRefreshCw} disabled={working || !rights || x.ready === x.lines}
            onClick={async () => (await ask(t("vm_speak_sure", { name: x.name }))) &&
              act(async () => {
                const stock = x.kind === "stock";
                if (stock && !(await need("speech"))) throw new Error(t("perm_first"));
                await api(`${root}/voices`, { method: "POST", json: { character: x.id, authorized: rights, online_voice: stock } });
              }, t("vm_speak"))}>
            {t("vm_speak")}
          </Button>
        </div>
      </div>
    </Card>
  );
}

function Lines({ id }) {
  const { t } = useI18n();
  const live = useLive(`${projects}/${id}/cast/lines`, 30000);
  const [kind, only] = useState("");
  const [page, turn] = useState(0);
  return (
    <Loaded live={live}>
      {(d) => {
        const rows = d.lines.filter((x) => !kind || x.kind === kind);
        return (
          <div className="stack">
            <p className="muted small">{t("vm_report_help")}</p>
            <Field label={t("vm_voice")}>
              <Select value={kind} onChange={(v) => { only(v); turn(0); }}
                options={[{ value: "", label: `${t("vm_all")} (${d.lines.length})` }, ...Object.entries(d.kinds).map(([k, n]) => ({ value: k, label: `${t(`vm_k_${k}`)} (${n})` }))]} />
            </Field>
            <DataTable label={t("vm_report")} rows={rows.slice(page * PAGE, (page + 1) * PAGE)} columns={[
              { key: "start", label: t("vm_time"), render: (x) => fmtTime(x.start) },
              { key: "speaker", label: t("vm_who") },
              { key: "provider", label: t("vm_provider"), render: (x) => <>{x.provider || "-"}<br /><span className="muted small">{x.model}</span></> },
              { key: "voice", label: t("vm_voice"), render: (x) => <><Badge tone={KINDS[x.kind]}>{t(`vm_k_${x.kind}`)}</Badge> {x.preset_name}</> },
              { key: "state", label: t("vm_state"), render: (x) => <><Badge tone={STATES[x.state]}>{t(`mv_s_${x.state}`)}</Badge>{x.detail && <><br /><span className="small">{x.detail}</span></>}</> },
              { key: "copy", label: t("vm_copy"), render: (x) => t(!x.in_copy ? "vm_copy_no" : x.copy_is_current ? "vm_copy_yes" : "vm_copy_old") },
            ]} />
            {rows.length > PAGE && (
              <div className="row gap">
                <Button small variant="secondary" disabled={!page} onClick={() => turn(page - 1)}>{t("back")}</Button>
                <span>{page + 1} / {Math.ceil(rows.length / PAGE)}</span>
                <Button small variant="secondary" disabled={(page + 1) * PAGE >= rows.length} onClick={() => turn(page + 1)}>{t("next")}</Button>
              </div>
            )}
          </div>
        );
      }}
    </Loaded>
  );
}

function Film({ id }) {
  const { t } = useI18n();
  const toast = useToast();
  const live = useLive(`${projects}/${id}/cast`, (d) => (isActive(d?.job) ? 4000 : 20000));
  const { media: rights, need } = usePermissions(id);
  const [busy, wait] = useState(false);
  const [error, fail] = useState(null);
  const [report, show] = useState(false);
  async function act(fn, done) {
    wait(true);
    fail(null);
    try {
      await fn();
      if (done) toast(done);
      live.refresh();
      return true;
    } catch (e) {
      fail(e);
      return false;
    } finally {
      wait(false);
    }
  }
  return (
    <Loaded live={live}>
      {(d) => {
        const open = d.characters.filter((x) => !x.locked && !["designed", "cloned"].includes(x.kind)).length;
        const facts = [
          ["vm_characters", d.totals.characters],
          ["vm_voices", d.totals.voices],
          ["vm_stock", t("vm_of", { n: d.totals.stock_lines, all: d.totals.lines })],
          ["vm_locked", d.totals.locked],
        ];
        return (
          <div className="stack">
            <Card>
              <div className="stack">
                <dl className="dp-facts">{facts.map(([k, v]) => <div key={k}><dt>{t(k)}</dt><dd>{v}</dd></div>)}</dl>
                <ProjectPermissions project={id} />
                {!d.voxcpm && <p className="warn small">{t("vm_off")}</p>}
                {open > 0 && (
                  <div className="stack">
                    <div>
                      <Button icon={LuWand} disabled={busy || isActive(d.job) || !rights || !d.voxcpm}
                        onClick={() => act(() => api(`${projects}/${id}/cast`, { method: "POST", json: { authorized: rights } }), t("vm_started"))}>
                        {t("vm_design_all", { n: open })}
                      </Button>
                    </div>
                    <p className="muted small">{t("vm_design_help")}</p>
                  </div>
                )}
                {isActive(d.job) && <div role="status"><Progress value={d.job.progress} label={d.job.message || t("queued")} /></div>}
                <ErrorBox error={error || (d.job?.status === "failed" ? { message: d.job.error } : null)} />
                <p className="muted small">{t("vm_limits")}</p>
              </div>
            </Card>
            <Card title={t("vm_alike")}>
              {d.alike.length
                ? <ul>{d.alike.slice(0, 30).map((x) => <li key={x.a + x.b}>{t("vm_alike_row", { a: x.names[0], b: x.names[1], n: x.likeness })}</li>)}</ul>
                : <p>{t("vm_alike_none")}</p>}
              <p className="muted small">{t("vm_alike_help", { n: d.compared, limit: d.threshold })}</p>
            </Card>
            <div className="vc-grid">
              {d.characters.map((x) => <Actor key={x.id} id={id} x={x} d={d} rights={rights} need={need} busy={busy} act={act} />)}
            </div>
            <Card title={t("vm_report")}>
              <details onToggle={(e) => show(e.currentTarget.open)}>
                <summary>{t("vm_report")}</summary>
                {report && <Lines id={id} />}
              </details>
            </Card>
          </div>
        );
      }}
    </Loaded>
  );
}

/** One lasting voice per character of a film: listen, compare, choose, lock. */
export default function VoiceManager({ id }) {
  const { t } = useI18n();
  const live = useLive(projects, 20000);
  return (
    <>
      <PageHead title={t("n_voicecast")} text={t("vm_intro")} />
      <Loaded live={live} isEmpty={(d) => !d.length} empty={<EmptyState icon={LuMic} title={t("vm_none")} />}>
        {(rows) => (
          <div className="stack">
            <Field label={t("vm_film")}>
              <Select value={id || ""} onChange={(v) => { location.hash = `/voicecast${v ? `/${v}` : ""}`; }}
                options={[{ value: "", label: t("vm_pick") }, ...rows.map((x) => ({ value: x.id, label: x.title }))]} />
            </Field>
            {id && <Film key={id} id={id} />}
          </div>
        )}
      </Loaded>
    </>
  );
}
