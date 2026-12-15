import { LuBox, LuCheck, LuCpu, LuDownload, LuFlaskConical, LuPause, LuPlay, LuPlug, LuRefreshCw, LuSearch, LuTrash2, LuUnplug } from "react-icons/lu";
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Badge, Button, Card, ErrorState, Loaded, PageHead, StatusIndicator, Tabs } from "../components/kit.jsx";
import { ErrorBox, Field, Modal, Progress, Spinner, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";

const CATS = ["text", "voice", "speech", "image", "video", "lipsync", "sound"];
const HEALTH = { ready: "ok", unavailable: "bad", not_installed: "off", unknown: "off" };
const COMPAT = { ok: "ok", slow: "warn", no: "bad", unknown: "" };
const COMMERCIAL = { yes: "ok", conditional: "warn", no: "bad", check: "warn", unknown: "" };
const PULLING = ["starting", "downloading", "verifying", "pausing"];
const gb = (v) => (v == null ? "–" : `${v} GB`);

/** What a download would really cost, shown before anything is downloaded. */
function InstallDialog({ name, onClose, onInstall }) {
  const { t } = useI18n();
  const [plan, setPlan] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    api("/api/models/check", { method: "POST", json: { name } }).then(setPlan).catch(setError);
  }, [name]);
  return (
    <Modal title={t("mm_install_title", { name })} onClose={onClose}>
      <ErrorBox error={error} />
      {!plan && !error && <p><Spinner /> {t("mm_checking")}</p>}
      {plan && (
        <div className="stack gap">
          <dl className="facts-list">
            <div><dt>{t("mm_download")}</dt><dd>{gb(plan.download_gb)}{plan.exact ? "" : ` (${t("mm_estimate")})`}</dd></div>
            <div><dt>{t("mm_free_disk")}</dt><dd>{gb(plan.machine.disk_free_gb)}</dd></div>
            <div><dt>{t("mm_needs_ram")}</dt><dd>{gb(plan.ram_gb)}</dd></div>
            <div><dt>{t("mm_this_pc")}</dt><dd>{plan.compat.note}</dd></div>
            <div><dt>{t("license")}</dt><dd>{plan.license || t("mm_see_page")} {plan.license_note}</dd></div>
          </dl>
          {plan.problems.map((p) => <p key={p} className="danger-text small">{p}</p>)}
          <p className="muted small">{t("mm_install_d")}</p>
          <div className="row end">
            <Button variant="ghost" onClick={onClose}>{t("cancel")}</Button>
            <Button icon={LuDownload} disabled={!plan.ok} onClick={() => onInstall(plan.name)}>{t("mm_download_now")}</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

function ModelCard({ m, busy, onAction, test }) {
  const { t } = useI18n();
  const d = m.download;
  const pulling = d && PULLING.includes(d.status);
  const can = (a) => m.actions.includes(a);
  const btn = (action, variant, icon, label) => can(action) && (
    <Button variant={variant} small icon={icon} busy={busy === `${action}:${m.name}`} disabled={!!busy} onClick={() => onAction(action, m)}>{t(label)}</Button>
  );
  return (
    <article className="model">
      <header>
        <div className="grow">
          <h3 className="ellipsis" title={m.name}>{m.name}</h3>
          <small className="muted">{[m.engine, m.version].filter(Boolean).join(" · ")}</small>
        </div>
        <StatusIndicator tone={m.loaded ? "busy" : HEALTH[m.health]}>{t(m.loaded ? "mm_loaded" : `mm_h_${m.health}`)}</StatusIndicator>
      </header>
      <div className="row gap-s wrap">
        {m.default.map((r) => <Badge key={r} tone="accent">{t(`mm_role_${r}`)}</Badge>)}
        {m.compat.level !== "unknown" && <Badge tone={COMPAT[m.compat.level]} title={m.compat.note}>{t(`mm_c_${m.compat.level}`)}</Badge>}
        <Badge tone={COMMERCIAL[m.commercial]} title={m.license_note}>{t(`mm_l_${m.commercial}`)}</Badge>
      </div>
      <dl className="model-facts">
        <div><dt>{t(m.installed ? "mm_on_disk" : "mm_download")}</dt><dd>{gb(m.installed ? m.disk_gb : m.download_gb)}</dd></div>
        <div><dt>RAM</dt><dd>{gb(m.ram_gb)}</dd></div>
        <div><dt>VRAM</dt><dd>{gb(m.vram_gb)}</dd></div>
      </dl>
      {m.languages && <p className="small"><span className="muted">{t("mm_languages")}:</span> {m.languages}</p>}
      <p className="small"><span className="muted">{t("license")}:</span> {m.license || "–"} {m.license_note && <span className="muted">· {m.license_note}</span>}</p>
      {m.compat.note && <p className="muted small">{m.compat.note}</p>}
      {m.reason && <p className="warn small">{m.reason}</p>}
      {d && d.status !== "done" && (
        <div className="stack">
          <Progress value={d.percent} label={t("mm_download")} />
          <small className={d.status === "failed" ? "danger-text" : "muted"}>{t(`mm_d_${d.status}`)} · {d.percent ?? 0}% {d.error}</small>
        </div>
      )}
      {test && <p className={`small ${test.ok ? "" : "danger-text"}`}>“{test.answer || "–"}” <span className="muted">{test.seconds} s{test.tokens_per_s ? ` · ${t("mm_speed", { n: test.tokens_per_s })}` : ""}</span></p>}
      <footer className="row gap-s wrap">
        {!pulling && btn("install", "primary", LuDownload, "mm_install")}
        {btn("pause", "ghost", LuPause, "pause")}
        {btn("resume", "primary", LuPlay, "resume")}
        {btn("test", "ghost", LuFlaskConical, "mm_test")}
        {btn("load", "ghost", LuPlug, "mm_load")}
        {btn("unload", "ghost", LuUnplug, "mm_unload")}
        {can("choose") && !m.default.includes("default") && <Button variant="ghost" small icon={LuCheck} disabled={!!busy} onClick={() => onAction("default", m)}>{t("mm_use_default")}</Button>}
        {can("choose") && !m.default.includes("khmer") && <Button variant="ghost" small disabled={!!busy} onClick={() => onAction("khmer", m)}>{t("mm_use_khmer")}</Button>}
        {btn("remove", "danger", LuTrash2, "mm_remove")}
        {m.page && <a className="button ghost small" href={m.page} {...(m.page.startsWith("#") ? {} : { target: "_blank", rel: "noreferrer" })}>{t("mm_page")}</a>}
      </footer>
    </article>
  );
}

/** Every local model with its real state, size, licence and fit for this computer. */
export default function Models() {
  const { t } = useI18n();
  const toast = useToast();
  const live = useLive("/api/models", (d) => (d?.downloads.some((x) => PULLING.includes(x.status)) ? 2500 : 20000));
  const [cat, setCat] = useState("text");
  const [busy, setBusy] = useState("");
  const [plan, setPlan] = useState(null);
  const [tests, setTests] = useState({});
  const [name, setName] = useState("");
  const d = live.data;
  const call = async (action, model, path, json) => {
    setBusy(`${action}:${model}`);
    try {
      const r = await api(`/api/models/${path}`, { method: "POST", json: { name: model, ...json } });
      if (action === "test") setTests((x) => ({ ...x, [model]: r }));
      else toast(t("saved"));
      await live.refresh();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      setBusy("");
    }
  };
  const act = async (action, m) => {
    if (action === "install") return setPlan(m.name);
    if (action === "resume") return call(action, m.name, "install");
    if (action === "default" || action === "khmer") return call(action, m.name, "default", { role: action });
    if (action === "remove") {
      if (!(await ask(t("mm_remove_q", { name: `${m.name} · ${m.engine}`, size: gb(m.disk_gb) }), { danger: true, action: t("mm_remove") }))) return undefined;
      return call(action, m.name, "remove", { confirm: true, engine: m.engine });
    }
    return call(action, m.name, action);
  };
  const rows = (d?.models || []).filter((m) => m.category === cat);
  return (
    <div className="page wide">
      <PageHead title={t("n_models")} text={t("mm_intro")}>
        <Button variant="ghost" icon={LuRefreshCw} onClick={live.refresh}>{t("mm_refresh")}</Button>
      </PageHead>
      <Loaded live={live} rows={6} height={34}>
        {() => (
          <>
            <Card title={t("mm_this_pc")} icon={LuCpu} actions={<a href="#/hardware">{t("nav_hardware")}</a>}>
              <div className="services">
                <span><b>{d.profile.name}</b> <small className="muted">{d.profile.reason}</small></span>
                <span>RAM <b>{gb(d.machine.ram_gb)}</b> <small className="muted">{t("mm_free_now", { n: d.machine.ram_free_gb })}</small></span>
                <span>{d.machine.gpu || "GPU"} <b>{d.machine.vram_gb ? `${d.machine.vram_gb} GB VRAM` : t("d_no_gpu")}</b></span>
                <span>{t("s_storage")} <b>{gb(d.machine.disk_free_gb)}</b></span>
                <StatusIndicator tone={d.ollama.reachable ? "ok" : "bad"}>Ollama</StatusIndicator>
              </div>
              {d.busy_with && <p className="notice">{t("mm_busy", { name: typeof d.busy_with === "string" ? d.busy_with : d.busy_with.name || d.busy_with.who || "" })}</p>}
              {d.errors.map((e) => <ErrorState key={e} error={e} />)}
            </Card>
            <Tabs label={t("category")} value={cat} onChange={setCat} tabs={CATS.map((c) => ({ id: c, label: t(`mm_cat_${c}`), count: d.models.filter((m) => m.category === c && m.installed).length }))} />
            {cat === "text" && (
              <form className="row gap wrap model-add" onSubmit={(e) => { e.preventDefault(); setPlan(name.trim()); }}>
                <Field label={t("mm_other")}><input value={name} maxLength={120} placeholder="llama3.2:3b" pattern="[A-Za-z0-9._:/\-]+" onChange={(e) => setName(e.target.value)} /></Field>
                <button type="submit" className="ghost" disabled={!name.trim()}><LuSearch aria-hidden="true" /> {t("mm_check")}</button>
              </form>
            )}
            <div className="model-grid">
              {rows.map((m) => <ModelCard key={m.id} m={m} busy={busy} onAction={act} test={tests[m.name]} />)}
            </div>
            {!rows.length && <Card><p className="muted quiet"><LuBox className="inline-icon" aria-hidden="true" /> {t("mm_none")}</p></Card>}
          </>
        )}
      </Loaded>
      {plan && <InstallDialog name={plan} onClose={() => setPlan(null)} onInstall={(n) => { setPlan(null); setName(""); call("install", n, "install"); }} />}
    </div>
  );
}
