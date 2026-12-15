import { FiCheck, FiCopy, FiExternalLink, FiEyeOff, FiMessageCircle, FiRefreshCw, FiSend, FiUnlock, FiZap } from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Empty, ErrorBox, Select, Spinner, Toggle, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";

const KIND_CLS = { question: "", complaint: "failed", praise: "done", spam: "cancelled", other: "" };

function CommentCard({ c, replyEnabled, onChange }) {
  const { t } = useI18n();
  const toast = useToast();
  const [text, setText] = useState(c.draft || "");
  const [busy, setBusy] = useState("");
  const [useLlm, setUseLlm] = useState(true);
  useEffect(() => setText(c.draft || ""), [c.draft]);
  const run = async (key, fn) => {
    setBusy(key);
    try {
      const r = await fn();
      if (r) onChange(r);
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy("");
    }
  };
  const draft = () => run("draft", () => api(`/api/comments/${c.id}/draft`, { method: "POST", json: { use_llm: useLlm } }));
  const save = () => run("save", () => api(`/api/comments/${c.id}/draft`, { method: "PUT", json: { text } }));
  const ignore = (on) => run("ignore", () => api(`/api/comments/${c.id}/ignore`, { method: "POST", json: { ignored: on } }));
  const post = async () => {
    if (!(await ask(`${t("cm_confirm_post")}\n\n“${text.trim()}”`))) return;
    run("post", async () => {
      const r = await api(`/api/comments/${c.id}/reply`, { method: "POST", json: { text: text.trim(), confirm: true } });
      toast(t("cm_posted"));
      return r;
    });
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text.trim());
      toast(t("cm_copied"));
    } catch {
      toast(t("cm_copy_failed"), "error");
    }
  };
  const ytUrl = `https://www.youtube.com/watch?v=${encodeURIComponent(c.video_id)}&lc=${encodeURIComponent(c.id)}`;
  const open = c.status === "new" || c.status === "drafted";
  return (
    <li className="card" style={{ listStyle: "none" }}>
      <div className="row between wrap">
        <div className="row gap wrap">
          <span className={`chip ${KIND_CLS[c.kind]}`}>{t(`cm_kind_${c.kind}`)}</span>
          <strong>{c.author}</strong>
          <span className="small muted">{fmtDate(c.published_at)}{c.like_count ? ` · 👍 ${c.like_count}` : ""}</span>
        </div>
        <span className="small muted">{t(`cm_status_${c.status}`)}</span>
      </div>
      <p style={{ whiteSpace: "pre-wrap" }}>{c.text}</p>
      <p className="small muted">{t("cm_on_video")}: {c.video_url ? <a href={c.video_url} target="_blank" rel="noreferrer noopener">{c.video_title}</a> : c.video_title}</p>
      {c.status === "replied" && c.reply_text && <p className="small"><FiCheck aria-hidden="true" className="ok-text" /> {t("cm_your_reply")}: {c.reply_text}</p>}
      {c.status === "replied" && !c.reply_text && <p className="small muted">{t("cm_answered_on_yt")}</p>}
      {c.kind === "spam" && open && <p className="small danger-text">{t("cm_spam_hint")}</p>}
      {open && c.kind !== "spam" && (
        <>
          <textarea rows={2} value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} aria-label={t("cm_reply")} placeholder={t("cm_reply_ph")} />
          {c.draft_basis && <span className="chip small">{t(`cm_basis_${c.draft_basis}`)}</span>}
          {c.error && <div className="small danger-text">{c.error}</div>}
          <div className="row gap wrap">
            <Toggle checked={useLlm} onChange={setUseLlm} label={t("tr_use_ai")} />
            <button className="ghost small" onClick={draft} disabled={!!busy}>{busy === "draft" ? <Spinner /> : <FiZap aria-hidden="true" />} {t("cm_draft")}</button>
            <button className="ghost small" onClick={save} disabled={!!busy || text === (c.draft || "")}>{t("save")}</button>
            <button className="ghost small" onClick={copy} disabled={!text.trim()}><FiCopy aria-hidden="true" /> {t("cm_copy")}</button>
            <a className="button ghost small" href={ytUrl} target="_blank" rel="noreferrer noopener"><FiExternalLink aria-hidden="true" /> {t("cm_open_yt")}</a>
            <button className="small" onClick={post} disabled={!!busy || !replyEnabled || !text.trim()} title={replyEnabled ? "" : t("cm_need_enable")}>
              {busy === "post" ? <Spinner /> : <FiSend aria-hidden="true" />} {t("cm_post")}
            </button>
          </div>
        </>
      )}
      <div className="row gap">
        {open && <button className="ghost small" onClick={() => ignore(true)} disabled={!!busy}><FiEyeOff aria-hidden="true" /> {t("cm_ignore")}</button>}
        {c.status === "ignored" && <button className="ghost small" onClick={() => ignore(false)} disabled={!!busy}>{t("cm_restore")}</button>}
        {c.kind === "spam" && open && <a className="button ghost small" href={ytUrl} target="_blank" rel="noreferrer noopener">{t("cm_open_yt")}</a>}
      </div>
    </li>
  );
}

export default function Comments() {
  const { t } = useI18n();
  const toast = useToast();
  const [st, setSt] = useState(null);
  const [list, setList] = useState(null);
  const [status, setStatus] = useState("open");
  const [kind, setKind] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const load = useCallback(async () => {
    try {
      const [s, l] = await Promise.all([
        api("/api/comments/status"),
        api(`/api/comments?${new URLSearchParams({ status: status === "open" ? "" : status === "all" ? "" : status, kind })}`),
      ]);
      setSt(s);
      setList(status === "open" ? l.filter((c) => c.status === "new" || c.status === "drafted") : l);
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [status, kind]);
  useEffect(() => {
    load();
  }, [load]);
  const fetchNow = async () => {
    setBusy(true);
    try {
      const r = await api("/api/comments/fetch", { method: "POST" });
      toast(`${t("cm_checked")}: ${r.videos} · ${t("cm_new")}: ${r.new}${r.errors.length ? ` · ${r.errors.map((e) => e.message).join("; ")}` : ""}`, r.errors.length ? "error" : "info");
      r.notes.forEach((n) => toast(`${n.title}: ${n.message}`));
      load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const enable = async () => {
    if (!(await ask(t("cm_enable_confirm")))) return;
    try {
      const r = await api("/api/publish/oauth/youtube/start?comments=true", { method: "POST" });
      window.open(r.url, "_blank", "noopener");
      toast(t("cm_enable_after"));
    } catch (e) {
      toast(e.message, "error");
    }
  };
  const replace = (c) => setList((xs) => xs.map((x) => (x.id === c.id ? c : x)));
  return (
    <div className="page">
      <header className="page-head">
        <h1><FiMessageCircle className="inline-icon" aria-hidden="true" /> {t("nav_comments")}</h1>
        <p className="muted">{t("cm_d")}</p>
      </header>
      <ErrorBox error={error} />
      {st && (
        <section className="card">
          <div className="row between wrap">
            <div className="row gap wrap">
              <span className="chip">{t("cm_status_new")}: {st.by_status.new}</span>
              <span className="chip">{t("cm_status_drafted")}: {st.by_status.drafted}</span>
              <span className="chip">{t("cm_kind_question")}: {st.open_by_kind.question}</span>
              <span className="chip">{t("cm_kind_complaint")}: {st.open_by_kind.complaint}</span>
              <span className="chip">{t("cm_status_replied")}: {st.by_status.replied}</span>
            </div>
            <button onClick={fetchNow} disabled={busy || !st.accounts}>{busy ? <Spinner /> : <FiRefreshCw aria-hidden="true" />} {t("cm_fetch")}</button>
          </div>
          <p className="small muted">
            {st.refresh_hours ? `${t("cm_auto")} ${st.refresh_hours} h` : t("cm_auto_off")} · {t("cm_videos")}: {st.tracked_videos}
            {st.last_fetch ? ` · ${t("wr_last_fetch")}: ${fmtDate(st.last_fetch)}` : ""} · {t("tr_quota")}: {st.quota.used}/{st.quota.limit} {t("tr_units")}
            {" · "}{t("cm_cap")}: {st.replies_per_hour}/h
          </p>
          {st.errors.length > 0 && <div className="small danger-text">{st.errors.map((e) => `${e.title}: ${e.last_error}`).join(" · ")}</div>}
          {!st.accounts ? <Empty action={<a className="button" href="#/accounts">{t("nav_accounts")}</a>}>{t("cm_no_account")}</Empty> : !st.reply_enabled && (
            <div className="row gap wrap">
              <span className="small">{st.read_via === "api_key" ? t("cm_read_key") : t("cm_reply_off")}</span>
              <button className="ghost small" onClick={enable}><FiUnlock aria-hidden="true" /> {t("cm_enable")}</button>
              <button className="ghost small" onClick={load}><FiRefreshCw aria-hidden="true" /> {t("tr_refresh")}</button>
            </div>
          )}
          <p className="small muted">{t("cm_policy")}</p>
        </section>
      )}
      <section className="card">
        <div className="row gap wrap">
          <Select value={status} onChange={setStatus} aria-label={t("status")} options={["open", "replied", "ignored", "all"].map((s) => ({ value: s, label: t(`cm_filter_${s}`) }))} />
          <Select value={kind} onChange={setKind} aria-label={t("cm_type")} options={[{ value: "", label: t("all") }, ...["question", "complaint", "praise", "other", "spam"].map((k) => ({ value: k, label: t(`cm_kind_${k}`) }))]} />
        </div>
        {!list ? <Spinner /> : list.length === 0 ? <Empty>{t("cm_empty")}</Empty> : (
          <ul style={{ padding: 0 }}>
            {list.map((c) => <CommentCard key={c.id} c={c} replyEnabled={st?.reply_enabled} onChange={replace} />)}
          </ul>
        )}
      </section>
    </div>
  );
}
