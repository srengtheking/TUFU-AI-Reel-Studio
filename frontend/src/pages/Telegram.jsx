import { FiCheck, FiLink, FiRefreshCw, FiSave, FiSend, FiSlash, FiTrash2, FiX } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

function useLoad(path) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => api(path).then((d) => { setData(d); setError(null); }).catch(setError), [path]);
  useEffect(() => { load(); }, [load]);
  return [data, error, load, setData];
}

export default function TelegramBot() {
  const { t } = useI18n();
  const toast = useToast();
  const [d, error, load, setD] = useLoad("/api/telegram");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [pair, setPair] = useState(null);
  const [cfg, setCfg] = useState(null);
  useEffect(() => { if (d && !cfg) setCfg(d.config); }, [d, cfg]);
  useEffect(() => { const id = setInterval(load, 15000); return () => clearInterval(id); }, [load]);

  const act = async (fn, ok) => {
    setBusy(true);
    try { const r = await fn(); if (r?.config) setD(r); if (ok) toast(typeof ok === "function" ? ok(r) : ok); }
    catch (e) { toast(String(e.message || e)); }
    finally { setBusy(false); }
  };
  if (!d || !cfg) return <div className="page">{error ? <ErrorBox error={error} /> : <Spinner />}</div>;
  const st = d.status || {};
  const saveCfg = (patch) => act(async () => { const r = await api("/api/telegram/config", { method: "PUT", json: patch }); setCfg(r.config); return r; }, t("saved"));

  return (
    <div className="page">
      <header className="page-head">
        <h1><FiSend aria-hidden="true" /> {t("nav_telegram")}</h1>
        <p className="muted">{t("tg_intro")}</p>
      </header>
      <ErrorBox error={error} />
      <p className={d.require_approval ? "notes" : "error-box"}>{d.require_approval ? t("tg_require") : t("tg_require_off")}</p>

      <section className="card">
        <h2>{t("tg_channel")}</h2>
        <Field label={t("tg_channel")} hint={t("tg_channel_hint")}>
          <Select value={cfg.approval_channel || ""} onChange={(v) => saveCfg({ approval_channel: v })}
            options={[{ value: "", label: `${t("tg_ch_env")}: ${d.approval_channel_env}` }, { value: "TELEGRAM_ONLY", label: t("tg_ch_tg") },
              { value: "WEB_ONLY", label: t("tg_ch_web") }, { value: "TELEGRAM_OR_WEB", label: t("tg_ch_both") }]} />
        </Field>
        <p className="muted">→ {d.approval_channel}</p>
      </section>

      <section className="card">
        <h2>{t("tg_status")}</h2>
        <ul className="notes">
          <li>{t("tg_state")}: <b>{st.state || "—"}</b>{st.bot_username ? ` · @${st.bot_username}` : ""}{st.last_error ? ` · ${st.last_error}` : ""}</li>
          <li>{t("tg_process")}: {d.process_seen_s == null || d.process_seen_s > 120 ? t("tg_not_running") : t("tg_seen").replace("{s}", Math.round(d.process_seen_s))}</li>
          <li>{t("tg_outbox")}: {Object.entries(d.outbox.counts).map(([k, v]) => `${k} ${v}`).join(" · ") || "—"}{d.outbox.last_error ? ` · ${d.outbox.last_error}` : ""}</li>
        </ul>
        <Toggle checked={cfg.enabled} onChange={(v) => saveCfg({ enabled: v })} label={t("tg_enabled")} />
      </section>

      <section className="card">
        <h2>{t("tg_token")}</h2>
        {d.token.configured && <p>{d.token.masked} {d.token.source === "env" ? `(${t("tg_token_env")})` : ""}</p>}
        {d.token.source !== "env" && (
          <Field label={t("tg_token")} hint={t("tg_token_hint")}>
            <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder="123456789:AA…" aria-label={t("tg_token")} />
          </Field>
        )}
        <div className="row">
          {d.token.source !== "env" && <button disabled={busy || !token.trim()} onClick={() => act(async () => { const r = await api("/api/telegram/token", { method: "PUT", json: { token } }); setToken(""); return r; }, t("saved"))}><FiSave aria-hidden="true" /> {t("tg_save_token")}</button>}
          <button className="ghost" disabled={busy || !d.token.configured} onClick={() => act(() => api("/api/telegram/test", { method: "POST" }), (r) => `@${r.bot_username}: OK`)}><FiRefreshCw aria-hidden="true" /> {t("tg_test")}</button>
          <button className="ghost" disabled={busy || !d.token.configured} onClick={() => act(() => api("/api/telegram/test-message", { method: "POST" }), (r) => r.note)}><FiSend aria-hidden="true" /> {t("tg_test_msg")}</button>
          {d.token.source === "ui" && <button className="danger" disabled={busy} onClick={async () => (await ask(t("tg_disconnect_confirm"), { danger: true })) && act(() => api("/api/telegram/token", { method: "DELETE" }), t("saved"))}><FiSlash aria-hidden="true" /> {t("tg_disconnect")}</button>}
        </div>
      </section>

      <section className="card">
        <h2>{t("tg_pairing")}</h2>
        <button disabled={busy || !d.token.configured} onClick={() => act(async () => { const r = await api("/api/telegram/pairing", { method: "POST" }); setPair(r); return r; })}><FiLink aria-hidden="true" /> {t("tg_pair_make")}</button>
        {pair && <p>{pair.link && <><a href={pair.link} target="_blank" rel="noreferrer">{t("tg_pair_link")}</a><br /></>}{t("tg_pair_hint")} <code>{pair.code}</code>{pair.bot_username ? ` → @${pair.bot_username}` : ""}</p>}
        <h3>{t("tg_users")}</h3>
        {!d.users.length ? <Empty>{t("tg_none")}</Empty> : (
          <ul className="notes">{d.users.map((u) => (
            <li key={u.user_id}>{u.name || "?"} · ID {u.user_id} · chat {u.chat_id} · {fmtDate(u.paired_at)}{" "}
              <button className="ghost small" disabled={busy} onClick={() => act(() => api(`/api/telegram/users/${u.user_id}`, { method: "DELETE" }), t("saved"))}><FiTrash2 aria-hidden="true" /> {t("tg_unpair")}</button>
            </li>))}
          </ul>
        )}
        {d.env_admins.length > 0 && <p className="muted">{t("tg_env_admins")}: {d.env_admins.join(", ")}</p>}
      </section>

      <section className="card">
        <h2>{t("tg_prefs")}</h2>
        <div className="grid2">
          <Field label={t("tg_language")}><Select value={cfg.language} onChange={(v) => setCfg({ ...cfg, language: v })} options={[{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ" }]} /></Field>
          <Field label={t("tg_timezone")}><input value={cfg.timezone} onChange={(e) => setCfg({ ...cfg, timezone: e.target.value })} /></Field>
          <Field label={t("tg_daily_time")}><input type="time" value={cfg.daily_report_time} onChange={(e) => setCfg({ ...cfg, daily_report_time: e.target.value })} /></Field>
          <Field label={t("tg_timeout")}><input type="number" min="1" max="168" value={cfg.approval_timeout_hours} onChange={(e) => setCfg({ ...cfg, approval_timeout_hours: Number(e.target.value) })} /></Field>
          <Field label={t("tg_chat")}><input value={cfg.admin_chat_id} onChange={(e) => setCfg({ ...cfg, admin_chat_id: e.target.value })} inputMode="numeric" /></Field>
        </div>
        <Toggle checked={cfg.daily_report_enabled} onChange={(v) => setCfg({ ...cfg, daily_report_enabled: v })} label={t("tg_daily")} />
        <fieldset className="checks">
          {d.categories.map((c) => (
            <Toggle key={c} checked={cfg.notify[c] !== false} onChange={(v) => c !== "approvals" && setCfg({ ...cfg, notify: { ...cfg.notify, [c]: v } })} label={t(`tg_cat_${c}`)} />
          ))}
        </fieldset>
        <button disabled={busy} onClick={() => saveCfg({ language: cfg.language, timezone: cfg.timezone, daily_report_time: cfg.daily_report_time, approval_timeout_hours: cfg.approval_timeout_hours, admin_chat_id: cfg.admin_chat_id, daily_report_enabled: cfg.daily_report_enabled, notify: cfg.notify })}><FiSave aria-hidden="true" /> {t("save")}</button>
      </section>

      <Approvals />
    </div>
  );
}

export function Approvals() {
  const { t, w } = useI18n();
  const toast = useToast();
  const [d, error, load] = useLoad("/api/approvals?limit=30");
  const [busy, setBusy] = useState(false);
  useEffect(() => { const id = setInterval(load, 15000); return () => clearInterval(id); }, [load]);
  const act = async (fn) => { setBusy(true); try { await fn(); await load(); toast(t("saved")); } catch (e) { toast(String(e.message || e)); } finally { setBusy(false); } };
  const open = ["WAITING_APPROVAL", "PARTIALLY_APPROVED", "CHANGES_REQUESTED"];
  return (
    <section className="card">
      <h2>{t("ap_title")}</h2>
      <p className="muted">{t("ap_intro")}</p>
      <ErrorBox error={error} />
      {!d ? <Spinner /> : !d.items.length ? <Empty>{t("ap_none")}</Empty> : (
        <table className="table">
          <tbody>
            {d.items.map((a) => {
              const live = a.targets.filter((x) => ["pending", "approved", "expired"].includes(x.approval));
              const title = live.find((x) => x.title)?.title || a.video_job_id.slice(0, 8);
              return (
                <tr key={a.id}>
                  <td><b>{title}</b><br /><small className="muted">[{a.id.slice(0, 6)}] {fmtDate(a.updated_at)}</small></td>
                  <td><span className="badge">{t(`st_${a.status}`)}</span></td>
                  <td>{live.map((x) => <div key={x.id}><small>{x.platform} {x.account}: {t(`tgt_${x.approval}`)}{x.approved_by ? ` ${t("ap_by")} ${x.approved_by}` : ""} · {w(x.post_status)}{x.url ? <> · <a href={x.url} target="_blank" rel="noreferrer">{t("open")}</a></> : null}</small></div>)}</td>
                  <td className="row">
                    {open.includes(a.status) && live.some((x) => x.approval === "pending") && <button className="small" disabled={busy} onClick={() => act(() => api(`/api/approvals/${a.id}/approve`, { method: "POST", json: { meta_rev: a.meta_rev } }))}><FiCheck aria-hidden="true" /> {t("ap_approve")}</button>}
                    {open.includes(a.status) && <button className="small ghost" disabled={busy} onClick={() => act(() => api(`/api/approvals/${a.id}/reject`, { method: "POST", json: {} }))}><FiX aria-hidden="true" /> {t("ap_reject")}</button>}
                    {a.status === "EXPIRED" && <button className="small ghost" disabled={busy} onClick={() => act(() => api(`/api/approvals/${a.id}/resend`, { method: "POST" }))}><FiRefreshCw aria-hidden="true" /> {t("ap_resend")}</button>}
                    {[...open, "APPROVED", "SCHEDULED"].includes(a.status) && <button className="small ghost" disabled={busy} onClick={() => act(() => api(`/api/approvals/${a.id}/cancel`, { method: "POST" }))}><FiSlash aria-hidden="true" /> {t("ap_cancel")}</button>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
