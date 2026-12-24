import { useState } from "react";
import { LuPlay, LuRefreshCw, LuServer, LuSquare } from "react-icons/lu";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { refreshLive, useLive } from "../lib/live.js";
import { Button, Card, ErrorState, Skeleton, StatusIndicator } from "./kit.jsx";
import { ErrorBox } from "./ui.jsx";

const PATH = "/api/local-ai";
const NAMES = { comfyui: "ComfyUI", imagegen: "ImageGen", voxcpm: "VoxCPM2" };
const working = (d) => ["waiting", "running"].includes(d?.action?.state);

/** Start and stop ComfyUI, the image and the voice service on Windows, through scripts/host-helper.ps1. */
export default function LocalAI() {
  const { t } = useI18n();
  const { data, error, refresh } = useLive(PATH, (d) =>
    working(d) ? 2000 : 5000,
  );
  const [sending, setSending] = useState(false);
  const [failed, setFailed] = useState(null);
  if (!data)
    return (
      <Card title={t("la_title")} icon={LuServer}>
        {error ? (
          <ErrorState error={error} onRetry={refresh} />
        ) : (
          <Skeleton rows={2} height={36} />
        )}
      </Card>
    );

  const busy = sending || working(data);
  const { action } = data;
  const names = (ids) => ids.map((id) => NAMES[id] || id).join(", ");
  const run = async (what, services) => {
    if (
      what === "stop" &&
      !(await ask(
        t(data.jobs_running ? "la_stop_busy_q" : "la_stop_q", {
          name: names(services),
        }),
        { danger: true, action: t("la_stop") },
      ))
    )
      return;
    setSending(true);
    setFailed(null);
    try {
      await api(PATH, { method: "POST", json: { action: what, services } });
    } catch (e) {
      setFailed(e);
    } finally {
      setSending(false);
      refreshLive(PATH);
    }
  };
  const off = data.services
    .filter((s) => s.installed && !s.running)
    .map((s) => s.id);
  const on = data.services.filter((s) => s.running).map((s) => s.id);
  return (
    <Card
      title={t("la_title")}
      icon={LuServer}
      actions={
        data.helper && (
          <>
            <Button
              small
              variant="success"
              icon={LuPlay}
              disabled={busy || !off.length}
              onClick={() => run("start", off)}
            >
              {t("la_start_all")}
            </Button>
            <Button
              small
              variant="danger"
              icon={LuSquare}
              disabled={busy || !on.length}
              onClick={() => run("stop", on)}
            >
              {t("la_stop_all")}
            </Button>
          </>
        )
      }
    >
      <p className="muted small">{t("la_intro")}</p>
      {!data.helper && (
        <div className="notice local-ai-help" role="status">
          <span>{t("la_no_helper")}</span>
          <code>{data.command}</code>
          <Button small variant="ghost" icon={LuRefreshCw} onClick={refresh}>
            {t("retry")}
          </Button>
        </div>
      )}
      {data.helper &&
        data.services.map((s) => (
          <div className="local-ai-row" key={s.id}>
            <div>
              <strong>{NAMES[s.id]}</strong>
              <small className="muted">
                {t(`la_${s.id}`)}
                {!s.used_by_studio && ` ${t("la_not_used")}`}
              </small>
            </div>
            <StatusIndicator tone={s.running ? "ok" : "off"}>
              {t(
                s.running
                  ? "la_running"
                  : s.installed
                    ? "la_stopped"
                    : "la_missing",
              )}
            </StatusIndicator>
            {s.running ? (
              <Button
                small
                variant="danger"
                icon={LuSquare}
                disabled={busy}
                aria-label={`${t("la_stop")} ${NAMES[s.id]}`}
                onClick={() => run("stop", [s.id])}
              >
                {t("la_stop")}
              </Button>
            ) : (
              <Button
                small
                variant="success"
                icon={LuPlay}
                disabled={busy || !s.installed}
                aria-label={`${t("la_start")} ${NAMES[s.id]}`}
                onClick={() => run("start", [s.id])}
              >
                {t("la_start")}
              </Button>
            )}
          </div>
        ))}
      {data.helper && ["start", "stop"].includes(action?.action) && (
        <p
          className={action.state === "failed" ? "warn" : "muted small"}
          role="status"
        >
          {t(
            `la_${action.action}_${action.state === "waiting" ? "running" : action.state}`,
            { name: names(action.services) },
          )}
          {action.state === "failed" && action.message
            ? ` ${action.message}`
            : ""}
        </p>
      )}
      <ErrorBox error={failed} />
    </Card>
  );
}
