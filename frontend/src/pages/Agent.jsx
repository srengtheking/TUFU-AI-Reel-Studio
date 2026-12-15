import { FiOctagon, FiPause, FiPlay } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ErrorBox, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

const CLS = { running: "done", paused: "queued", stopped: "failed" };

export function AgentPanel() {
  const { t } = useI18n();
  const toast = useToast();
  const [s, setS] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(
    () => api("/api/agent").then(setS).catch(setError),
    [],
  );
  useEffect(() => {
    load();
    const h = setInterval(load, 15000);
    return () => clearInterval(h);
  }, [load]);
  const set = async (mode) => {
    let reason = "";
    if (mode !== "running") {
      const stop = mode === "stopped";
      reason = await ask(stop ? t("ag_stop_confirm") : t("ag_pause"), {
        danger: stop,
        input: { label: t("ag_reason") },
      });
      if (reason === null) return;
    }
    setBusy(true);
    try {
      const r = await api("/api/agent/mode", {
        method: "POST",
        json: { mode, reason },
      });
      if (r.effects && mode === "stopped")
        toast(
          `${t("ag_stopped_msg")}: ${r.effects.renders_cancelled} / ${r.effects.uploads_cancel_requested}`,
        );
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const release = async (id) => {
    try {
      await api(`/api/agent/runs/${id}/release`, { method: "POST" });
      toast(t("ag_released"));
      load();
    } catch (e) {
      toast(e.message, "error");
    }
  };
  if (!s) return <ErrorBox error={error} />;
  return (
    <section className="card">
      <div className="row between wrap">
        <h2>
          {t("ag_title")}{" "}
          <span className={`chip ${CLS[s.mode]}`}>
            {t(`ag_mode_${s.mode}`)}
          </span>
        </h2>
        <div className="row gap wrap">
          {s.mode !== "running" && (
            <button onClick={() => set("running")} disabled={busy}>
              <FiPlay aria-hidden="true" /> {t("ag_resume")}
            </button>
          )}
          {s.mode === "running" && (
            <button
              className="ghost"
              onClick={() => set("paused")}
              disabled={busy}
            >
              <FiPause aria-hidden="true" /> {t("ag_pause")}
            </button>
          )}
          {s.mode !== "stopped" && (
            <button
              className="danger"
              onClick={() => set("stopped")}
              disabled={busy}
            >
              <FiOctagon aria-hidden="true" /> {t("ag_stop")}
            </button>
          )}
        </div>
      </div>
      <p className="small muted">
        {t(`ag_mode_${s.mode}_d`)}
        {s.reason ? ` · ${s.reason}` : ""}
        {s.since ? ` · ${fmtDate(s.since)}` : ""}
      </p>
      <p className="small">
        {t("ag_today")}: {s.generated_today} / {s.daily_limit || "∞"} ·{" "}
        {t("ag_schedules")}: {s.schedules.enabled}/{s.schedules.total} ·{" "}
        {t("ag_waiting")}: {s.publish.awaiting_your_approval} ·{" "}
        {t("ag_upload_queue")}: {s.publish.approved_waiting_to_upload} ·{" "}
        {s.auto_publish ? t("ag_auto_on") : t("ag_auto_off")} · {s.timezone}
      </p>
      <p className="small muted">{t("ag_gate_d")}</p>
      {s.held.length > 0 && (
        <>
          <h3>
            {t("ag_held")} ({s.held.length})
          </h3>
          <ul className="notes">
            {s.held.map((h) => (
              <li key={h.id} className="row between wrap">
                <span>
                  <strong>{h.topic}</strong>{" "}
                  <span className="small muted">· {h.message}</span>
                  {h.job_id && (
                    <>
                      {" "}
                      · <a href="#/projects">{t("nav_projects")}</a>
                    </>
                  )}
                </span>
                <button className="ghost small" onClick={() => release(h.id)}>
                  {t("ag_release")}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <ErrorBox error={error} />
    </section>
  );
}
