import { useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";
import { Button } from "./kit.jsx";
import { ErrorBox, Field, Progress } from "./ui.jsx";

const root = "/api/assistant/picture-text";
const working = (d) => ["waiting", "running"].includes(d?.state);

/** Subtitles for the analysis: from a file, or read from the picture by Windows. The owner corrects them here. */
export default function PictureText({ asset, project, authorized, value, change }) {
  const { t } = useI18n();
  const live = useLive(`${root}/${asset}`, (d) => (working(d) ? 3000 : 8000));
  const [area, setArea] = useState({ top: 60, bottom: 90 });
  const [error, fail] = useState(null);
  const now = live.data;
  const read = async () => {
    fail(null);
    try {
      await api(`${root}/${asset}`, {
        method: "POST",
        json: { ...area, authorized, project_id: project || null },
      });
      live.refresh();
    } catch (e) {
      fail(e);
    }
  };
  const put = async (text) => {
    if (!value.trim() || (await ask(t("pt_replace")))) change(text);
  };
  const edge = (key) => (
    <Field label={t(`pt_${key}`)}>
      <input
        type="number"
        min="0"
        max="100"
        value={area[key]}
        onChange={(e) =>
          setArea({ ...area, [key]: Math.round(+e.target.value) })
        }
      />
    </Field>
  );
  return (
    <details>
      <summary>{t("pt_title")}</summary>
      <div className="stack">
        <p className="muted small">{t("pt_help")}</p>
        <Field label={t("pt_file")}>
          <input
            type="file"
            accept=".srt,.vtt"
            onChange={async (e) => {
              const file = e.target.files[0];
              if (file) await put(await file.text());
              e.target.value = "";
            }}
          />
        </Field>
        <div className="row gap wrap">
          {edge("top")}
          {edge("bottom")}
          <Button
            variant="secondary"
            disabled={!authorized || working(now) || area.bottom <= area.top}
            onClick={read}
          >
            {t("pt_read")}
          </Button>
        </div>
        {working(now) && (
          <Progress value={now.progress} label={t("pt_reading")} />
        )}
        {now?.state === "failed" && (
          <p className="danger-text" role="alert">
            {t("pt_failed")} {now.message}
          </p>
        )}
        {now?.state === "done" && now.lines > 0 && (
          <div>
            <Button variant="secondary" onClick={() => put(now.srt)}>
              {t("pt_use", { n: now.lines })}
            </Button>
          </div>
        )}
        {now?.state === "done" && now.lines === 0 && <p>{t("pt_none")}</p>}
        <ErrorBox error={error || live.error} />
        <Field label={t("pt_text")}>
          <textarea
            rows={8}
            value={value}
            onChange={(e) => change(e.target.value)}
          />
        </Field>
        {value.trim() && <p className="small">{t("pt_used")}</p>}
      </div>
    </details>
  );
}
