import { FiAward, FiDownload, FiSave, FiTrash2, FiUpload } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

const PLAT = { youtube: "YouTube", facebook: "Facebook", tiktok: "TikTok" };
const PREFIX = { youtube: "yt_", facebook: "fb_", tiktok: "tt_" };
const ST_CLS = { met: "done", not_met: "failed", unknown: "", numbers_met: "done", not_yet: "queued" };
const num = (v) => (v === null || v === undefined ? "—" : Number(v).toLocaleString());
const money = (v, cur) => `${Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${cur}`;
const today = () => new Date().toISOString().slice(0, 10);

function Check({ c }) {
  const { t } = useI18n();
  if (c.any) {
    return (
      <li>{t("mo_one_of")}: <span className={`chip ${ST_CLS[c.status]}`}>{t(`mo_st_${c.status}`)}</span>
        <ul className="notes">{c.any.map((x, i) => <Check key={i} c={x} />)}</ul>
      </li>
    );
  }
  return (
    <li>
      <span className={`chip ${ST_CLS[c.status]}`}>{t(`mo_st_${c.status}`)}</span> {c.text}
      {c.target !== undefined && <> · {num(c.value)} / {num(c.target)}{c.as_of ? <span className="muted"> ({c.as_of})</span> : null}</>}
      {c.progress !== null && c.progress !== undefined && <div className="progress" aria-label={`${c.progress}%`}><div style={{ width: `${c.progress}%` }} /></div>}
    </li>
  );
}

function Center() {
  const { t } = useI18n();
  const toast = useToast();
  const [c, setC] = useState(null);
  const [vals, setVals] = useState({});
  const [flags, setFlags] = useState({});
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const fill = (d) => {
    setC(d);
    setVals(Object.fromEntries(Object.entries(d.metrics).map(([k, m]) => [k, m.value ?? ""])));
    setFlags(Object.fromEntries(Object.entries(d.flags).map(([k, f]) => [k, f.value])));
  };
  useEffect(() => { api("/api/money/center").then(fill).catch(setError); }, []);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const values = Object.fromEntries(Object.entries(vals).map(([k, v]) => [k, v === "" ? null : Number(v)]));
      fill(await api("/api/money/metrics", { method: "PUT", json: { values, flags } }));
      toast(t("saved"));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  if (!c) return <section className="card"><ErrorBox error={error} />{!error && <Spinner />}</section>;
  return (
    <>
      <section className="card">
        <h2><FiAward className="inline-icon" aria-hidden="true" /> {t("mo_center")}</h2>
        <p className="small muted">{c.note}</p>
        <div className="grid-2">
          {c.programs.map((p) => (
            <div key={p.id} className="card">
              <h3>{p.name} <span className={`chip ${ST_CLS[p.status]}`}>{t(`mo_st_${p.status}`)}</span></h3>
              <ul className="notes small">{p.checks.map((x, i) => <Check key={i} c={x} />)}</ul>
              {p.notes.map((n, i) => <p key={i} className="small muted">{n}</p>)}
              <p className="small"><a href={p.source.url} target="_blank" rel="noreferrer noopener">{p.source.name}</a> <span className="muted">({t("ri_checked")} {p.source.checked})</span></p>
            </div>
          ))}
        </div>
      </section>
      <section className="card">
        <h2>{t("mo_your_numbers")}</h2>
        <p className="small muted">{t("mo_numbers_d")}</p>
        {Object.entries(PLAT).map(([pl, label]) => (
          <fieldset key={pl}><legend>{label}</legend>
            <div className="grid-2">
              {Object.entries(c.metrics).filter(([, m]) => m.platform === pl).map(([k, m]) => (
                <Field key={k} label={m.label} hint={`${m.help}${m.as_of ? ` · ${m.as_of}` : ""}`}>
                  <input type="number" min={0} value={vals[k]} placeholder={t("mo_unknown")} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} />
                </Field>
              ))}
            </div>
            {Object.entries(c.flags).filter(([k]) => k.startsWith(PREFIX[pl])).map(([k, f]) => (
              <Field key={k} label={f.label}>
                <Select value={flags[k] === null || flags[k] === undefined ? "" : flags[k] ? "yes" : "no"}
                  onChange={(v) => setFlags({ ...flags, [k]: v === "" ? null : v === "yes" })}
                  options={[{ value: "", label: t("mo_unknown") }, { value: "yes", label: t("ri_yes") }, { value: "no", label: t("ri_no") }]} />
              </Field>
            ))}
          </fieldset>
        ))}
        <button onClick={save} disabled={busy}>{busy ? <Spinner /> : <FiSave aria-hidden="true" />} {t("save")}</button>
        <ErrorBox error={error} />
      </section>
    </>
  );
}

const DIMS = ["month", "platform", "account", "video", "lang", "category", "type"];

function Revenue() {
  const { t } = useI18n();
  const toast = useToast();
  const [f, setF] = useState({ start: "", end: "", platform: "" });
  const [sum, setSum] = useState(null);
  const [rows, setRows] = useState([]);
  const [dim, setDim] = useState("month");
  const [e, setE] = useState({ day: today(), platform: "youtube", type: "platform", status: "actual", amount: "", currency: "USD", account: "", video_title: "", lang: "", category: "", note: "" });
  const [imp, setImp] = useState({ text: "", platform: "youtube", status: "reported", currency: "USD" });
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState(null);
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
  const load = useCallback(() => {
    api(`/api/money/summary?${qs}`).then(setSum).catch(setError);
    api(`/api/money/entries?${qs}`).then(setRows).catch(setError);
  }, [qs]);
  useEffect(load, [load]);
  const add = async () => {
    setError(null);
    try {
      await api("/api/money/entries", { method: "POST", json: { ...e, amount: Number(e.amount) } });
      setE({ ...e, amount: "", note: "" });
      toast(t("saved"));
      load();
    } catch (x) {
      setError(x);
    }
  };
  const del = async (id) => {
    if (!(await ask(t("mo_confirm_delete"), { danger: true }))) return;
    await api(`/api/money/entries/${id}`, { method: "DELETE" }).catch(setError);
    load();
  };
  const runImport = async (dry) => {
    setError(null);
    try {
      const r = await api("/api/money/import", { method: "POST", json: { ...imp, dry_run: dry } });
      setPreview(r);
      if (!dry) { toast(`${t("mo_imported")}: ${r.imported}`); setImp({ ...imp, text: "" }); setPreview(null); load(); }
    } catch (x) {
      setError(x);
    }
  };
  const readFile = (file) => file && file.text().then((text) => setImp({ ...imp, text }));
  const curs = Object.entries(sum?.currencies || {});
  return (
    <>
      <section className="card">
        <h2>{t("mo_revenue")}</h2>
        <p className="small muted">{sum?.note}</p>
        <div className="row gap wrap">
          <Field label={t("mo_from")}><input type="date" value={f.start} onChange={(x) => setF({ ...f, start: x.target.value })} /></Field>
          <Field label={t("mo_to")}><input type="date" value={f.end} onChange={(x) => setF({ ...f, end: x.target.value })} /></Field>
          <Field label={t("platform")}><Select value={f.platform} onChange={(v) => setF({ ...f, platform: v })} options={[{ value: "", label: t("mo_all") }, ...Object.entries(PLAT).map(([v, l]) => ({ value: v, label: l })), { value: "other", label: t("mo_other") }]} /></Field>
          <Field label={t("mo_group_by")}><Select value={dim} onChange={setDim} options={DIMS.map((d) => ({ value: d, label: t(`mo_dim_${d}`) }))} /></Field>
          <a className="button ghost" href={`/api/money/export.csv?${qs}`} download><FiDownload aria-hidden="true" /> CSV</a>
        </div>
        {curs.length === 0 ? <Empty>{t("mo_empty")}</Empty> : curs.map(([cur, d]) => {
          const groups = d.by[dim];
          const max = Math.max(1, ...groups.map((g) => Math.abs(g.actual.net) + Math.abs(g.reported.net) + Math.abs(g.estimate.net)));
          return (
            <div key={cur}>
              <div className="row gap wrap">
                {["actual", "reported", "estimate"].map((s) => (
                  <div key={s} className="card stat">
                    <div className="small muted">{t(`mo_status_${s}`)}</div>
                    <strong>{money(d.totals[s].net, cur)}</strong>
                    <div className="small muted">{t("mo_income")} {money(d.totals[s].income, cur)} · {t("mo_costs")} {money(d.totals[s].costs, cur)}</div>
                  </div>
                ))}
              </div>
              <table className="table">
                <thead><tr><th>{t(`mo_dim_${dim}`)}</th><th>{t("mo_status_actual")}</th><th>{t("mo_status_reported")}</th><th>{t("mo_status_estimate")}</th><th aria-hidden="true"></th></tr></thead>
                <tbody>{groups.map((g) => (
                  <tr key={g.key}><td>{g.key}</td><td>{money(g.actual.net, cur)}</td><td>{money(g.reported.net, cur)}</td><td className="muted">{money(g.estimate.net, cur)}</td>
                    <td style={{ minWidth: 120 }}><div className="bar-stack" aria-hidden="true">
                      {["actual", "reported", "estimate"].map((s) => <span key={s} className={`bar-${s}`} style={{ width: `${(Math.abs(g[s].net) / max) * 100}%` }} />)}
                    </div></td></tr>
                ))}</tbody>
              </table>
            </div>
          );
        })}
      </section>
      <section className="card">
        <h2>{t("mo_add")}</h2>
        <div className="grid-2">
          <Field label={t("date")}><input type="date" value={e.day} onChange={(x) => setE({ ...e, day: x.target.value })} /></Field>
          <Field label={t("mo_amount")}><input type="number" min={0} step="0.01" value={e.amount} onChange={(x) => setE({ ...e, amount: x.target.value })} /></Field>
          <Field label={t("mo_currency")}><input value={e.currency} maxLength={3} onChange={(x) => setE({ ...e, currency: x.target.value.toUpperCase() })} /></Field>
          <Field label={t("mo_type")}><Select value={e.type} onChange={(v) => setE({ ...e, type: v })} options={["platform", "ads", "affiliate", "sponsorship", "other_income", "cost"].map((v) => ({ value: v, label: t(`mo_type_${v}`) }))} /></Field>
          <Field label={t("mo_status")}><Select value={e.status} onChange={(v) => setE({ ...e, status: v })} options={["actual", "reported", "estimate"].map((v) => ({ value: v, label: t(`mo_status_${v}`) }))} /></Field>
          <Field label={t("platform")}><Select value={e.platform} onChange={(v) => setE({ ...e, platform: v })} options={[...Object.entries(PLAT).map(([v, l]) => ({ value: v, label: l })), { value: "other", label: t("mo_other") }, { value: "", label: "—" }]} /></Field>
          <Field label={t("mo_account")}><input value={e.account} maxLength={120} onChange={(x) => setE({ ...e, account: x.target.value })} /></Field>
          <Field label={t("mo_video")}><input value={e.video_title} maxLength={200} onChange={(x) => setE({ ...e, video_title: x.target.value })} /></Field>
          <Field label={t("as_language")}><Select value={e.lang} onChange={(v) => setE({ ...e, lang: v })} options={[{ value: "", label: "—" }, { value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }]} /></Field>
          <Field label={t("mo_category")}><input value={e.category} maxLength={60} onChange={(x) => setE({ ...e, category: x.target.value })} /></Field>
        </div>
        <Field label={t("mo_note")}><input value={e.note} maxLength={500} onChange={(x) => setE({ ...e, note: x.target.value })} /></Field>
        <button onClick={add} disabled={!e.amount || !/^[A-Z]{3}$/.test(e.currency)}><FiSave aria-hidden="true" /> {t("mo_add")}</button>
        <ErrorBox error={error} />
      </section>
      <section className="card">
        <h2><FiUpload className="inline-icon" aria-hidden="true" /> {t("mo_import")}</h2>
        <p className="small muted">{t("mo_import_d")}</p>
        <div className="row gap wrap">
          <input type="file" accept=".csv,text/csv" onChange={(x) => readFile(x.target.files?.[0])} aria-label={t("mo_import")} />
          <Select value={imp.platform} onChange={(v) => setImp({ ...imp, platform: v })} options={[...Object.entries(PLAT).map(([v, l]) => ({ value: v, label: l })), { value: "other", label: t("mo_other") }]} />
          <Select value={imp.status} onChange={(v) => setImp({ ...imp, status: v })} options={["reported", "actual", "estimate"].map((v) => ({ value: v, label: t(`mo_status_${v}`) }))} />
          <button className="ghost" onClick={() => runImport(true)} disabled={imp.text.length < 10}>{t("mo_preview")}</button>
          {preview && <button onClick={() => runImport(false)} disabled={!preview.imported}>{t("mo_import_go")} ({preview.imported})</button>}
        </div>
        {preview && <p className="small">{t("mo_rows")}: {preview.rows} · {t("mo_imported")}: {preview.imported} · {t("mo_skipped")}: {preview.skipped_rows.join(", ") || "—"}</p>}
      </section>
      <section className="card">
        <h2>{t("mo_entries")} ({rows.length})</h2>
        {rows.length === 0 ? <Empty>{t("mo_empty")}</Empty> : (
          <table className="table">
            <thead><tr><th>{t("date")}</th><th>{t("platform")}</th><th>{t("mo_type")}</th><th>{t("mo_status")}</th><th>{t("mo_amount")}</th><th>{t("mo_video")}</th><th></th></tr></thead>
            <tbody>{rows.slice(0, 300).map((r) => (
              <tr key={r.id}><td>{r.day}</td><td>{PLAT[r.platform] || r.platform || "—"}</td><td>{t(`mo_type_${r.type}`)}</td><td>{t(`mo_status_${r.status}`)}</td>
                <td>{r.type === "cost" ? "−" : ""}{money(r.amount, r.currency)}</td><td>{r.video_title || r.account || r.note}</td>
                <td><button className="ghost small danger-text" onClick={() => del(r.id)} aria-label={t("delete")}><FiTrash2 aria-hidden="true" /></button></td></tr>
            ))}</tbody>
          </table>
        )}
      </section>
    </>
  );
}

export default function Money() {
  const { t } = useI18n();
  const [tab, setTab] = useState("center");
  return (
    <div className="page">
      <header className="page-head">
        <h1>{t("nav_money")}</h1>
        <p className="muted">{t("mo_d")}</p>
      </header>
      <div className="tabs" role="tablist">
        {["center", "revenue"].map((k) => <button key={k} role="tab" className="ghost" aria-selected={tab === k} onClick={() => setTab(k)}>{t(`mo_tab_${k}`)}</button>)}
      </div>
      {tab === "center" ? <Center /> : <Revenue />}
    </div>
  );
}
