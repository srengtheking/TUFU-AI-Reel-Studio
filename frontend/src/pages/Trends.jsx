import { FiActivity, FiRefreshCw, FiSearch, FiZap } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate, loadLocal, saveLocal } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle } from "../components/ui.jsx";
import { KeyField } from "./AIVideo.jsx";

const n = (v) => (v === null || v === undefined ? null : Math.round(v).toLocaleString());
const dur = (s) => (s === null || s === undefined ? "—" : s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);

function Num({ v }) {
  const { t } = useI18n();
  return v === null || v === undefined ? <em className="muted">{t("tr_hidden")}</em> : n(v);
}

function Insights({ ins, onKeyword }) {
  const { t } = useI18n();
  return (
    <div>
      <div className="row gap wrap">
        {ins.short_share !== null && <span className="chip">{t("tr_short_share")}: {Math.round(ins.short_share * 100)}%</span>}
        {ins.khmer_share !== null && <span className="chip">{t("tr_khmer_share")}: {Math.round(ins.khmer_share * 100)}%</span>}
        {ins.median_duration_s !== null && <span className="chip">{t("tr_median_dur")}: {dur(Math.round(ins.median_duration_s))}</span>}
        {ins.median_views_per_hour !== null && <span className="chip">{t("tr_median_vph")}: {n(ins.median_views_per_hour)}</span>}
      </div>
      {ins.keywords.length > 0 && (
        <>
          <h3>{t("tr_keywords")}</h3>
          <div className="row gap wrap">
            {ins.keywords.map((k) => (
              <button key={k.keyword} type="button" className="chip ghost" onClick={() => onKeyword(k.keyword)} title={t("tr_search_kw")}>
                {k.keyword} <span className="muted">×{k.videos}</span>
              </button>
            ))}
          </div>
        </>
      )}
      {ins.hashtags.length > 0 && <p className="small">{t("tr_hashtags")}: {ins.hashtags.map((h) => `${h.tag} (${h.videos})`).join(" · ")}</p>}
      {ins.publish_hours.length > 0 && <p className="small muted">{t("tr_hours")}: {ins.publish_hours.map((h) => `${String(h.hour).padStart(2, "0")}:00 (${h.videos})`).join(", ")} ({ins.timezone})</p>}
    </div>
  );
}

function Ideas({ data }) {
  const { t, lang: uiLang } = useI18n();
  const [lang, setLang] = useState(uiLang === "km" ? "km" : "en");
  const [useLlm, setUseLlm] = useState(true);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setRes(await api("/api/trends/ideas", { method: "POST", json: {
        titles: data.videos.slice(0, 30).map((v) => v.title), keywords: data.insights.keywords.slice(0, 10).map((k) => k.keyword), lang, use_llm: useLlm } }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const make = (idea) => {
    const d = loadLocal("tufu.draft.auto", {});
    saveLocal("tufu.draft.auto", { ...d, topic: idea.topic, lang, ownScript: false, script: "", jobId: null });
    location.hash = "#/create/auto";
  };
  return (
    <section className="card">
      <h2>{t("tr_ideas")}</h2>
      <div className="row gap wrap">
        <Select value={lang} onChange={setLang} aria-label={t("as_language")} options={[{ value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }]} />
        <Toggle checked={useLlm} onChange={setUseLlm} label={t("tr_use_ai")} />
        <button onClick={run} disabled={busy}>{busy ? <Spinner /> : <FiZap aria-hidden="true" />} {t("tr_get_ideas")}</button>
      </div>
      {busy && useLlm && <p className="small muted">{t("tr_ai_slow")}</p>}
      <ErrorBox error={error} />
      {res && (
        <>
          <ul className="notes">
            {res.ideas.map((i, k) => (
              <li key={k}>
                <strong>{i.topic}</strong> <span className="small muted">— {i.angle} ({i.keyword})</span>
                <div><button className="ghost small" onClick={() => make(i)}>{t("tr_make_reel")}</button></div>
              </li>
            ))}
          </ul>
          <p className="small muted">{res.note} · <span className="chip small">{res.basis === "ai" ? t("tr_basis_ai") : t("tr_basis_rule")}</span></p>
        </>
      )}
    </section>
  );
}

export default function Trends() {
  const { t } = useI18n();
  const [st, setSt] = useState(null);
  const [cats, setCats] = useState([]);
  const [tab, setTab] = useState("trending");
  const [region, setRegion] = useState("KH");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState({ query: "", days: 7, lang: "", shorts: true });
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const loadStatus = useCallback(() => api("/api/trends/status").then((s) => { setSt(s); return s; }).catch(setError), []);
  useEffect(() => {
    loadStatus().then((s) => s?.region && setRegion(s.region));
  }, [loadStatus]);
  useEffect(() => {
    if (st?.auth?.mode) api(`/api/trends/categories?region=${region}`).then(setCats).catch(() => setCats([]));
  }, [region, st?.auth?.mode]);
  const go = async (kind, refresh = false, override = null) => {
    setBusy(true);
    setError(null);
    try {
      const body = kind === "trending" ? { region, category, refresh } : { ...q, ...(override || {}), region, refresh };
      setData(await api(`/api/trends/${kind}`, { method: "POST", json: body }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      loadStatus();
    }
  };
  const searchKeyword = (k) => {
    setTab("search");
    setQ((x) => ({ ...x, query: k }));
  };
  const noAuth = st && !st.auth.mode;
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiActivity className="inline-icon" aria-hidden="true" /> {t("nav_trends")}</h1>
        <p className="muted">{t("tr_d")}</p>
      </header>
      {!st ? <Spinner /> : (
        <section className="card">
          <p className="small">
            {st.auth.mode ? `${t("tr_using")}: ${st.auth.mode === "api_key" ? t("tr_api_key") : `${t("tr_account")} ${st.auth.label}`}` : t("tr_no_auth")}
            {" · "}{t("tr_quota")}: <strong>{st.quota.used}/{st.quota.limit}</strong> {t("tr_units")} ({t("tr_resets")})
            {" · "}{t("tr_cache")} {st.cache_hours} h
          </p>
          {noAuth && <Empty action={<a className="button" href="#/accounts">{t("nav_accounts")}</a>}>{t("tr_no_auth_long")}</Empty>}
          <details>
            <summary className="small">{t("tr_key_optional")}</summary>
            <KeyField name="YOUTUBE_API_KEY" label="YouTube Data API key" info={st.key_info} onSaved={loadStatus} />
          </details>
        </section>
      )}
      {st && !noAuth && (
        <section className="card">
          <div className="row gap wrap" role="tablist">
            <button role="tab" aria-selected={tab === "trending"} className={tab === "trending" ? "" : "ghost"} onClick={() => setTab("trending")}>{t("tr_tab_trending")}</button>
            <button role="tab" aria-selected={tab === "search"} className={tab === "search" ? "" : "ghost"} onClick={() => setTab("search")}>{t("tr_tab_search")}</button>
          </div>
          <div className="grid-2">
            <Field label={t("tr_region")}><Select value={region} onChange={setRegion} options={st.regions.map((r) => ({ value: r, label: r }))} /></Field>
            {tab === "trending" ? (
              <Field label={t("tr_category")}><Select value={category} onChange={setCategory} options={[{ value: "", label: t("all") }, ...cats.map((c) => ({ value: c.id, label: c.title }))]} /></Field>
            ) : (
              <Field label={t("tr_keyword")}>
                <input value={q.query} maxLength={100} onChange={(e) => setQ({ ...q, query: e.target.value })} onKeyDown={(e) => e.key === "Enter" && q.query.trim().length >= 2 && go("search")} placeholder="Angkor, ម្ហូបខ្មែរ…" />
              </Field>
            )}
            {tab === "search" && (
              <>
                <Field label={t("tr_days")}><Select value={String(q.days)} onChange={(v) => setQ({ ...q, days: Number(v) })} options={[1, 3, 7, 14, 30].map((d) => ({ value: String(d), label: `${d}` }))} /></Field>
                <Field label={t("as_language")}><Select value={q.lang} onChange={(v) => setQ({ ...q, lang: v })} options={[{ value: "", label: t("all") }, { value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }]} /></Field>
              </>
            )}
          </div>
          {tab === "search" && <Toggle checked={q.shorts} onChange={(v) => setQ({ ...q, shorts: v })} label={t("tr_shorts_only")} />}
          <div className="row gap wrap">
            <button onClick={() => go(tab)} disabled={busy || (tab === "search" && q.query.trim().length < 2)}>
              {busy ? <Spinner /> : tab === "search" ? <FiSearch aria-hidden="true" /> : <FiActivity aria-hidden="true" />} {tab === "search" ? t("tr_search") : t("tr_load")}
            </button>
            <span className="small muted">{t("tr_cost")}: {tab === "search" ? st.costs.search + st.costs.videos : st.costs.videos} {t("tr_units")}</span>
          </div>
          <ErrorBox error={error} />
        </section>
      )}
      {data && (
        <>
          <section className="card">
            <div className="row between wrap">
              <h2>{data.kind === "search" ? `“${data.params.query}”` : `${t("tr_tab_trending")} · ${data.params.region}`} <span className="small muted">({data.videos.length})</span></h2>
              <span className="small muted">
                {data.cached ? t("tr_cached") : t("tr_fresh")} {fmtDate(data.fetched_at)}{" "}
                <button className="ghost small" onClick={() => go(data.kind, true)} disabled={busy}><FiRefreshCw aria-hidden="true" /> {t("tr_refresh")}</button>
              </span>
            </div>
            {data.videos.length === 0 ? <Empty>{t("tr_none")}</Empty> : (
              <>
                <Insights ins={data.insights} onKeyword={searchKeyword} />
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th /><th>{t("title")}</th><th>{t("tr_views")}</th><th>{t("tr_vph")}</th><th>{t("tr_likes")}</th><th>{t("tr_comments")}</th><th>{t("tr_length")}</th><th>{t("tr_published")}</th></tr></thead>
                    <tbody>
                      {data.videos.map((v) => (
                        <tr key={v.id}>
                          <td>{v.thumbnail && <img src={v.thumbnail} alt="" width={96} height={54} loading="lazy" referrerPolicy="no-referrer" style={{ borderRadius: 6, objectFit: "cover" }} />}</td>
                          <td>{v.url ? <a href={v.url} target="_blank" rel="noreferrer noopener">{v.title}</a> : v.title}<div className="small muted">{v.channel}{v.is_short && <span className="chip small">≤3 min</span>}</div></td>
                          <td><Num v={v.views} /></td>
                          <td>{n(v.views_per_hour) ?? "—"}</td>
                          <td><Num v={v.likes} /></td>
                          <td><Num v={v.comments} /></td>
                          <td>{dur(v.duration_s)}</td>
                          <td className="small">{fmtDate(v.published_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            <p className="small muted">{data.note} {t("tr_untrusted")}</p>
          </section>
          {data.videos.length > 0 && <Ideas data={data} />}
        </>
      )}
    </div>
  );
}
