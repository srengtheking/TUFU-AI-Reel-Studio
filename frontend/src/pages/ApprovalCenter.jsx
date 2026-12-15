import {
  LuCalendarClock,
  LuCheck,
  LuCircleCheck,
  LuHistory,
  LuLayoutList,
  LuPencil,
  LuRefreshCw,
  LuSend,
  LuWandSparkles,
  LuX,
} from "react-icons/lu";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  Loaded,
  PageHead,
  Skeleton,
  StatusIndicator,
  Tabs,
  VideoPlayer,
} from "../components/kit.jsx";
import { ErrorBox, Field, Modal, Select, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { WAITING_FOR_YOU as OPEN } from "../lib/flow.js";
import { refreshLive, useLive } from "../lib/live.js";
import { PLATFORM_LABEL } from "./Assistant.jsx";

const REASONS = [
  "quality",
  "facts",
  "voice",
  "subtitles",
  "hook",
  "title",
  "copyright",
  "topic",
  "other",
];
const OK = [
  "APPROVED",
  "SCHEDULED",
  "PUBLISHING",
  "PUBLISHED",
  "PARTIALLY_PUBLISHED",
  "DELIVERED",
];
const BAD = ["REJECTED", "EXPIRED", "CANCELLED", "FAILED"];
const FILTERS = { open: OPEN, approved: OK, closed: BAD, all: null };
const toneOf = (s) =>
  OPEN.includes(s)
    ? "warn"
    : OK.includes(s)
      ? "ok"
      : BAD.includes(s)
        ? "bad"
        : "";
const titleOf = (a) =>
  a.targets.find((x) => x.title)?.title || a.video_job_id.slice(0, 8);
const matches = (a, f) => !FILTERS[f] || FILTERS[f].includes(a.status);
const stateOf = (a) =>
  a && JSON.stringify([a.updated_at, a.status, a.targets.map((x) => [x.approval, x.post_status])]);
const platform = (p) => PLATFORM_LABEL[p] || p;
/** Seconds since 1970 -> value of a datetime-local input in this computer's time zone. */
const toInput = (ts) =>
  ts
    ? new Date(ts * 1000 - new Date(ts * 1000).getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16)
    : "";

function TelegramStatus() {
  const { t } = useI18n();
  const { data: d } = useLive("/api/telegram", 30000);
  if (!d) return null;
  const up = d.process_seen_s != null && d.process_seen_s <= 120;
  return (
    <a className="tg-status" href="#/telegram">
      <LuSend aria-hidden="true" />
      <StatusIndicator tone={!d.config.enabled ? "off" : up ? "ok" : "bad"}>
        {t(!d.config.enabled ? "av_tg_off" : up ? "av_tg_on" : "av_tg_down")}
      </StatusIndicator>
      <span className="muted small">
        {d.users.length
          ? t("av_tg_users", { n: d.users.length })
          : t("tg_none")}
      </span>
    </a>
  );
}

function RejectDialog({ onClose, onDone }) {
  const { t } = useI18n();
  const [reason, setReason] = useState("quality");
  const [note, setNote] = useState("");
  return (
    <Modal title={t("av_reject_title")} onClose={onClose}>
      <form
        className="stack gap"
        onSubmit={(e) => {
          e.preventDefault();
          onDone({ reason, note: note.trim() });
        }}
      >
        <Field label={t("reason")}>
          <Select
            value={reason}
            onChange={setReason}
            options={REASONS.map((v) => ({ value: v, label: t(`rr_${v}`) }))}
          />
        </Field>
        <Field label={t("note")}>
          <textarea
            rows={3}
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        <p className="muted small">{t("av_reject_d")}</p>
        <div className="row end">
          <Button variant="ghost" onClick={onClose}>
            {t("cancel")}
          </Button>
          <button type="submit" className="danger-fill">
            {t("ap_reject")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function ImproveDialog({ onClose, onDone }) {
  const { t } = useI18n();
  return (
    <Modal title={t("av_improve")} onClose={onClose}>
      <div className="choice-list">
        {["hook", "same", "new_topic"].map((h) => (
          <button key={h} type="button" onClick={() => onDone(h)}>
            <strong>{t(`av_how_${h}`)}</strong>
            <small>{t(`av_how_${h}_d`)}</small>
          </button>
        ))}
      </div>
      <p className="muted small">{t("av_improve_d")}</p>
    </Modal>
  );
}

function EditForm({ request, live, busy, onSave, onClose }) {
  const { t } = useI18n();
  const first = live[0] || {};
  const start = {
    title: first.title || "",
    description: first.description || "",
    hashtags: first.hashtags || "",
    at: toInput(first.scheduled_at),
    accounts: live.map((x) => x.account_id),
  };
  const [form, setForm] = useState(start);
  const [accounts, setAccounts] = useState([]);
  useEffect(() => {
    api("/api/publish/accounts")
      .then(setAccounts)
      .catch(() => {});
  }, [request.id]);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const save = () => {
    const json = {
      title: form.title,
      description: form.description,
      hashtags: form.hashtags,
    };
    if (form.at !== start.at)
      Object.assign(
        json,
        form.at
          ? { scheduled_at: new Date(form.at).getTime() / 1000 }
          : { clear_schedule: true },
      );
    if ([...form.accounts].sort().join() !== [...start.accounts].sort().join())
      json.account_ids = form.accounts;
    onSave(json);
  };
  return (
    <>
      <Field label={t("title")}>
        <input maxLength={150} value={form.title} onChange={set("title")} />
      </Field>
      <Field label={t("description")}>
        <textarea
          rows={4}
          maxLength={5000}
          value={form.description}
          onChange={set("description")}
        />
      </Field>
      <Field label={t("hashtags")}>
        <input
          maxLength={600}
          value={form.hashtags}
          onChange={set("hashtags")}
        />
      </Field>
      <Field label={t("schedule_at")}>
        <input type="datetime-local" value={form.at} onChange={set("at")} />
      </Field>
      <fieldset>
        <legend>{t("av_accounts")}</legend>
        {!accounts.length && <p className="muted small">{t("no_accounts")}</p>}
        {accounts.map((x) => (
          <label key={x.id} className="toggle">
            <input
              type="checkbox"
              checked={form.accounts.includes(x.id)}
              onChange={(e) =>
                setForm({
                  ...form,
                  accounts: e.target.checked
                    ? [...form.accounts, x.id]
                    : form.accounts.filter((y) => y !== x.id),
                })
              }
            />
            <span>
              {platform(x.platform)}: {x.name || x.remote_name}
            </span>
          </label>
        ))}
      </fieldset>
      <div className="row gap wrap">
        <Button
          busy={busy}
          icon={LuCheck}
          disabled={!form.accounts.length}
          onClick={save}
        >
          {t("save")}
        </Button>
        <Button variant="ghost" onClick={onClose}>
          {t("cancel")}
        </Button>
      </div>
      <p className="muted small">{t("av_edit_d")}</p>
    </>
  );
}

function Targets({ list }) {
  const { t } = useI18n();
  return (
    <ul className="targets">
      {list.map((x) => (
        <li key={x.id}>
          <span className="grow">
            <strong>{platform(x.platform)}</strong>
            <small className="muted">
              {[x.account, x.scheduled_at && fmtDate(x.scheduled_at), x.privacy]
                .filter(Boolean)
                .join(" · ")}
            </small>
          </span>
          <Badge
            tone={
              x.approval === "approved"
                ? "ok"
                : x.approval === "pending"
                  ? "warn"
                  : ""
            }
          >
            {t(`tgt_${x.approval}`)}
          </Badge>
          {x.post_status && (
            <Badge
              tone={
                x.post_status === "published"
                  ? "ok"
                  : x.post_status === "failed"
                    ? "bad"
                    : ""
              }
              title={x.post_message}
            >
              {t(`ps_${x.post_status}`)}
            </Badge>
          )}
          {x.url && (
            <a href={x.url} target="_blank" rel="noreferrer">
              {t("open")}
            </a>
          )}
        </li>
      ))}
    </ul>
  );
}

/** ``version`` changes when the list shows a newer state, for example a decision made in Telegram. */
function Detail({ id, version, onChanged }) {
  const { t, w } = useI18n();
  const toast = useToast();
  const [a, setA] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState("");
  const [dialog, setDialog] = useState(""); // reject | improve | edit
  const load = useCallback(
    () => api(`/api/approvals/${id}`).then(setA).catch(setError),
    [id],
  );
  useEffect(() => {
    load();
  }, [load, version]);
  if (!a)
    return error ? (
      <ErrorState error={error} onRetry={load} />
    ) : (
      <Card>
        <Skeleton rows={5} />
      </Card>
    );
  const live = a.targets.filter((x) =>
    ["pending", "approved", "expired"].includes(x.approval),
  );
  const first = live[0] || a.targets[0] || {};
  const open = OPEN.includes(a.status);
  const waiting = [
    ...new Set(
      live.filter((x) => x.approval === "pending").map((x) => x.platform),
    ),
  ];
  const act = async (name, path, json, method = "POST") => {
    setBusy(name);
    setError(null);
    try {
      await api(`/api/approvals/${id}${path}`, { method, json });
      setDialog("");
      toast(t("saved"));
      await load();
      onChanged();
    } catch (e) {
      setDialog((x) => (x === "edit" ? x : ""));
      setError(e);
    } finally {
      setBusy("");
    }
  };
  const approve = (only) =>
    act("approve", "/approve", {
      meta_rev: a.meta_rev,
      ...(only ? { platform: only } : {}),
    });
  return (
    <Card
      className="ap-detail"
      title={titleOf(a)}
      icon={LuCircleCheck}
      actions={<Badge tone={toneOf(a.status)}>{t(`st_${a.status}`)}</Badge>}
    >
      <ErrorBox error={error} />
      <div className="ap-body">
        <VideoPlayer
          src={`/media/${a.video_job_id}/${a.video_file}`}
          label={titleOf(a)}
        />
        <div className="stack gap">
          {dialog === "edit" ? (
            <EditForm
              request={a}
              live={live}
              busy={busy === "edit"}
              onClose={() => setDialog("")}
              onSave={(json) => act("edit", "", json, "PUT")}
            />
          ) : (
            <>
              {first.description && (
                <p className="ap-text">{first.description}</p>
              )}
              {first.hashtags && (
                <p className="muted small">{first.hashtags}</p>
              )}
              <Targets list={live.length ? live : a.targets} />
              {a.status === "EXPIRED" && (
                <p className="warn small">
                  {t("av_expired", { at: fmtDate(a.expires_at) })}
                </p>
              )}
              {a.regen_job_id && (
                <p className="small">
                  <a href={`#/projects/${a.regen_job_id}`}>
                    {t("av_new_version")}
                  </a>
                </p>
              )}
            </>
          )}
        </div>
      </div>
      {dialog !== "edit" && (
        <div className="ap-actions">
          {open && waiting.length > 0 && (
            <Button
              variant="success"
              icon={LuCheck}
              busy={busy === "approve"}
              disabled={!!busy}
              onClick={() => approve()}
            >
              {t(waiting.length > 1 ? "av_approve_all" : "ap_approve")}
            </Button>
          )}
          {open &&
            waiting.length > 1 &&
            waiting.map((p) => (
              <Button
                key={p}
                variant="ghost"
                disabled={!!busy}
                onClick={() => approve(p)}
              >
                {t("av_only", { name: platform(p) })}
              </Button>
            ))}
          {open && (
            <Button
              variant="danger"
              icon={LuX}
              disabled={!!busy}
              onClick={() => setDialog("reject")}
            >
              {t("ap_reject")}
            </Button>
          )}
          {(open || a.status === "REJECTED" || a.status === "EXPIRED") && (
            <Button
              variant="ghost"
              icon={LuWandSparkles}
              busy={busy === "regen"}
              disabled={!!busy}
              onClick={() => setDialog("improve")}
            >
              {t("av_improve")}
            </Button>
          )}
          {open && (
            <Button
              variant="ghost"
              icon={LuPencil}
              disabled={!!busy}
              onClick={() => setDialog("edit")}
            >
              {t("edit")}
            </Button>
          )}
          {a.status === "EXPIRED" && (
            <Button
              icon={LuRefreshCw}
              disabled={!!busy}
              onClick={() => act("resend", "/resend")}
            >
              {t("ap_resend")}
            </Button>
          )}
          {(open || a.status === "APPROVED" || a.status === "SCHEDULED") && (
            <Button
              variant="ghost"
              disabled={!!busy}
              onClick={async () =>
                (await ask(t("av_cancel_q"), {
                  danger: true,
                  action: t("ap_cancel"),
                })) && act("cancel", "/cancel")
              }
            >
              {t("ap_cancel")}
            </Button>
          )}
        </div>
      )}
      <details className="ap-history">
        <summary>
          <LuHistory aria-hidden="true" /> {t("av_history")} (
          {a.decisions.length})
        </summary>
        <ul className="notes">
          {a.decisions.map((x) => (
            <li key={x.id}>
              {fmtDate(x.created_at)} ·{" "}
              <strong>{x.action.split(":").map(w).join(" ")}</strong> ·{" "}
              {[
                x.actor,
                x.detail?.reason && t(`rr_${x.detail.reason}`),
                x.detail?.note,
              ]
                .filter(Boolean)
                .join(" · ")}
            </li>
          ))}
        </ul>
      </details>
      {dialog === "reject" && (
        <RejectDialog
          onClose={() => setDialog("")}
          onDone={(json) => act("reject", "/reject", json)}
        />
      )}
      {dialog === "improve" && (
        <ImproveDialog
          onClose={() => setDialog("")}
          onDone={(how) => act("regen", `/regenerate?how=${how}`)}
        />
      )}
    </Card>
  );
}

/** Every post waits here (and in Telegram) for a person. Deciding in one place updates the other. */
export default function ApprovalCenter({ id }) {
  const { t } = useI18n();
  const live = useLive("/api/approvals?limit=100", 15000);
  const [filter, setFilter] = useState(id ? "all" : "open");
  const all = live.data?.items || [];
  const items = all.filter((a) => matches(a, filter));
  const current = id || items[0]?.id;
  const tab = (k, icon) => ({
    id: k,
    label: t(`av_f_${k}`),
    icon,
    count: all.filter((a) => matches(a, k)).length,
  });
  return (
    <div className="page wide">
      <PageHead title={t("n_approvals")} text={t("av_intro")}>
        <TelegramStatus />
      </PageHead>
      <Tabs
        label={t("status")}
        value={filter}
        tabs={[
          tab("open", LuCalendarClock),
          tab("approved", LuCheck),
          tab("closed", LuX),
          tab("all", LuLayoutList),
        ]}
        onChange={(v) => {
          setFilter(v);
          if (id) location.hash = "#/approvals";
        }}
      />
      <Loaded live={live} rows={4} height={50}>
        {() =>
          !items.length && !id ? (
            <Card>
              <EmptyState
                icon={LuCircleCheck}
                title={t(filter === "open" ? "d_all_decided" : "ap_none")}
                text={t("av_none_d")}
              >
                <a className="button ghost" href="#/publisher">
                  {t("nav_publisher")}
                </a>
              </EmptyState>
            </Card>
          ) : (
            <div className="ap-layout">
              <ul className="pick-list card" aria-label={t("n_approvals")}>
                {items.map((a) => (
                  <li key={a.id}>
                    <button
                      type="button"
                      aria-pressed={a.id === current}
                      onClick={() => {
                        location.hash = `#/approvals/${a.id}`;
                      }}
                    >
                      <span className="grow">
                        <strong className="ellipsis">{titleOf(a)}</strong>
                        <small className="muted">
                          {[
                            ...new Set(
                              a.targets.map((x) => platform(x.platform)),
                            ),
                          ].join(", ")}{" "}
                          · {fmtDate(a.updated_at)}
                        </small>
                      </span>
                      <Badge tone={toneOf(a.status)}>
                        {t(`st_${a.status}`)}
                      </Badge>
                    </button>
                  </li>
                ))}
              </ul>
              {current && (
                <Detail
                  key={current}
                  id={current}
                  version={stateOf(all.find((a) => a.id === current))}
                  onChanged={() => {
                    live.refresh();
                    refreshLive("/api/overview");
                  }}
                />
              )}
            </div>
          )
        }
      </Loaded>
    </div>
  );
}
