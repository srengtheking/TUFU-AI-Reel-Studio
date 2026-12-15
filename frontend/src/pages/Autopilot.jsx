import { FiActivity, FiPlay, FiRefreshCw, FiSquare } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Spinner, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

function useLoad(path) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => api(path).then((d) => { setData(d); setError(null); }).catch(setError), [path]);
  useEffect(() => { load(); const id = setInterval(load, 30000); return () => clearInterval(id); }, [load]);
  return [data, error, load];
}

const BAD = ["down", "corrupt", "error", "low", "action", "warn"];

// System supervisor: what each service reported in the last check (every 5 minutes in the worker).
export function Health() {
  const { t } = useI18n();
  const toast = useToast();
  const [d, error, load] = useLoad("/api/supervisor");
  const [busy, setBusy] = useState(false);
  const run = async () => { setBusy(true); try { await api("/api/supervisor/check", { method: "POST" }); await load(); } catch (e) { toast(String(e.message || e)); } finally { setBusy(false); } };
  const comp = d?.components || {};
  return (
    <section className="card">
      <h2><FiActivity aria-hidden="true" /> {t("ap_health")}</h2>
      <p className="muted">{t("ap_health_intro")}</p>
      <ErrorBox error={error} />
      {!d ? <Spinner /> : !Object.keys(comp).length ? <Empty>{t("ap_health_none")}</Empty> : (
        <table className="table"><tbody>
          {Object.entries(comp).map(([k, v]) => (
            <tr key={k}>
              <td>{k}</td>
              <td><span className={`badge ${BAD.includes(v?.status) ? "warn" : ""}`}>{v?.status || "—"}</span></td>
              <td><small className="muted">{JSON.stringify(Object.fromEntries(Object.entries(v || {}).filter(([kk, vv]) => kk !== "status" && vv !== null && vv !== "" && !(Array.isArray(vv) && !vv.length)))).slice(0, 160)}</small></td>
            </tr>
          ))}
        </tbody></table>
      )}
      {d?.at && <p className="muted">{t("ap_checked")}: {fmtDate(d.at)}{d.actions?.length ? ` · ${d.actions.join("; ")}` : ""}</p>}
      <button className="ghost" disabled={busy} onClick={run}><FiRefreshCw aria-hidden="true" /> {t("ap_check_now")}</button>
    </section>
  );
}

// Seven-day production trial: counted from the app's own records; missing data stays "unavailable".
export function Trial() {
  const { t } = useI18n();
  const toast = useToast();
  const [d, error, load] = useLoad("/api/trial");
  const [busy, setBusy] = useState(false);
  const act = async (path) => { setBusy(true); try { await api(path, { method: "POST" }); await load(); } catch (e) { toast(String(e.message || e)); } finally { setBusy(false); } };
  const tr = d?.trial || {};
  const cols = ["videos_generated", "quality_passed", "quality_failed", "auto_repairs", "approvals_telegram", "rejections", "published", "publish_failed", "views_fetched", "api_cost_usd"];
  const show = (v) => (v === null || v === undefined ? t("ap_unavailable") : typeof v === "object" ? Object.entries(v).map(([c, a]) => `${a} ${c}`).join(", ") : String(v));
  return (
    <section className="card">
      <h2>{t("ap_trial")}</h2>
      <p className="muted">{t("ap_trial_intro")}</p>
      <ErrorBox error={error} />
      {!d ? <Spinner /> : (
        <>
          <p>{tr.active ? `${t("ap_trial_day")} ${tr.day}/${tr.days} (${tr.start_day} → ${tr.end_day})` : tr.finished ? `${t("ap_trial_done")} (${tr.start_day} → ${tr.end_day})` : t("ap_trial_off")}</p>
          <div className="row">
            {!tr.active && <button disabled={busy} onClick={async () => (await ask(t("ap_trial_confirm"))) && act("/api/trial/start")}><FiPlay aria-hidden="true" /> {t("ap_trial_start")}</button>}
            {tr.active && <button className="ghost" disabled={busy} onClick={() => act("/api/trial/stop")}><FiSquare aria-hidden="true" /> {t("ap_trial_stop")}</button>}
          </div>
          {d.days?.length > 0 && (
            <div className="table-wrap"><table className="table">
              <thead><tr><th>{t("ap_day")}</th>{cols.map((c) => <th key={c}>{t(`ap_c_${c}`)}</th>)}<th>{t("ap_c_revenue")}</th></tr></thead>
              <tbody>{d.days.map((r) => (
                <tr key={r.day}><td>{r.day}</td>{cols.map((c) => <td key={c}>{show(r[c])}</td>)}<td>{show(r.revenue)}</td></tr>
              ))}</tbody>
            </table></div>
          )}
          <p className="muted">{d.note}</p>
        </>
      )}
    </section>
  );
}
