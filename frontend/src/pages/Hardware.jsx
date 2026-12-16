import {
  FiActivity,
  FiCpu,
  FiHardDrive,
  FiRefreshCw,
  FiTrash2,
  FiZap,
} from "react-icons/fi";
import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";
import {
  ErrorBox,
  Field,
  Select,
  Spinner,
  useToast,
} from "../components/ui.jsx";
import HostHardware from "../components/HostHardware.jsx";

const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");
const yes = (b) => (b ? "✓" : "—");

/** AI & system → Hardware: Hardware Manager report, profile choice, model unloading, benchmarks and storage. */
export default function Hardware() {
  const { t } = useI18n();
  const toast = useToast();
  const [r, setR] = useState(null);
  const [st, setSt] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState("");
  const [choice, setChoice] = useState("");
  const [clean, setClean] = useState(null);

  const load = useCallback((deep = false) => {
    setBusy(deep ? "deep" : "load");
    return Promise.all([
      api(`/api/hardware${deep ? "?deep=true" : ""}`),
      api("/api/storage"),
    ])
      .then(([h, s]) => {
        setR(h);
        setSt(s);
        setChoice((c) => c || h.profile.requested);
        setError(null);
      })
      .catch(setError)
      .finally(() => setBusy(""));
  }, []);
  useEffect(() => {
    load();
    const id = setInterval(
      () =>
        api("/api/hardware")
          .then(setR)
          .catch(() => {}),
      15000,
    );
    return () => clearInterval(id);
  }, [load]);

  async function act(name, fn) {
    setBusy(name);
    try {
      await fn();
    } catch (e) {
      toast(String(e.message || e));
    } finally {
      setBusy("");
    }
  }

  if (!r)
    return (
      <div className="page">
        <ErrorBox error={error} />
        {!error && <Spinner />}
      </div>
    );
  const p = r.profile;
  const g = r.gpu.gpus?.[0];
  const cuda = r.cuda || {};
  return (
    <div className="page">
      <header className="page-head">
        <h1>
          <FiCpu className="inline-icon" aria-hidden="true" />{" "}
          {t("nav_hardware")}
        </h1>
        <p className="muted">{t("hw_intro")}</p>
        <div className="row">
          <button className="btn" onClick={() => load()} disabled={!!busy}>
            <FiRefreshCw aria-hidden="true" /> {t("hw_refresh")}
          </button>
          <button className="btn" onClick={() => load(true)} disabled={!!busy}>
            {busy === "deep" ? <Spinner /> : <FiZap aria-hidden="true" />}{" "}
            {t("hw_deep")}
          </button>
        </div>
      </header>
      <ErrorBox error={error} />
      <HostHardware r={r} />
      <div className="grid-3">
        <section className="card">
          <h2>
            {t("hw_cpu")}
            {r.docker.in_docker && <span className="muted small"> ({t("hw_in_docker")})</span>}
          </h2>
          <p>{r.cpu.model}</p>
          <p className="muted">
            {fill(t("hw_threads"), { n: r.cpu.threads })}
            {r.cpu.utilization_pct != null &&
              ` · ${fill(t("hw_util"), { n: r.cpu.utilization_pct })}`}
          </p>
          <h2>{t("hw_ram")}</h2>
          <p>
            {r.memory.total_gb != null
              ? fill(t("hw_free"), {
                  n: r.memory.available_gb,
                  t: r.memory.total_gb,
                })
              : "—"}
          </p>
          {r.docker.in_docker && <p className="muted">{t("hw_ram_note")}</p>}
        </section>
        <section className="card">
          <h2>
            {t("hw_gpu")}
            {r.docker.in_docker && <span className="muted small"> ({t("hw_in_docker")})</span>}
          </h2>
          {g ? (
            <>
              <p>
                {g.name} · driver {g.driver}
              </p>
              <p className="muted">
                {fill(t("hw_vram"), { u: g.vram_used_gb, t: g.vram_total_gb })}
                {g.temperature_c != null &&
                  ` · ${fill(t("hw_temp"), { n: g.temperature_c })}`}
                {g.utilization_pct != null &&
                  ` · ${fill(t("hw_util"), { n: g.utilization_pct })}`}
              </p>
            </>
          ) : (
            <p>
              {r.docker.in_docker && r.host?.nvidia?.length ? (
                fill(t("hw_no_gpu_docker"), { g: r.host.nvidia[0].name })
              ) : (
                <>
                  {t("hw_no_gpu")}{" "}
                  <span className="muted">({r.gpu.reason})</span>
                </>
              )}
            </p>
          )}
          <p>
            {t("hw_cuda")}:{" "}
            <b>
              {cuda.available
                ? t("hw_cuda_ok")
                : cuda.tested === false
                  ? t("hw_cuda_untested")
                  : t("hw_cuda_no")}
            </b>
            {cuda.reason && <span className="muted"> — {cuda.reason}</span>}
          </p>
          {r.docker.in_docker && (
            <p className="muted">
              {t("hw_docker_gpu")}: {yes(r.docker.gpu_passed_in)}
            </p>
          )}
          <p>
            {t("hw_encoder")}:{" "}
            <b>
              {r.encoder === "h264_nvenc" ? t("hw_nvenc_ok") : t("hw_cpu_enc")}
            </b>
            {r.nvenc.reason && (
              <span className="muted"> — {r.nvenc.reason}</span>
            )}
          </p>
        </section>
        <section className="card">
          <h2>
            <FiActivity aria-hidden="true" /> {t("hw_ai")}
          </h2>
          <p>
            {t("hw_heavy")}: <b>{r.heavy_task || t("hw_idle")}</b>
            {r.ai_queue?.running && <span className="muted"> · {t("hw_ai_min", { m: Math.round(r.ai_queue.running.seconds / 60) })}</span>}
          </p>
          {r.ai_queue?.waiting.map((x, i) => (
            <p key={i} className="muted">
              {t("hw_ai_wait", { n: i + 1, what: x.what, m: Math.round(x.seconds / 60) })}
            </p>
          ))}
          {r.queue.running.map((j) => (
            <p key={j.id} className="muted">
              {t("hw_running")}: {j.title} — {j.progress}% {j.message}
            </p>
          ))}
          <p>
            {t("hw_waiting")}: {r.queue.waiting}
          </p>
          <p>
            {t("hw_loaded")}:{" "}
            {(r.ollama.loaded || [])
              .map(
                (m) =>
                  `${m.name} (${m.size_gb} GB${m.vram_gb ? `, VRAM ${m.vram_gb} GB` : ""})`,
              )
              .join(", ") || "—"}
          </p>
          <button
            className="btn"
            disabled={!!busy}
            onClick={() =>
              act("unload", async () => {
                await api("/api/hardware/unload", { method: "POST" });
                toast(t("hw_unloaded"));
                load();
              })
            }
          >
            {t("hw_unload")}
          </button>
        </section>
      </div>
      <section className="card">
        <h2>{t("hw_profile")}</h2>
        <p>
          <b>{fill(t("hw_profile_active"), { p: p.label })}</b>{" "}
          <span className="muted">({p.reason})</span>
        </p>
        {p.notes.map((n) => (
          <p key={n} className="warn">
            {n}
          </p>
        ))}
        <p className="muted">{p.note}</p>
        <p>
          {t("hw_sizes")}:{" "}
          {p.image_sizes.map(([w, h]) => `${w}×${h}`).join(", ")} · batch{" "}
          {p.image_batch} · {p.precision}
        </p>
        {p.offload.length > 0 && (
          <p>
            {t("hw_offload")}: {p.offload.join(", ").replace(/_/g, " ")}
          </p>
        )}
        <div className="row">
          <Field label={t("hw_profile")}>
            <Select
              value={choice}
              onChange={setChoice}
              options={r.profiles.map((x) => ({ value: x, label: x }))}
            />
          </Field>
          <button
            className="btn primary"
            disabled={!!busy || choice === p.requested}
            onClick={() =>
              act("profile", async () => {
                await api("/api/hardware/profile", {
                  method: "POST",
                  json: { profile: choice },
                });
                await load();
              })
            }
          >
            {t("hw_profile_save")}
          </button>
        </div>
      </section>
      {st && (
        <section className="card">
          <h2>
            <FiHardDrive aria-hidden="true" /> {t("hw_storage")}
          </h2>
          <p>{fill(t("hw_free"), { n: st.free_gb, t: st.total_gb })}</p>
          {st.low && (
            <p className="warn">
              {fill(t("hw_disk_low"), { n: st.min_free_gb })}
            </p>
          )}
          <table className="table">
            <thead>
              <tr>
                <th>{t("hw_category")}</th>
                <th>{t("hw_used")}</th>
                <th>{t("hw_budget")}</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(st.categories).map(([k, c]) => (
                <tr key={k} className={c.over ? "warn" : ""}>
                  <td>{k}</td>
                  <td>{c.used_gb}</td>
                  <td>{c.budget_gb}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {st.elsewhere?.length > 0 && (
            <>
              <h3>{t("hw_elsewhere")}</h3>
              <table className="table">
                <thead>
                  <tr>
                    <th>{t("hw_category")}</th>
                    <th>{t("hw_used")}</th>
                    <th>{t("hw_place")}</th>
                  </tr>
                </thead>
                <tbody>
                  {st.elsewhere.map((x) => (
                    <tr key={x.id}>
                      <td>{t(`hw_e_${x.id}`)}</td>
                      <td>{x.used_gb}</td>
                      <td className="muted small" style={{ overflowWrap: "anywhere" }}>
                        {x.path}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          <p className="muted">{t("hw_clean_note")}</p>
          <div className="row">
            <button
              className="btn"
              disabled={!!busy}
              onClick={() =>
                act("clean", async () =>
                  setClean(
                    await api("/api/storage/cleanup", {
                      method: "POST",
                      json: { dry_run: true },
                    }),
                  ),
                )
              }
            >
              {t("hw_clean_check")}
            </button>
            <button
              className="btn"
              disabled={!!busy || !clean?.files}
              onClick={() =>
                act("clean", async () => {
                  setClean(
                    await api("/api/storage/cleanup", {
                      method: "POST",
                      json: { dry_run: false },
                    }),
                  );
                  load();
                })
              }
            >
              <FiTrash2 aria-hidden="true" /> {t("hw_clean")}
            </button>
            {clean && (
              <span className="muted">
                {fill(t("hw_clean_result"), {
                  n: clean.files,
                  mb: clean.freed_mb,
                })}
              </span>
            )}
          </div>
        </section>
      )}
      <section className="card">
        <h2>{t("hw_bench")}</h2>
        <button
          className="btn"
          disabled={!!busy}
          onClick={() =>
            act("bench", async () => {
              await api("/api/hardware/benchmark", { method: "POST" });
              await load();
            })
          }
        >
          {busy === "bench" ? <Spinner /> : null} {t("hw_bench_run")}
        </button>
        {!r.benchmarks.length ? (
          <p className="muted">{t("hw_bench_none")}</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>{t("hw_task")}</th>
                <th>{t("hw_seconds")}</th>
                <th>{t("hw_profile")}</th>
                <th>{t("hw_when")}</th>
              </tr>
            </thead>
            <tbody>
              {[...r.benchmarks].reverse().map((b, i) => (
                <tr key={i}>
                  <td>
                    {b.task}
                    {b.realtime_x ? ` (${b.realtime_x}× realtime)` : ""}
                  </td>
                  <td>{b.seconds}</td>
                  <td>{b.profile}</td>
                  <td>{fmtDate(b.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
