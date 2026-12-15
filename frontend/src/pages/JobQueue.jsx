import { LuCalendarClock, LuHistory, LuListChecks, LuRefreshCw, LuTriangleAlert } from "react-icons/lu";
import { useState } from "react";
import { api, fmtDate, isActive } from "../api.js";
import { Badge, Button, Card, DataTable, EmptyState, Loaded, PageHead, Tabs } from "../components/kit.jsx";
import { ActiveJob, jobTitle } from "../components/Reel.jsx";
import { StatusChip, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { refreshLive, useLive, useOverview } from "../lib/live.js";

const FILTER = { all: () => true, done: (j) => j.status === "done", failed: (j) => ["failed", "cancelled"].includes(j.status) };
const took = (j) => (j.started_at && j.finished_at ? Math.max(0, Math.round(j.finished_at - j.started_at)) : null);
const span = (s) => (s == null ? "–" : s < 90 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`);

/** Everything the worker does: running and waiting jobs with their controls, and what finished before. */
export default function JobQueue() {
  const { t } = useI18n();
  const toast = useToast();
  const live = useLive("/api/jobs?limit=100", (d) => (d?.items.some(isActive) ? 2000 : 8000));
  const health = useLive("/api/health", 15000).data;
  const totals = useOverview().data;
  const [filter, setFilter] = useState("all");
  const items = live.data?.items || [];
  const active = items.filter(isActive);
  const past = items.filter((j) => !isActive(j));
  const rows = past.filter(FILTER[filter]);
  const retry = async (j) => {
    try {
      await api(`/api/jobs/${j.id}/retry`, { method: "POST" });
      live.refresh();
      refreshLive("/api/overview");
    } catch (e) {
      toast(e.message, "error");
    }
  };
  return (
    <div className="page wide">
      <PageHead title={t("n_jobs")} text={t("q_intro")}>
        {health && <Badge tone={health.worker.alive ? "ok" : "bad"}>{t(health.worker.alive ? "q_worker_on" : "q_worker_off")}</Badge>}
      </PageHead>
      <Card title={t("q_now")} icon={LuListChecks} actions={<span className="muted small">{t("q_one_at_a_time")}</span>}>
        <Loaded live={live} rows={3} height={30}>
          {() => (active.length ? active.map((j) => <ActiveJob key={j.id} job={j} onChange={live.refresh} />)
            : <EmptyState icon={LuListChecks} title={t("s_no_active_jobs")}><a className="button" href="#/create/auto">{t("d_new_reel")}</a></EmptyState>)}
        </Loaded>
        {totals?.scheduled > 0 && <a className="notice" href="#/publisher"><LuCalendarClock aria-hidden="true" /> {t("q_scheduled_posts", { n: totals.scheduled })}</a>}
      </Card>
      <Card title={t("q_past")} icon={LuHistory}>
        <Tabs small label={t("status")} value={filter} onChange={setFilter} tabs={[
          { id: "all", label: t("all") }, { id: "done", label: t("done"), count: past.filter(FILTER.done).length },
          { id: "failed", label: t("q_failed"), icon: LuTriangleAlert, count: past.filter(FILTER.failed).length }]} />
        <Loaded live={live} rows={5} height={30}>
          {() => (!rows.length ? <EmptyState title={t("q_none")} /> : (
            <DataTable label={t("q_past")} rows={rows} columns={[
              { key: "title", label: t("name"), render: (j) => <a href={`#/projects/${j.id}`} className="cell-title"><strong>{jobTitle(j)}</strong>{j.status === "failed" && <small className="danger-text">{j.message}</small>}</a> },
              { key: "kind", label: t("q_kind"), render: (j) => t(`k_${j.kind}`) },
              { key: "status", label: t("status"), render: (j) => <StatusChip status={j.status} /> },
              { key: "took", label: t("q_took"), render: (j) => span(took(j)) },
              { key: "created_at", label: t("created"), render: (j) => fmtDate(j.created_at) },
              { key: "act", label: "", align: "right", render: (j) => (["failed", "cancelled"].includes(j.status) && j.kind !== "legacy" ? <Button variant="ghost" small icon={LuRefreshCw} onClick={() => retry(j)}>{t("retry")}</Button> : null) },
            ]} />
          ))}
        </Loaded>
        {live.data && live.data.total > items.length && <p className="muted small">{t("q_last", { n: items.length, total: live.data.total })}</p>}
      </Card>
    </div>
  );
}
