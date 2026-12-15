import {
  LuBot, LuChartColumn, LuCircleCheck, LuClapperboard, LuFileSearch, LuLayoutList, LuMic, LuMusic, LuPause, LuPenLine, LuPlay, LuSearch, LuSend,
  LuSettings2, LuShieldCheck, LuSquare, LuStickyNote, LuWorkflow,
} from "react-icons/lu";
import { useState } from "react";
import { api } from "../api.js";
import { useJob } from "../components/JobPanel.jsx";
import { Badge, Button, Card, EmptyState, ErrorState, PageHead, Skeleton, StatusIndicator } from "../components/kit.jsx";
import { useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { flow } from "../lib/flow.js";
import { useLive } from "../lib/live.js";
import { Health, Trial } from "./Autopilot.jsx";

const NODES = [
  ["research", LuSearch], ["plan", LuLayoutList], ["factcheck", LuFileSearch], ["script", LuPenLine], ["storyboard", LuStickyNote], ["video", LuClapperboard],
  ["voice", LuMic], ["sound", LuMusic], ["qc", LuShieldCheck], ["approval", LuCircleCheck], ["publishing", LuSend], ["analytics", LuChartColumn],
];
const TONE = { failed: "bad", held: "warn", needs_script: "warn", queued: "ok", rendered: "ok" };

export default function ProductionAutopilot() {
  const { t } = useI18n();
  const toast = useToast();
  const live = useLive("/api/master", 6000);
  const approvals = useLive("/api/approvals?limit=100", 15000);
  const [pick, setPick] = useState(null);
  const [busy, setBusy] = useState("");
  const st = live.data;
  const items = st?.items || [];
  const item = items.find((x) => x.id === pick) || items.find((x) => x.steps.some((s) => ["running", "waiting"].includes(s.status))) || items[0];
  const { job } = useJob(item?.job_id || null, 3000);
  if (!st) return <div className="page">{live.error ? <ErrorState error={live.error} onRetry={live.refresh} /> : <Skeleton rows={6} height={28} />}</div>;

  const approval = item?.job_id && (approvals.data?.items || []).find((a) => a.video_job_id === item.job_id);
  const states = flow(st, item, item?.job_id === job?.id ? job : null, approval);
  const mode = st.agent_state.mode;
  const idle = t(st.config.enabled ? "ma_no_run_yet" : "ma_not_started");
  const act = async (name, path, json, msg) => {
    setBusy(name);
    try {
      const r = await api(path, { method: "POST", json });
      toast(msg || r.note || t("saved"));
      live.refresh();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy("");
    }
  };
  const stop = async () => {
    const reason = await ask(t("ma_stop_reason"), { danger: true, title: t("ma_estop"), action: t("ma_estop"), input: {} });
    if (reason !== null) act("stop", "/api/master/state", { mode: "stopped", reason });
  };
  return (
    <div className="page wide">
      <PageHead title={t("n_autopilot")} text={t("au_intro")}>
        {!st.config.enabled ? (
          <Button icon={LuPlay} busy={busy === "start"} onClick={() => act("start", "/api/master/start", {}, t("ma_started"))}>{t("ma_start")}</Button>
        ) : (
          <Button variant="ghost" icon={LuSquare} busy={busy === "off"} onClick={() => act("off", "/api/master/stop", undefined, t("ma_turned_off"))}>{t("ma_turn_off")}</Button>
        )}
        {mode === "running" ? (
          <Button variant="ghost" icon={LuPause} disabled={!st.config.enabled} onClick={() => act("pause", "/api/master/state", { mode: "paused", reason: "" })}>{t("ma_pause")}</Button>
        ) : (
          <Button variant="ghost" icon={LuPlay} onClick={() => act("resume", "/api/master/state", { mode: "running", reason: "" })}>{t("ma_resume")}</Button>
        )}
        <Button variant="danger" disabled={mode === "stopped"} onClick={stop}>{t("ma_estop")}</Button>
      </PageHead>

      <Card title={t("au_workflow")} icon={LuWorkflow}
        actions={<StatusIndicator tone={st.running ? "ok" : mode === "stopped" ? "bad" : "off"}>{st.config.enabled ? t(`ma_mode_${mode}`) : t("ma_off")}</StatusIndicator>}>
        <p className="muted small">{item ? t("au_showing", { topic: item.topic }) : idle}</p>
        <ol className="workflow" aria-label={t("au_workflow")}>
          {NODES.map(([id, Icon], i) => {
            const s = states[id];
            return (
              <li key={id} className={s.state}>
                <span className="wf-no" aria-hidden="true">{i + 1}</span>
                <span className="wf-icon"><Icon aria-hidden="true" /></span>
                <strong>{t(`au_n_${id}`)}</strong>
                <small>{s.status ? t(`st_${s.status}`) : t(`au_s_${s.state}`)}</small>
                {s.note && <small className="wf-note" title={s.note}>{s.note}</small>}
              </li>
            );
          })}
        </ol>
        <p className="muted small">{t("au_honest")}</p>
      </Card>

      <div className="two-col">
        <Card title={t("au_today")} icon={LuLayoutList} actions={<a href="#/master">{t("nav_master")}</a>}>
          {!items.length ? (
            <EmptyState icon={LuBot} title={t("au_no_items")} text={idle}>
              <a className="button ghost" href="#/master/setup"><LuSettings2 aria-hidden="true" /> {t("au_setup")}</a>
            </EmptyState>
          ) : (
            <ul className="pick-list">
              {items.map((x) => (
                <li key={x.id}>
                  <button type="button" aria-pressed={x.id === item?.id} onClick={() => setPick(x.id)}>
                    <span className="muted small">{x.time}</span>
                    <span className="grow ellipsis">{x.topic}</span>
                    <Badge tone={TONE[x.status]}>{t(`pl_st_${x.status}`)}</Badge>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title={t("au_rules")} icon={LuShieldCheck}>
          <dl className="facts-list">
            <div><dt>{t("au_mode")}</dt><dd>{t(`ma_perm_${st.config.mode}`)}</dd></div>
            <div><dt>{t("ma_target")}</dt><dd>{st.config.daily_target} / {t("ma_day")}</dd></div>
            <div><dt>{t("au_times")}</dt><dd>{st.config.times.join(", ") || "–"}</dd></div>
            <div><dt>{t("ma_held")}</dt><dd>{st.held.length}</dd></div>
            <div><dt>{t("ma_failed7")}</dt><dd>{st.failed.length}</dd></div>
          </dl>
          <p className="muted small">{t(`ma_perm_${st.config.mode}_d`)}</p>
        </Card>
      </div>
      <Trial />
      <Health />
    </div>
  );
}
