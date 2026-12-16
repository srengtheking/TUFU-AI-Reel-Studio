import { useEffect, useState } from "react";
import { FiMonitor, FiBox } from "react-icons/fi";
import { api, fmtDate } from "../api.js";
import { useI18n } from "../i18n.jsx";

const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? "");

function ago(sec) {
  if (sec == null) return "?";
  if (sec < 120) return `${sec} s`;
  if (sec < 7200) return `${Math.round(sec / 60)} min`;
  if (sec < 172800) return `${Math.round(sec / 3600)} h`;
  return `${Math.round(sec / 86400)} d`;
}

/** Which AI service runs on Windows or in Docker, and whether it uses the GPU. The services are asked directly. */
function WhereItRuns({ mode }) {
  const { t } = useI18n();
  const [rows, setRows] = useState(null);
  useEffect(() => {
    let on = true;
    const load = () =>
      api("/api/hardware/services")
        .then((d) => on && setRows(d.services))
        .catch(() => on && setRows((r) => r || []));
    load();
    const id = setInterval(load, 30000);
    return () => {
      on = false;
      clearInterval(id);
    };
  }, []);
  return (
    <section className="card" aria-labelledby="hw-mode">
      <h2 id="hw-mode">{t("hw_mode")}</h2>
      <p>
        <b>{t(`hw_mode_${mode}`)}</b>
      </p>
      {rows?.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>{t("hw_svc")}</th>
              <th>{t("hw_svc_where")}</th>
              <th>{t("hw_svc_device")}</th>
              <th>{t("hw_svc_state")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id}>
                <td>{t(`hw_s_${s.id}`)}</td>
                <td>{t(`hw_where_${s.where}`)}</td>
                <td>
                  {!s.running
                    ? "—"
                    : t(s.device ? `hw_dev_${s.device}` : "hw_dev_unknown")}
                </td>
                <td>{t(s.running ? "hw_svc_running" : "hw_svc_stopped")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** Hardware page: the Windows host (from setup's snapshot) kept apart from the Docker VM and this container. */
export default function HostHardware({ r }) {
  const { t } = useI18n();
  const h = r.host || {};
  const d = h.docker || {};
  const c = r.docker?.container || {};
  const changed = r.hardware_id?.changed_now || [];
  const gpuOllama = r.ollama?.gpu;
  const tests = h.native_gpu;
  return (
    <>
      {changed.length > 0 && (
        <p className="warn">
          {fill(t("hw_changed"), { k: changed.join(", ") })}
        </p>
      )}
      {r.execution && <WhereItRuns mode={r.execution} />}
      <div className="grid-2">
        <section className="card" aria-labelledby="hw-host">
          <h2 id="hw-host">
            <FiMonitor aria-hidden="true" /> {t("hw_host")}
          </h2>
          {!h.available ? (
            <p className="muted">{t("hw_host_none")}</p>
          ) : (
            <>
              <p className="muted small">
                {fill(t("hw_host_note"), { age: ago(h.age_s) })}
              </p>
              {h.stale && <p className="warn small">{t("hw_host_stale")}</p>}
              <p>
                {h.cpu?.model} ·{" "}
                {fill(t("hw_cores"), { c: h.cpu?.cores, n: h.cpu?.threads })}
                {h.cpu?.utilization_pct != null &&
                  ` · ${fill(t("hw_util"), { n: h.cpu.utilization_pct })}`}
              </p>
              <p>
                {t("hw_ram")}:{" "}
                {fill(t("hw_free"), {
                  n: h.memory?.available_gb,
                  t: h.memory?.total_gb,
                })}
                {(h.memory?.pagefile || []).map((pf) => (
                  <span key={pf.path} className="muted">
                    {" "}
                    · {t("hw_pagefile")} {pf.allocated_mb} MB
                  </span>
                ))}
              </p>
              {(h.nvidia || []).map((g) => (
                <p key={g.name}>
                  <b>{g.name}</b> ·{" "}
                  {fill(t("hw_vram"), {
                    u: (g.vram_used_mb / 1024).toFixed(1),
                    t: (g.vram_total_mb / 1024).toFixed(1),
                  })}
                  {g.temperature_c &&
                    ` · ${fill(t("hw_temp"), { n: g.temperature_c })}`}
                  <br />
                  <span className="muted small">
                    {fill(t("hw_driver_cuda"), {
                      d: g.driver,
                      c: g.cuda_driver_version || "?",
                      cc: g.compute_capability,
                      m: g.driver_model,
                    })}
                  </span>
                </p>
              ))}
              {tests && (
                <p className="small">
                  {t("hw_test_native")}:{" "}
                  {["cuda", "nvenc"]
                    .map(
                      (k) =>
                        `${k.toUpperCase()} ${t(!tests[k]?.tested ? "hw_cuda_untested" : tests[k].ok ? "hw_test_ok" : "hw_test_no")}`,
                    )
                    .join(" · ")}
                  {tests.tested_at && (
                    <span className="muted"> ({fmtDate(tests.tested_at)})</span>
                  )}
                </p>
              )}
              <p className="muted small">
                {t("hw_graphics")}:{" "}
                {(h.display_adapters || []).map((a) => a.name).join(", ") ||
                  "—"}
              </p>
            </>
          )}
        </section>
        <section className="card" aria-labelledby="hw-docker">
          <h2 id="hw-docker">
            <FiBox aria-hidden="true" /> {t("hw_docker")}
          </h2>
          {d.engine && (
            <p>
              {t("hw_engine")}: <b>{d.engine}</b>{" "}
              {d.version && <span className="muted">· Docker {d.version}</span>}
            </p>
          )}
          {d.vm_memory_gb != null && (
            <p>{fill(t("hw_vm_mem"), { m: d.vm_memory_gb, c: d.vm_cpus })}</p>
          )}
          {r.docker?.in_docker && (
            <p>
              {fill(t("hw_container"), {
                l:
                  c.memory_limit_gb != null
                    ? `${c.memory_limit_gb} GB`
                    : t("hw_no_limit"),
                u: c.memory_used_gb ?? "?",
              })}
              {c.cpu_limit != null && ` · CPU ${c.cpu_limit}`}
            </p>
          )}
          {r.memory_headroom_gb != null && (
            <p className="muted">
              {fill(t("hw_headroom"), { n: r.memory_headroom_gb })}
            </p>
          )}
          {r.docker?.in_docker &&
            !r.docker.gpu_passed_in &&
            d.engine &&
            d.engine !== "wsl2" && (
              <p className="muted small">{t("hw_passthrough_no")}</p>
            )}
          {gpuOllama?.configured && (
            <p className="small">
              {t("hw_gpu_ollama")}:{" "}
              {gpuOllama.reachable ? t("hw_svc_running") : t("hw_svc_stopped")}
              {gpuOllama.reachable &&
                ` · ${(gpuOllama.models || []).join(", ") || "—"}`}
              {(gpuOllama.loaded || []).map((m) => (
                <span key={m.name} className="muted">
                  {" "}
                  · {m.name} VRAM {m.vram_gb} GB
                </span>
              ))}
              {gpuOllama.km_route && (
                <>
                  <br />
                  {fill(t("hw_km_route"), { m: gpuOllama.km_route })}
                </>
              )}
            </p>
          )}
          {(d.disk_usage || []).length > 0 && (
            <p className="muted small">
              {t("hw_docker_disk")}:{" "}
              {d.disk_usage.map((u) => `${u.type} ${u.size}`).join(" · ")}
            </p>
          )}
          <p className="muted small">
            {r.hardware_id &&
              fill(t("hw_hwid"), {
                id: r.hardware_id.id,
                d: r.hardware_id.since ? fmtDate(r.hardware_id.since) : "?",
              })}
            {r.checked_at &&
              ` · ${fill(t("hw_checked"), { d: fmtDate(r.checked_at) })}`}
          </p>
        </section>
      </div>
      {(h.drives || []).length > 0 && (
        <section className="card" aria-labelledby="hw-drives">
          <h2 id="hw-drives">{t("hw_drives")}</h2>
          <table className="table">
            <thead>
              <tr>
                <th>{t("hw_drive")}</th>
                <th>{t("hw_total_gb")}</th>
                <th>{t("hw_free_gb")}</th>
              </tr>
            </thead>
            <tbody>
              {h.drives.map((x) => (
                <tr key={x.letter}>
                  <td>
                    {x.letter} {x.label}{" "}
                    {h.project?.path_drive === x.letter && "★"}
                  </td>
                  <td>{x.total_gb}</td>
                  <td>{x.free_gb}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            {(h.disks || [])
              .map((k) => `${k.name} (${k.media}, ${k.bus}, ${k.size_gb} GB)`)
              .join(" · ")}
          </p>
        </section>
      )}
    </>
  );
}
