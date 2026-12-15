import { LuActivity, LuCpu, LuGauge, LuHardDrive, LuMemoryStick, LuMonitor } from "react-icons/lu";
import { Card, ErrorState, PageHead, Ring, Skeleton, Sparkline, StatusIndicator } from "../components/kit.jsx";
import LocalAI from "../components/LocalAI.jsx";
import { useI18n } from "../i18n.jsx";
import { useLive, useMetrics } from "../lib/live.js";
import { Health } from "./Autopilot.jsx";

function Meter({ icon, title, value, tone, history, rows }) {
  const { t } = useI18n();
  return (
    <Card title={title} icon={icon}>
      <div className="monitor-card">
        <Ring value={value} label={title} size={104} />
        <dl className="facts-list">{rows.filter(([, v]) => v != null && v !== "").map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      </div>
      <Sparkline values={history} tone={tone} height={54} label={t("d_history_of", { name: title })} />
      <small className="muted">{t("m_window", { n: (history || []).length * 3 })}</small>
    </Card>
  );
}

/** Live load of this computer, measured by the server every three seconds while the page is open. */
export default function Monitor() {
  const { t } = useI18n();
  const { data: m, error, refresh } = useMetrics();
  const health = useLive("/api/health", 15000).data;
  if (!m) return <div className="page">{error ? <ErrorState error={error} onRetry={refresh} /> : <Skeleton rows={6} height={40} />}</div>;
  const gb = (v) => (v == null ? null : `${v} GB`);
  return (
    <div className="page wide">
      <PageHead title={t("n_monitor")} text={t("m_intro")}>
        <StatusIndicator tone={error ? "bad" : "ok"}>{t(error ? "offline" : "s_live")}</StatusIndicator>
        <a className="button ghost" href="#/hardware">{t("nav_hardware")}</a>
      </PageHead>
      {m.scope === "container" && <p className="notice">{t("m_container")}</p>}
      <div className="monitor-grid">
        <Meter icon={LuCpu} title="CPU" value={m.cpu.load_pct} tone="accent" history={m.history.cpu} rows={[[t("m_model"), m.cpu.name], [t("m_cores"), `${m.cpu.cores ?? "–"} / ${m.cpu.threads}`]]} />
        <Meter icon={LuMemoryStick} title="RAM" value={m.memory.used_pct} tone="blue" history={m.history.memory} rows={[[t("m_free"), gb(m.memory.available_gb)], [t("total"), gb(m.memory.total_gb)]]} />
        <Meter icon={LuGauge} title="GPU" value={m.gpu?.load_pct} tone="green" history={m.history.gpu} rows={m.gpu ? [
          [t("m_model"), m.gpu.name], ["VRAM", `${m.gpu.vram_used_gb ?? "–"} / ${m.gpu.vram_total_gb ?? "–"} GB`], [t("m_temp"), m.gpu.temperature_c != null ? `${m.gpu.temperature_c} °C` : null],
          [t("status"), m.gpu.live === false ? t("m_not_live") : null]] : [[t("status"), m.gpu_reason || t("d_no_gpu")]]} />
        <Meter icon={LuHardDrive} title={t("s_storage")} value={m.disk.used_pct} tone="orange" history={m.history.disk} rows={[[t("m_free"), gb(m.disk.free_gb)], [t("total"), gb(m.disk.total_gb)], [t("m_keep_free"), gb(m.disk.min_free_gb)]]} />
      </div>
      <LocalAI />
      {health && (
        <Card title={t("n_services")} icon={LuMonitor} actions={<a href="#/system">{t("e_details")}</a>}>
          <div className="services">
            <StatusIndicator tone={health.status === "ok" ? "ok" : "warn"}>{t("m_server")} {health.version}</StatusIndicator>
            <StatusIndicator tone={health.worker.alive ? "ok" : "bad"}>{t("worker")} ({health.worker.mode})</StatusIndicator>
            <StatusIndicator tone={health.ffmpeg.ffmpeg ? "ok" : "bad"}>FFmpeg</StatusIndicator>
            <span className="muted small"><LuActivity className="inline-icon" aria-hidden="true" /> {t("m_uptime", { h: (health.uptime_s / 3600).toFixed(1) })}</span>
          </div>
        </Card>
      )}
      <Health />
    </div>
  );
}
