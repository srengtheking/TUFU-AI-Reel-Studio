import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { useLive } from "../lib/live.js";
import { Field, ErrorBox } from "./ui.jsx";

function Preview({ id, finish }) {
  const { t } = useI18n();
  const path = "/api/lipsync/" + id;
  const { data, error } = useLive(path, (d) =>
    ["done", "failed", "invalid"].includes(d?.status) ? 60000 : 2000,
  );
  const state = data?.status;
  useEffect(() => {
    if (error || ["done", "failed", "invalid"].includes(state)) finish(false);
  }, [state, error, finish]);
  if (error) return <ErrorBox error={error.message} />;
  if (state === "done")
    return (
      <div>
        <h3>{t("preview")}</h3>
        <video controls src={path + "/video"} width="100%" />
        <a href={path + "/video"} download="lip-sync.mp4">
          {t("download")}
        </a>
      </div>
    );
  return (
    <p role="status">
      {t(
        state === "invalid"
          ? "ls_invalid"
          : state === "failed"
            ? "ls_failed"
            : state === "running"
              ? "running"
              : state === "waiting"
                ? "ls_wait"
                : "ls_prepare",
      )}
    </p>
  );
}

export default function LipSync() {
  const { t } = useI18n();
  const { data, error, refresh } = useLive("/api/lipsync", 10000);
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [id, setId] = useState("");
  const [failure, setFailure] = useState("");
  useEffect(
    () => () => {
      if (source) URL.revokeObjectURL(source);
    },
    [source],
  );
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setFailure("");
    setId("");
    try {
      const result = await api("/api/lipsync", {
        method: "POST",
        form: new FormData(event.currentTarget),
      });
      setId(result.id);
    } catch (err) {
      setBusy(false);
      setFailure(err.message);
    }
  }
  return (
    <details className="card">
      <summary>
        MuseTalk · {t("dr_lipsync")}{" "}
        {data && !data.online && " · " + t("offline")}
      </summary>
      <p className="muted">{t("ls_hint")}</p>
      <ErrorBox error={failure || error?.message} />
      {data && !data.online && <p role="status">{t("ls_offline")}</p>}
      <label style={{ display: "flex", alignItems: "flex-start", gap: "0.5rem" }}>
        <input
          type="checkbox"
          checked={!!data?.automatic}
          disabled={!data?.online && !data?.automatic}
          onChange={async (e) => {
            try {
              await api("/api/lipsync/automatic?enabled=" + e.target.checked, {
                method: "PUT",
              });
              setFailure("");
              refresh();
            } catch (err) {
              setFailure(err.message);
            }
          }}
        />
        <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{t("ls_auto")}</span>
      </label>
      <form onSubmit={submit}>
        <Field label={t("video") + " · MP4 / WebM · 100 MB"}>
          <input
            type="file"
            name="video"
            required
            disabled={busy}
            accept="video/mp4,video/webm"
            onChange={(e) => {
              setId("");
              setSource(
                e.target.files[0] ? URL.createObjectURL(e.target.files[0]) : "",
              );
            }}
          />
        </Field>
        <Field label={t("voice") + " · WAV / MP3 / M4A · 20 MB"}>
          <input
            type="file"
            name="audio"
            required
            disabled={busy}
            accept=".wav,.mp3,.m4a"
            onChange={() => setId("")}
          />
        </Field>
        <button
          type="submit"
          className="btn primary"
          disabled={busy || !data?.online || !!error}
        >
          {t("generate")}
        </button>
      </form>
      {source && (
        <video controls width="100%" src={source} aria-label={t("video")} />
      )}
      {id && <Preview key={id} id={id} finish={setBusy} />}
    </details>
  );
}
