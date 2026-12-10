import { FiBookOpen, FiCheckCircle, FiSearch, FiTarget, FiUsers } from "react-icons/fi";
import { useState } from "react";
import { api, fmtDate } from "../services/api.js";
import { useI18n } from "../i18n/i18n.jsx";
import { Empty, ErrorBox, Field, Select, Spinner, Toggle } from "../components/ui.jsx";

const n = (v) => (v === null || v === undefined ? "—" : Math.round(v).toLocaleString());

export function Sources({ sources }) {
  const { t } = useI18n();
  if (!sources?.length) return null;
  return (
    <details className="small">
      <summary>{t("rs_sources")} ({sources.length})</summary>
      <ul className="notes">
        {sources.map((s, i) => (
          <li key={i}>
            {s.url ? <a href={s.url} target="_blank" rel="noreferrer noopener">{s.name}</a> : s.name}
            {" "}<span className="muted">· {t("rs_retrieved")} {fmtDate(s.retrieved_at)}</span>
            <div className="muted">{s.evidence}</div>
          </li>
        ))}
      </ul>
    </details>
  );
}

const STATUS_CLS = { supported: "done", partial: "", check_numbers: "failed", not_found: "cancelled" };

function Result({ r, onKeyword }) {
  const { t } = useI18n();
  const d = r.data;
  return (
    <section className="card">
      <h2>{t(`rs_kind_${r.kind}`)} {r.query && r.kind !== "discover" ? `· “${r.query}”` : ""}</h2>
      {d.wikipedia_top && (
        <>
          <h3>{t("rs_wiki_top")}</h3>
          <div className="row gap wrap">{d.wikipedia_top.map((a) => <button key={a.title} className="chip ghost" onClick={() => onKeyword(a.title)}>{a.title} <span className="muted">{n(a.views)}</span></button>)}</div>
        </>
      )}
      {d.wikipedia_top_en && (
        <>
          <h3>{t("rs_wiki_top_en")}</h3>
          <div className="row gap wrap">{d.wikipedia_top_en.map((a) => <button key={a.title} className="chip ghost" onClick={() => onKeyword(a.title)}>{a.title} <span className="muted">{n(a.views)}</span></button>)}</div>
        </>
      )}
      {d.youtube_keywords && <p className="small">YouTube: {d.youtube_keywords.map((k) => k.keyword).join(", ")}</p>}
      {d.interest && (
        <table className="table">
          <thead><tr><th>{t("rs_article")}</th><th>{t("rs_last7")}</th><th>{t("rs_change")}</th></tr></thead>
          <tbody>{d.interest.map((p) => <tr key={p.title}><td><a href={p.article_url} target="_blank" rel="noreferrer noopener">{p.title}</a></td><td>{n(p.last7)}</td><td>{p.change_pct === null ? "—" : `${p.change_pct > 0 ? "+" : ""}${p.change_pct}%`}</td></tr>)}</tbody>
        </table>
      )}
      {d.related?.length > 0 && <p>{t("rs_related")}: <span className="row gap wrap">{d.related.map((x) => <button key={x} className="chip ghost" onClick={() => onKeyword(x)}>{x}</button>)}</span></p>}
      {d.youtube && <p className="small">YouTube (7 {t("rs_days")}): {d.youtube.videos} · {t("tr_median_vph")}: {n(d.youtube.median_views_per_hour)} · {d.youtube.keywords.map((k) => k.keyword).join(", ")}</p>}
      {d.channel && (
        <>
          <p><a href={d.channel.url} target="_blank" rel="noreferrer noopener">{d.channel.title}</a> · {t("rs_subs")}: {n(d.channel.subscribers)} · {t("rs_per_week")}: {d.uploads_per_week ?? "—"} · {t("tr_median_vph")}: {n(d.insights.median_views_per_hour)}</p>
          <p className="small">{t("tr_keywords")}: {d.insights.keywords.map((k) => k.keyword).join(", ")}</p>
          <ul className="notes small">{d.recent.slice(0, 10).map((v) => <li key={v.id}><a href={v.url} target="_blank" rel="noreferrer noopener">{v.title}</a> · {n(v.views)} · {fmtDate(v.published_at)}</li>)}</ul>
        </>
      )}
      {d.claims && (
        <ul className="notes">
          {d.claims.map((c, i) => (
            <li key={i}>
              <span className={`chip ${STATUS_CLS[c.status]}`}>{t(`rs_st_${c.status}`)}</span> {c.claim}
              {c.match?.missing_names?.length > 0 && <div className="small danger-text">{t("rs_missing_names")}: {c.match.missing_names.join(", ")}</div>}
              {c.match && <div className="small muted">↳ <a href={c.match.url} target="_blank" rel="noreferrer noopener">{c.match.source}</a>: {c.match.evidence.slice(0, 220)}…</div>}
            </li>
          ))}
        </ul>
      )}
      {d.note && <p className="small muted">{d.note}</p>}
      <Sources sources={r.sources} />
    </section>
  );
}

export default function Research() {
  const { t, lang: ui } = useI18n();
  const [tab, setTab] = useState("discover");
  const [lang, setLang] = useState(ui === "km" ? "km" : "en");
  const [yt, setYt] = useState(false);
  const [q, setQ] = useState("");
  const [channel, setChannel] = useState("");
  const [text, setText] = useState("");
  const [res, setRes] = useState(null);
  const [extra, setExtra] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = async (path, body, method = "POST") => {
    setBusy(true);
    setError(null);
    try {
      const r = method === "GET" ? await api(path) : await api(path, { method, json: body });
      if (r.kind) { setRes(r); setExtra(null); } else { setExtra({ path, r }); setRes(null); }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const searchKeyword = (k) => {
    setTab("keyword");
    setQ(k);
    run("/api/research/keyword", { query: k, lang, include_youtube: false });
  };
  const TABS = ["discover", "keyword", "competitor", "verify", "gaps", "audience"];
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiBookOpen className="inline-icon" aria-hidden="true" /> {t("nav_research")}</h1>
        <p className="muted">{t("rs_d")}</p>
      </header>
      <section className="card">
        <div className="row gap wrap" role="tablist">
          {TABS.map((k) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "" : "ghost"} onClick={() => setTab(k)}>{t(`rs_tab_${k}`)}</button>)}
        </div>
        {["discover", "keyword", "verify", "gaps"].includes(tab) && (
          <Field label={t("as_language")}><Select value={lang} onChange={setLang} options={[{ value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }]} /></Field>
        )}
        {(tab === "discover" || tab === "keyword") && <Toggle checked={yt} onChange={setYt} label={tab === "discover" ? t("rs_yt_trending") : t("rs_yt_search")} />}
        {tab === "discover" && <button onClick={() => run("/api/research/discover", { lang, include_youtube: yt })} disabled={busy}>{busy ? <Spinner /> : <FiTarget aria-hidden="true" />} {t("rs_discover")}</button>}
        {tab === "keyword" && (
          <div className="row gap wrap">
            <input value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} placeholder="Angkor Wat, ប្រាសាទ…" aria-label={t("tr_keyword")} onKeyDown={(e) => e.key === "Enter" && q.trim().length >= 2 && run("/api/research/keyword", { query: q, lang, include_youtube: yt })} />
            <button onClick={() => run("/api/research/keyword", { query: q, lang, include_youtube: yt })} disabled={busy || q.trim().length < 2}>{busy ? <Spinner /> : <FiSearch aria-hidden="true" />} {t("tr_search")}</button>
          </div>
        )}
        {tab === "competitor" && (
          <div className="row gap wrap">
            <input value={channel} maxLength={200} onChange={(e) => setChannel(e.target.value)} placeholder="@channel or https://www.youtube.com/@channel" aria-label={t("rs_channel")} />
            <button onClick={() => run("/api/research/competitor", { channel })} disabled={busy || channel.trim().length < 3}>{busy ? <Spinner /> : <FiSearch aria-hidden="true" />} {t("rs_analyze")}</button>
            <span className="small muted">{t("rs_competitor_cost")}</span>
          </div>
        )}
        {tab === "verify" && (
          <>
            <textarea rows={6} value={text} maxLength={6000} onChange={(e) => setText(e.target.value)} placeholder={t("rs_verify_ph")} aria-label={t("rs_tab_verify")} />
            <button onClick={() => run("/api/research/verify", { text, lang })} disabled={busy || text.trim().length < 10}>{busy ? <Spinner /> : <FiCheckCircle aria-hidden="true" />} {t("rs_verify")}</button>
          </>
        )}
        {tab === "gaps" && <button onClick={() => run(`/api/research/gaps?lang=${lang}`, null, "GET")} disabled={busy}>{busy ? <Spinner /> : <FiTarget aria-hidden="true" />} {t("rs_find_gaps")}</button>}
        {tab === "audience" && <button onClick={() => run("/api/research/audience", null, "GET")} disabled={busy}>{busy ? <Spinner /> : <FiUsers aria-hidden="true" />} {t("rs_audience")}</button>}
        <ErrorBox error={error} />
      </section>
      {res && <Result r={res} onKeyword={searchKeyword} />}
      {extra?.r?.gaps && (
        <section className="card">
          <h2>{t("rs_tab_gaps")}</h2>
          {extra.r.gaps.length === 0 ? <Empty>{t("rs_no_gaps")}</Empty> : (
            <ul className="notes">{extra.r.gaps.map((g) => <li key={g.keyword}><button className="chip ghost" onClick={() => searchKeyword(g.keyword)}>{g.keyword}</button> <span className="small muted">{g.evidence.join(" · ")}</span></li>)}</ul>
          )}
          <p className="small muted">{extra.r.note}</p>
        </section>
      )}
      {extra?.r?.top_keywords && (
        <section className="card">
          <h2>{t("rs_tab_audience")}</h2>
          <p className="small muted">{extra.r.note}</p>
          {extra.r.top_keywords.length > 0 && <p>{t("tr_keywords")}: {extra.r.top_keywords.map((k) => k.keyword).join(", ")}</p>}
          {extra.r.by_language.length > 0 && <p className="small">{t("og_by_language")}: {extra.r.by_language.map((g) => `${g.key} (${n(g.median)})`).join(", ")}</p>}
          {Object.keys(extra.r.comment_kinds).length > 0 && <p className="small">{t("nav_comments")}: {Object.entries(extra.r.comment_kinds).map(([k, v]) => `${t(`cm_kind_${k}`)} ${v}`).join(" · ")}</p>}
          {extra.r.recent_questions.length > 0 && <ul className="notes small">{extra.r.recent_questions.map((x, i) => <li key={i}>{x}</li>)}</ul>}
        </section>
      )}
    </div>
  );
}
