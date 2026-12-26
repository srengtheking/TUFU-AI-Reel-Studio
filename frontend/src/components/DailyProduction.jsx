import { usePermissions } from "../lib/permissions.js";
import { useState } from "react";
import {
  LuPause,
  LuPlay,
  LuRefreshCw,
  LuSkipForward,
  LuSquare,
} from "react-icons/lu";
import { api, fmtTime } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { perDay, quotaText, when } from "../lib/production.js";
import { useLive } from "../lib/live.js";
import { Badge, Button, Card, Loaded, Segmented } from "./kit.jsx";
import { ErrorBox, Field, Progress, Toggle, useToast } from "./ui.jsx";

const STATUS = { running: "ok", paused: "warn", finished: "ok" };
const STAGE = {
  done: "ok",
  failed: "bad",
  text: "warn",
  voices: "warn",
  render: "warn",
};

function Setup({ value, start, busy, save, fresh }) {
  const { t } = useI18n();
  const [draft, edit] = useState(null);
  const now = draft || value;
  const set = (key) => (v) => edit({ ...now, [key]: v });
  const [custom, own] = useState(value.per_day > 4);
  return (
    <div className="stack">
      <Segmented
        label={t("dp_per_day")}
        value={custom ? "custom" : now.per_day}
        onChange={(v) => {
          own(v === "custom");
          if (v !== "custom") edit({ ...now, per_day: v });
        }}
        options={[
          ...[1, 2, 3, 4].map((n) => ({
            value: n,
            label: String(n),
            title: `${t("dp_per_day")}: ${n}`,
          })),
          { value: "custom", label: t("dp_custom") },
        ]}
      />
      <div className="row gap wrap">
        {custom && (
          <Field label={t("dp_number")}>
            <input
              type="number"
              min="1"
              max="20"
              value={now.per_day}
              onChange={(e) => set("per_day")(perDay(e.target.value))}
            />
          </Field>
        )}
        <Field label={t("dp_time")} hint={t("dp_time_help", { at: start })}>
          <input
            type="time"
            value={now.start}
            onChange={(e) => set("start")(e.target.value)}
          />
        </Field>
        <Field label={t("dp_max")}>
          <input
            type="number"
            min="10"
            max="20000"
            step="10"
            value={now.max_requests}
            onChange={(e) => set("max_requests")(Number(e.target.value))}
          />
        </Field>
      </div>
      {[
        ["auto_next", "dp_auto_next"],
        ["quota_aware", "dp_aware"],
        ["auto_resume", "dp_auto_resume"],
      ].map(([key, label]) => (
        <Toggle
          key={key}
          checked={now[key]}
          onChange={set(key)}
          label={t(label)}
        />
      ))}
      <div>
        <Button
          variant="secondary"
          disabled={busy || (!draft && !fresh)}
          onClick={async () => (await save(now)) && edit(null)}
        >
          {t("dp_save")}
        </Button>
      </div>
    </div>
  );
}

function Row({ part, busy, retry }) {
  const { t } = useI18n();
  const facts = [
    t("dp_lines", { n: part.lines }),
    part.missing > 0 && t("dp_missing", { n: part.missing }),
    part.to_check > 0 && t("dp_to_check", { n: part.to_check }),
    part.who_open > 0 && t("dp_who", { n: part.who_open }),
    part.checked === false && part.stage === "done" && t("dp_not_checked"),
    part.requests > 0 && t("dp_requests", { n: part.requests }),
    part.again * 1000 > Date.now() && t("dp_again", { at: when(part.again) }),
  ].filter(Boolean);
  return (
    <li>
      <div className="row gap wrap">
        <strong>EP{String(part.number).padStart(2, "0")}</strong>
        <Badge tone={STAGE[part.stage] || ""}>{t(`dp_s_${part.stage}`)}</Badge>
        {part.redo && <Badge>{t("dp_redo")}</Badge>}
        <span className="muted small">{facts.join(" · ")}</span>
      </div>
      {part.work.map((x) => (
        <Progress key={x.id} value={x.progress} label={x.message} />
      ))}
      {part.error && <p className="danger-text small">{part.error}</p>}
      {part.stage === "failed" && (
        <div>
          <Button
            small
            variant="secondary"
            icon={LuRefreshCw}
            disabled={busy}
            onClick={retry}
          >
            {t("dp_retry")}
          </Button>
        </div>
      )}
    </li>
  );
}

/** Settings, state and queue of the daily episode production. All numbers are counted; the days left are an estimate and say so. */
export default function DailyProduction({ id, project }) {
  const { t } = useI18n();
  const toast = useToast();
  const root = `/api/assistant/episodes/${id}/schedule`;
  const live = useLive(root, (d) => (d?.current.length ? 5000 : 15000));
  const allowed = usePermissions(project);
  const [error, fail] = useState(null);
  const [busy, wait] = useState(false);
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
  const act = (action) =>
    run(() => api(`${root}/${action}`, { method: "POST" }));
  if (!project)
    return (
      <Card title={t("dp_title")}>
        <p className="muted">{t("dp_no_project")}</p>
      </Card>
    );
  return (
    <Card title={t("dp_title")}>
      <Loaded live={live}>
        {(d) => {
          const old = d.episodes.filter((x) => x.voices_changed && !x.redo);
          const ready = allowed.media && allowed.cloud;
          const [note, vars] = quotaText(d.quota, d.settings.auto_resume);
          const facts = [
            ["dp_duration", d.duration ? fmtTime(d.duration) : "-"],
            ["dp_total", d.total],
            ["dp_completed", d.completed],
            ["dp_pending", d.pending],
            [
              "dp_today",
              t("dp_of", { n: d.completed_today, all: d.target_today }),
            ],
            [
              "dp_current",
              d.current
                .map((n) => `EP${String(n).padStart(2, "0")}`)
                .join(", ") || t("dp_nothing"),
            ],
            ["dp_days", d.days_left],
            ["dp_quota", t("dp_of", { n: d.quota.used, all: d.quota.limit })],
            [
              "dp_next",
              d.next_at
                ? when(d.next_at)
                : d.status === "running" && d.pending
                  ? t("dp_now")
                  : "-",
            ],
            [
              "dp_failed",
              d.failed
                .map((n) => `EP${String(n).padStart(2, "0")}`)
                .join(", ") || t("dp_none"),
            ],
          ];
          return (
            <div className="stack">
              <div className="row gap wrap">
                <Badge tone={STATUS[d.status] || ""}>
                  {t(`dp_st_${d.status}`)}
                </Badge>
                <span className="muted small">{t("dp_help")}</span>
              </div>
              <dl className="dp-facts">
                {facts.map(([key, value]) => (
                  <div key={key}>
                    <dt>{t(key)}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
              </dl>
              <p
                className={d.quota.open ? "muted small" : "warn small"}
                aria-live="polite"
              >
                {t(note, vars)}{" "}
                {d.requests_needed > 0 &&
                  t("dp_q_need", { n: d.requests_needed })}{" "}
                {t("dp_q_count")}
              </p>
              {d.waiting === "quota" && (
                <p className="warn small">{t("dp_wait_quota")}</p>
              )}
              {d.waiting === "development" && (
                <p className="warn small">{t("dp_wait_development")}</p>
              )}
              {d.status === "running" && !d.voices_ready && (
                <p className="warn small">{t("dp_voices_off")}</p>
              )}
              <ErrorBox
                error={error || (d.error ? { message: d.error } : null)}
              />
              <div className="row gap wrap">
                {["new", "stopped", "finished"].includes(d.status) && (
                  <Button
                    icon={LuPlay}
                    disabled={busy || !ready || d.status === "new"}
                    onClick={() => act("start")}
                  >
                    {t("dp_start")}
                  </Button>
                )}
                {d.status === "paused" && (
                  <Button
                    icon={LuPlay}
                    disabled={busy}
                    onClick={() => act("resume")}
                  >
                    {t("dp_resume")}
                  </Button>
                )}
                {d.status === "running" && (
                  <>
                    <Button
                      variant="secondary"
                      icon={LuPause}
                      disabled={busy}
                      onClick={() => act("pause")}
                    >
                      {t("dp_pause")}
                    </Button>
                    <Button
                      variant="secondary"
                      icon={LuSkipForward}
                      disabled={busy || !d.pending}
                      onClick={() => act("next")}
                    >
                      {t("dp_next_ep")}
                    </Button>
                  </>
                )}
                {["running", "paused"].includes(d.status) && (
                  <Button
                    variant="ghost"
                    icon={LuSquare}
                    disabled={busy}
                    onClick={async () =>
                      (await ask(t("dp_stop_sure"))) && act("stop")
                    }
                  >
                    {t("dp_stop")}
                  </Button>
                )}
                {d.status === "new" && (
                  <span className="muted small">{t("dp_unsaved")}</span>
                )}
                {!ready && (
                  <span className="warn small">{t("perm_need_daily")}</span>
                )}
              </div>
              {d.status === "running" && old.length > 0 && (
                <div className="stack">
                  <p className="small">
                    {t("dp_revoice_help", {
                      list: old
                        .map((x) => `EP${String(x.number).padStart(2, "0")}`)
                        .join(", "),
                    })}
                  </p>
                  <div>
                    <Button
                      variant="secondary"
                      icon={LuRefreshCw}
                      disabled={busy || !d.voices_ready}
                      onClick={async () =>
                        (await ask(t("dp_revoice_sure", { n: old.length }))) &&
                        act("revoice")
                      }
                    >
                      {t("dp_revoice", { n: old.length })}
                    </Button>
                  </div>
                </div>
              )}
              <details open={d.status === "new"}>
                <summary>{t("dp_settings")}</summary>
                <Setup
                  value={d.settings}
                  start={d.start} fresh={d.status === "new"}
                  busy={busy}
                  save={(json) =>
                    run(async () => {
                      await api(root, { method: "PUT", json });
                      toast(t("dp_saved"));
                    })
                  }
                />
              </details>
              <details>
                <summary>{t("dp_queue")}</summary>
                <ol className="dp-queue">
                  {d.episodes.map((x) => (
                    <Row
                      key={x.id}
                      part={x}
                      busy={busy}
                      retry={() => act(`retry?part=${x.id}`)}
                    />
                  ))}
                </ol>
              </details>
            </div>
          );
        }}
      </Loaded>
    </Card>
  );
}
