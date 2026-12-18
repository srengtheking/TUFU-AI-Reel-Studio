import { useState } from "react";
import { LuLink } from "react-icons/lu";
import { api, fmtTime, isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { useJob } from "./JobPanel.jsx";
import { Button } from "./kit.jsx";
import { ErrorBox, Field, Modal, Progress, Toggle } from "./ui.jsx";

// Import into the library first. Only the explicit selection changes the editor.
export default function VideoLink({ onUse, disabled = false }) {
  const { t } = useI18n();
  const [open, show] = useState(false);
  const [url, setUrl] = useState("");
  const [allowed, permit] = useState(false);
  const [busy, wait] = useState(false);
  const [error, fail] = useState(null);
  const [result, setResult] = useState(null);
  const { job, error: pollError } = useJob(result?.job?.id);
  const current = job || result?.job;
  const active = isActive(current);
  // A concurrent automatic reels job returns its source separately.
  const source = job?.status === "done" && job.result?.source;
  const asset = result?.asset || (job?.status === "done" && job.result?.asset) ||
    (source?.asset_id && { id: source.asset_id, original_name: source.name, duration: source.duration });
  function change(value) {
    setUrl(value);
    permit(false);
    setResult(null);
    fail(null);
  }
  async function start() {
    if (!allowed || !url.trim() || busy || active) return;
    wait(true);
    fail(null);
    try {
      const response = await api("/api/import", {
        method: "POST", json: { url: url.trim(), permission_confirmed: true },
      });
      setResult(response);
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  return <>
    <Button variant="secondary" icon={LuLink} disabled={disabled} onClick={() => show(true)}>
      {t("tab_link")}{active ? " · " + Math.round(current.progress || 0) + "%" : ""}
    </Button>
    {open && <Modal title={t("tab_link")} onClose={() => show(false)}>
      <div className="stack">
        <Field label={t("video_link")} hint={t("video_link_hint")}>
          <input type="url" autoComplete="off" maxLength={2000} placeholder="https://…" value={url} disabled={busy}
            onChange={e => change(e.target.value)} />
        </Field>
        {!asset && !active && !busy && <Toggle checked={allowed} onChange={permit} label={t("import_permission")} />}
        <ErrorBox error={error || pollError || (current?.status === "failed" && (current.error || current.message || t("failed")))} />
        {active && <div role="status">
          <p>{result.duplicate ? t("import_in_progress") : current.message || t(current.status)}</p>
          <Progress value={current.progress} label={t("import_video")} />
        </div>}
        {current?.status === "cancelled" && <p>{t("cancelled")}</p>}
        {asset && <>
          {result.duplicate && <p>{t("import_duplicate")}</p>}
          <strong>{asset.original_name} · {fmtTime(asset.duration)}</strong>
          <video controls playsInline preload="metadata" className="tl-video" src={`/api/assets/${asset.id}/content`} />
        </>}
        <div className="row gap wrap">
          {asset ? <Button disabled={disabled} onClick={() => {
            show(false);
            change("");
            onUse(asset.id);
          }}>{t("use_this")}</Button> :
            <Button busy={busy} disabled={!allowed || !url.trim() || !!active} onClick={start}>{t("import_video")}</Button>}
          <Button variant="ghost" onClick={() => show(false)}>{t("close")}</Button>
        </div>
      </div>
    </Modal>}
  </>;
}
