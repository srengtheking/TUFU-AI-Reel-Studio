import { FiAlertTriangle, FiCheckCircle, FiShield } from "react-icons/fi";
import { useEffect, useState } from "react";
import { api, fmtDate } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import { ErrorBox, Field, Spinner, Toggle, useToast } from "../components/ui.jsx";

const CLS = { pass: "done", warn: "queued", fail: "failed", manual: "queued", info: "" };
const OVERALL = { ready: "done", review: "queued", risky: "failed", blocked: "failed" };
const PLAT = { youtube: "YouTube", facebook: "Facebook", tiktok: "TikTok" };

export function RightsTab({ sel }) {
  const { t } = useI18n();
  const toast = useToast();
  const [r, setR] = useState(null);
  const [dups, setDups] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [basis, setBasis] = useState("own");
  const [note, setNote] = useState("");
  useEffect(() => setR(null), [sel]);
  const body = { job_id: sel.job_id, file: sel.file };
  const run = async (fn) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const check = () => run(async () => setR(await api("/api/assistant/rights", { method: "POST", json: { ...body, duplicates: dups } })));
  const confirm = () => run(async () => {
    await api("/api/assistant/rights/confirm", { method: "POST", json: { ...body, basis, note } });
    toast(t("ri_confirmed"));
    setR(await api("/api/assistant/rights", { method: "POST", json: { ...body, duplicates: false } }));
  });
  const revoke = () => run(async () => {
    await api(`/api/assistant/rights/confirm?job_id=${sel.job_id}&file=${encodeURIComponent(sel.file)}`, { method: "DELETE" });
    setR(await api("/api/assistant/rights", { method: "POST", json: { ...body, duplicates: false } }));
  });
  return (
    <section className="card">
      <p className="small muted">{t("ri_d")}</p>
      <div className="row gap wrap">
        <Toggle checked={dups} onChange={setDups} label={t("ri_dups")} />
        <button onClick={check} disabled={busy}>{busy ? <Spinner /> : <FiShield aria-hidden="true" />} {t("ri_check")}</button>
      </div>
      <ErrorBox error={error} />
      {r && (
        <>
          <h3><span className={`chip ${OVERALL[r.status]}`}>{t(`ri_st_${r.status}`)}</span> {t("ri_risk")}: {t(`ri_risk_${r.originality.risk}`)}</h3>
          {r.blockers.length > 0 && <ul className="notes danger-text">{r.blockers.map((b, i) => <li key={i}><FiAlertTriangle aria-hidden="true" /> {b}</li>)}</ul>}
          {r.originality.reasons.length > 0 && <ul className="notes small">{r.originality.reasons.map((x, i) => <li key={i}>{x}</li>)}</ul>}

          {r.source_video && (
            <div className="card">
              <strong>{t("ri_source")}: {r.source_video.name}</strong> <span className="small muted">({r.source_video.source || "—"}, {r.source_video.license || t("ri_no_licence")})</span>
              {r.confirmation ? (
                <p className="small"><FiCheckCircle aria-hidden="true" /> {r.bases[r.confirmation.basis]} · {fmtDate(r.confirmation.created_at)}{r.confirmation.note ? ` · ${r.confirmation.note}` : ""}
                  {" "}<button className="ghost small" onClick={revoke} disabled={busy}>{t("ri_revoke")}</button></p>
              ) : (
                <>
                  <fieldset><legend>{t("ri_confirm_q")}</legend>
                    {Object.entries(r.bases).map(([k, label]) => (
                      <label key={k} className="row gap"><input type="radio" name="basis" checked={basis === k} onChange={() => setBasis(k)} /> {label}</label>
                    ))}
                  </fieldset>
                  <Field label={t("ri_note")}><input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} placeholder={t("ri_note_ph")} /></Field>
                  <button onClick={confirm} disabled={busy}>{t("ri_confirm")}</button>
                </>
              )}
            </div>
          )}

          <h3>{t("ri_licences")}</h3>
          {r.licences.length === 0 ? <p className="small muted">{t("ri_no_assets")}</p> : (
            <table className="table">
              <thead><tr><th>{t("ri_asset")}</th><th>{t("ri_licence")}</th><th>{t("ri_commercial")}</th><th></th></tr></thead>
              <tbody>{r.licences.map((x, i) => (
                <tr key={i}><td>{x.name} <span className="small muted">{x.kind}</span></td><td>{x.license || "—"}</td>
                  <td>{x.commercial === true ? t("ri_yes") : x.commercial === false ? t("ri_no") : "?"}</td>
                  <td><span className={`chip ${CLS[x.status]}`}>{x.status}</span> <span className="small muted">{x.note}</span></td></tr>
              ))}</tbody>
            </table>
          )}
          {r.credits.length > 0 && <p className="small">{t("ri_credits")}: {r.credits.join(" · ")}</p>}

          <h3>{t("ri_duplicates")}</h3>
          {!dups && r.duplicates.compared === 0 ? <p className="small muted">{t("ri_dups_off")}</p> :
            r.duplicates.matches.length === 0 ? <p className="small">{t("ri_no_dups")} ({r.duplicates.compared})</p> : (
              <ul className="notes">{r.duplicates.matches.map((m) => <li key={m.job_id + m.file}>{m.title} · {Math.round(m.similarity * 100)}% · {t(`ri_${m.level}`)}</li>)}</ul>
            )}

          {r.disclosure.length > 0 && (
            <>
              <h3>{t("ri_disclosure")}</h3>
              <ul className="notes small">{r.disclosure.map((d, i) => <li key={i}><strong>{d.what}</strong>: {d.needed}</li>)}</ul>
            </>
          )}

          <h3>{t("ri_platforms")}</h3>
          {Object.entries(r.platforms).map(([p, items]) => (
            <div key={p}>
              <strong>{PLAT[p]}</strong>
              <ul className="notes small">{items.map((i) => (
                <li key={i.id}><span className={`chip ${CLS[i.status]}`}>{t(`ri_cs_${i.status}`)}</span> {i.text}
                  {i.source && <> · <a href={i.source.url} target="_blank" rel="noreferrer noopener">{i.source.name}</a> <span className="muted">({t("ri_checked")} {i.source.checked})</span></>}</li>
              ))}</ul>
            </div>
          ))}
          <p className="small muted">{r.note}</p>
        </>
      )}
    </section>
  );
}
