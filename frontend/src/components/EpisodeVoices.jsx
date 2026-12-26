import { useState } from "react";
import { api, isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { JobPanel, useJob } from "./JobPanel.jsx";
import { Button, Card } from "./kit.jsx";
import { ErrorBox, Field, Toggle } from "./ui.jsx";

export default function EpisodeVoices({ draft, authorized, update, addPreset, busy, wait }) {
  const { t } = useI18n();
  const [chosen, choose] = useState("");
  const [statement, describe] = useState("");
  const [consent, confirmVoice] = useState(false);
  const [isolate, separate] = useState(false);
  const [error, fail] = useState("");
  const { job } = useJob(draft.voiceJob);
  const turns = draft.lines.map(({ start, end, speaker }) => ({ start, end, speaker: speaker || "" }));
  const characters = [...new Set(turns.map(x => x.speaker).filter(s => s.trim()))];
  const character = characters.includes(chosen) ? chosen : "";
  const result = job?.status === "done" ? job.result : null;
  const current = result && job.params.asset_id === draft.asset_id && job.params.audio_index === (draft.audio_index || 0)
    && job.params.turns.length === turns.length && turns.every((row, i) => {
      const old = job.params.turns[i];
      return row.start === old.start && row.end === old.end && row.speaker === old.speaker;
    });
  const locked = busy || isActive(job);
  async function prepare(reference) {
    fail("");
    wait(true);
    try {
      const json = { asset_id: draft.asset_id, audio_index: draft.audio_index || 0, authorized, turns, permission_project: draft.movie?.id || null };
      if (reference) Object.assign(json, { character, consent, statement, isolate });
      const created = await api("/api/assistant/anime/voices", { method: "POST", json });
      update({ voiceJob: created.id });
      confirmVoice(false);
      describe("");
    } catch (e) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  function suggestions() {
    const lines = draft.lines.map((line, i) => {
      const label = result.labels[i];
      if (!label || line.speaker?.trim() || line.preset || line.recording) return line;
      return { ...line, speaker: "S" + label };
    });
    update({ lines, voiceJob: null });
    confirmVoice(false);
    describe("");
    choose("");
  }
  async function save() {
    if (!(await ask(t("av_confirm") + " " + result.character))) return;
    wait(true);
    fail("");
    try {
      const json = { name: result.character, engine: "voxcpm", lang: "km", consent: true,
        consent_statement: job.params.statement, ref_asset_id: result.reference, use_original_reference: true };
      const preset = await api("/api/voices/presets", { method: "POST", json });
      addPreset(preset);
      update({ voiceJob: null, lines: draft.lines.map(line => line.speaker === result.character && !line.recording
        ? { ...line, preset: preset.id, fromVideo: true } : line) });
      choose("");
      confirmVoice(false);
    } catch (e) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  return <Card title={t("av_title")}>
    <div className="stack">
      <p className="muted">{t("av_hint")}</p>
      <Button variant="secondary" disabled={locked || !authorized || !turns.length} onClick={() => prepare(false)}>{t("av_detect")}</Button>
      {draft.voiceJob && <JobPanel key={draft.voiceJob} id={draft.voiceJob} />}
      {result && !current && <p role="alert">{t("av_stale")}</p>}
      {current && result.labels && <>
        <p>{t(result.method === "pitch" ? "av_pitch" : "av_estimate")}</p>
        <p>{Object.entries(result.labels).map(([i, n]) => "#" + (+i + 1) + " → S" + n).join(" · ") || t("av_empty")}</p>
        <Button disabled={!Object.keys(result.labels).length} onClick={suggestions}>{t("av_apply")}</Button>
      </>}
      {current && result.reference && <>
        <strong>{result.character} · {result.duration}s · {result.lines.map(n => "#" + n).join(", ")}</strong>
        <audio controls preload="metadata" aria-label={t("av_listen")} src={`/api/assets/${result.reference}/content`} />
        <p>{t("av_listen")}</p>
        <Button onClick={save}>{t("av_assign")}</Button>
      </>}
      <Field label={t("an_speaker")}>
        <select value={character} onChange={e => { choose(e.target.value); confirmVoice(false); describe(""); }}>
          <option value="">{t("av_pick")}</option>
          {characters.map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </Field>
      {character && <>
        <Toggle label={t("av_isolate")} checked={isolate} onChange={separate} />
        <Field label={t("av_statement")}><textarea value={statement} maxLength={500} onChange={e => describe(e.target.value)} /></Field>
        <Toggle label={t("av_rights") + " " + character} checked={consent} onChange={confirmVoice} />
        <Button disabled={locked || !authorized || !consent || statement.trim().length < 20} onClick={() => prepare(true)}>
          {t("av_prepare")}
        </Button>
      </>}
      <ErrorBox error={error} />
    </div>
  </Card>;
}
