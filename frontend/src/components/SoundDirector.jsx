import { FiMusic, FiRefreshCw, FiSave, FiSliders } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import { Field, Select, Toggle, useToast } from "./ui.jsx";

const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");
const STEMS = ["dialogue", "narration", "music", "ambience", "sfx", "foley"];

/** AI Sound Director: run the automatic sound design, then edit each scene's audio timeline (tracks, effects, mix). */
export default function SoundDirector({ pid, version, quality, busy, stamp, onRun }) {
  const { t } = useI18n();
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(null);
  const load = useCallback(() => {
    api(`/api/movie-projects/${pid}/storyboards/${version}/sound`)
      .then(setData)
      .catch(() => setData(null));
  }, [pid, version]);
  useEffect(() => {
    load();
  }, [load, stamp]);
  const scenes = data?.scenes || [];
  return (
    <div className="card" style={{ marginTop: 12 }}>
      <h3>
        <FiMusic aria-hidden="true" /> {t("sd_title")}
      </h3>
      <p className="muted">{t("sd_note")}</p>
      <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
        <button className="btn primary" disabled={busy} onClick={() => onRun(`storyboards/${version}/sound`, { quality })}>
          <FiSliders aria-hidden="true" /> {scenes.length ? t("sd_run_again") : t("sd_run")}
        </button>
        {scenes.some((s) => s.edited) && (
          <button className="btn" disabled={busy} onClick={() => onRun(`storyboards/${version}/sound`, { quality, reset: true })}>
            {t("sd_reset")}
          </button>
        )}
      </div>
      {scenes.length > 0 && (
        <table className="table" style={{ marginTop: 12, width: "100%" }}>
          <thead>
            <tr>
              <th>{t("sd_scene")}</th>
              <th>{t("sd_status")}</th>
              <th>{t("sd_music")}</th>
              <th>{t("sd_ambience")}</th>
              <th>{t("sd_effects")}</th>
              <th>{t("sd_mix")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {scenes.map((s) => (
              <tr key={s.seq}>
                <td>{s.seq}</td>
                <td>
                  <span className="badge">{t(`sd_st_${s.result.status}`) || s.result.status}</span>
                  {s.edited && <span className="badge">{t("sd_edited")}</span>}
                </td>
                <td>{s.plan.music?.mood}</td>
                <td>{(s.plan.ambience || []).map((a) => a.kind).join(", ")}</td>
                <td>{(s.plan.events || []).filter((e) => !e.mute).length}</td>
                <td>{s.urls.mix && <audio controls preload="none" src={s.urls.mix} style={{ height: 32 }} />}</td>
                <td>
                  <button className="btn" onClick={() => setOpen(open === s.seq ? null : s.seq)} aria-expanded={open === s.seq}>
                    {open === s.seq ? t("sd_close") : t("sd_edit")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {open != null && data && (
        <SceneEditor
          key={`${open}-${stamp}`}
          pid={pid}
          version={version}
          quality={quality}
          scene={scenes.find((s) => s.seq === open)}
          meta={data}
          busy={busy}
          onSaved={load}
          onRun={onRun}
        />
      )}
    </div>
  );
}

function SceneEditor({ pid, version, quality, scene, meta, busy, onSaved, onRun }) {
  const { t } = useI18n();
  const toast = useToast();
  const [plan, setPlan] = useState(scene?.plan);
  if (!scene || !plan) return null;
  const base = `/api/movie-projects/${pid}/storyboards/${version}/sound/${scene.seq}`;
  const res = scene.result || {};
  const setTrack = (tr, k, v) => setPlan((p) => ({ ...p, tracks: { ...p.tracks, [tr]: { ...p.tracks[tr], [k]: v } } }));
  const setEvent = (id, k, v) =>
    setPlan((p) => ({ ...p, events: p.events.map((e) => (e.id === id ? { ...e, [k]: v } : e)) }));
  const addEvent = () =>
    setPlan((p) => {
      const n = Math.max(0, ...p.events.map((e) => Number(e.id.slice(1)))) + 1;
      return { ...p, events: [...p.events, { id: `e${n}`, kind: "whoosh", start: 0.5, duration: null, gain_db: -6, pan: 0, mute: false, why: t("sd_added") }] };
    });
  async function save(mixAfter) {
    try {
      await api(base, {
        method: "PUT",
        json: {
          tracks: Object.fromEntries(
            Object.entries(plan.tracks).map(([k, v]) => [k, { gain_db: Number(v.gain_db), mute: !!v.mute, solo: !!v.solo }]),
          ),
          events: plan.events.map((e) => ({
            id: e.id,
            kind: e.kind,
            start: Number(e.start),
            duration: e.duration ? Number(e.duration) : null,
            gain_db: Number(e.gain_db),
            pan: Number(e.pan || 0),
            mute: !!e.mute,
          })),
          music_mood: plan.music.mood,
          ambience: (plan.ambience || []).map((a) => a.kind),
        },
      });
      toast(t("sd_saved"));
      onSaved();
      if (mixAfter) onRun(`storyboards/${version}/sound`, { quality, seqs: [scene.seq] });
    } catch (e) {
      toast(String(e.message || e));
    }
  }
  const regen = (json) => onRun(`storyboards/${version}/sound/${scene.seq}/regenerate`, { quality, ...json });
  const ambience = new Set((plan.ambience || []).map((a) => a.kind));
  const toggleAmb = (k) =>
    setPlan((p) => {
      const has = (p.ambience || []).some((a) => a.kind === k);
      const next = has ? p.ambience.filter((a) => a.kind !== k) : [...(p.ambience || []), { kind: k, gain_db: -2 }];
      return { ...p, ambience: next.slice(0, 4) };
    });
  return (
    <div style={{ marginTop: 12 }}>
      <h4>{fill(t("sd_scene_n"), { n: scene.seq })} · {res.seconds} s</h4>
      {res.issues?.length > 0 && (
        <ul className="muted">
          {res.issues.map((i, k) => (
            <li key={k}>
              {i.type}: {i.detail}
            </li>
          ))}
        </ul>
      )}
      {res.attempts?.some((a) => a.repairs?.length) && (
        <p className="muted">
          {t("sd_repairs")}: {res.attempts.flatMap((a) => a.repairs || []).join("; ")}
        </p>
      )}
      <table className="table" style={{ width: "100%" }}>
        <thead>
          <tr>
            <th>{t("sd_track")}</th>
            <th>{t("sd_wave")}</th>
            <th>{t("sd_volume")}</th>
            <th>{t("sd_mute")}</th>
            <th>{t("sd_solo")}</th>
            <th>{t("sd_listen")}</th>
          </tr>
        </thead>
        <tbody>
          {STEMS.map((tr) => (
            <tr key={tr}>
              <td>{t(`sd_tr_${tr}`)}</td>
              <td>
                {scene.urls[`${tr}_wave`] && (
                  <img src={`${scene.urls[`${tr}_wave`]}?t=${res.at}`} alt={fill(t("sd_wave_of"), { tr: t(`sd_tr_${tr}`) })} style={{ width: 300, height: 30 }} />
                )}
              </td>
              <td>
                <input
                  type="range"
                  min="-40"
                  max="6"
                  step="1"
                  aria-label={`${t(`sd_tr_${tr}`)} ${t("sd_volume")}`}
                  value={plan.tracks[tr]?.gain_db ?? 0}
                  onChange={(e) => setTrack(tr, "gain_db", Number(e.target.value))}
                />{" "}
                {plan.tracks[tr]?.gain_db} dB
              </td>
              <td>
                <Toggle checked={!!plan.tracks[tr]?.mute} onChange={(v) => setTrack(tr, "mute", v)} label="" />
              </td>
              <td>
                <Toggle checked={!!plan.tracks[tr]?.solo} onChange={(v) => setTrack(tr, "solo", v)} label="" />
              </td>
              <td>{scene.urls[tr] && <audio controls preload="none" src={`${scene.urls[tr]}?t=${res.at}`} style={{ height: 30 }} />}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row" style={{ flexWrap: "wrap", gap: 12, marginTop: 8 }}>
        <Field label={t("sd_music")}>
          <Select
            value={plan.music.mood}
            onChange={(m) => setPlan((p) => ({ ...p, music: { ...p.music, mood: m } }))}
            options={[...meta.moods, "none"].map((m) => ({ value: m, label: m }))}
          />
        </Field>
        <button className="btn" disabled={busy} onClick={() => regen({ what: "music" })}>
          <FiRefreshCw aria-hidden="true" /> {t("sd_regen_music")}
        </button>
      </div>
      <fieldset style={{ marginTop: 8 }}>
        <legend>{t("sd_ambience")}</legend>
        <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
          {meta.ambience_kinds.map((k) => (
            <Toggle key={k} checked={ambience.has(k)} onChange={() => toggleAmb(k)} label={k} />
          ))}
        </div>
      </fieldset>
      <h4>{t("sd_dialogue")}</h4>
      <table className="table" style={{ width: "100%" }}>
        <tbody>
          {plan.dialogue.map((d) => (
            <tr key={d.i}>
              <td>
                {d.start.toFixed(2)}–{d.end.toFixed(2)} s
              </td>
              <td>{d.who}</td>
              <td lang="km">{d.text}</td>
              <td>
                {d.emotion} · {d.speed} · {d.energy}
              </td>
              <td>{d.voice}</td>
              <td>
                {d.voice === "saved VoxCPM2 voice" && (
                  <button className="btn" disabled={busy} onClick={() => regen({ what: "dialogue", line: d.i })}>
                    {t("sd_regen_line")}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>{t("sd_effects")}</h4>
      <table className="table" style={{ width: "100%" }}>
        <thead>
          <tr>
            <th>{t("sd_kind")}</th>
            <th>{t("sd_start")}</th>
            <th>{t("sd_length")}</th>
            <th>{t("sd_volume")}</th>
            <th>{t("sd_mute")}</th>
            <th>{t("sd_why")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {plan.events.map((e) => (
            <tr key={e.id}>
              <td>
                <Select value={e.kind} onChange={(k) => setEvent(e.id, "kind", k)} options={meta.event_kinds.map((k) => ({ value: k, label: k }))} />
              </td>
              <td>
                <input type="number" min="0" step="0.05" style={{ width: 80 }} aria-label={t("sd_start")} value={e.start}
                  onChange={(x) => setEvent(e.id, "start", x.target.value)} />
              </td>
              <td>
                <input type="number" min="0" step="0.1" style={{ width: 70 }} aria-label={t("sd_length")} value={e.duration ?? ""}
                  onChange={(x) => setEvent(e.id, "duration", x.target.value || null)} />
              </td>
              <td>
                <input type="number" min="-60" max="12" step="1" style={{ width: 70 }} aria-label={t("sd_volume")} value={e.gain_db}
                  onChange={(x) => setEvent(e.id, "gain_db", x.target.value)} />
              </td>
              <td>
                <Toggle checked={!!e.mute} onChange={(v) => setEvent(e.id, "mute", v)} label="" />
              </td>
              <td className="muted">{e.why}</td>
              <td>
                <button className="btn" disabled={busy || !scene.plan.events.some((x) => x.id === e.id)} onClick={() => regen({ what: "sfx", event: e.id })}>
                  {t("sd_regen_sfx")}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row" style={{ flexWrap: "wrap", gap: 8, marginTop: 8 }}>
        <button className="btn" onClick={addEvent}>
          {t("sd_add_effect")}
        </button>
        <button className="btn" onClick={() => save(false)}>
          <FiSave aria-hidden="true" /> {t("sd_save")}
        </button>
        <button className="btn primary" disabled={busy} onClick={() => save(true)}>
          {t("sd_mix_again")}
        </button>
        <button className="btn" disabled={busy} onClick={() => regen({ what: "automix" })}>
          {t("sd_automix")}
        </button>
      </div>
      <p className="muted">{t("sd_honest")}</p>
    </div>
  );
}
