import { useState } from "react";
import { api, fmtTime } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { ask } from "../lib/confirm.jsx";
import { useLive } from "../lib/live.js";
import { Badge, Button } from "./kit.jsx";
import { ErrorBox } from "./ui.jsx";

/** Development Mode holds the work at the first episodes until the owner has listened and accepts the quality. */
export default function WorkMode({ project, changed }) {
  const { t } = useI18n();
  const url = `/api/assistant/dubbing-projects/${project}/mode`;
  const { data, refresh } = useLive(url, 30000);
  const [error, fail] = useState(null);
  const [busy, wait] = useState(false);
  if (typeof data?.production !== "boolean") return null;
  const on = data.production;
  async function change() {
    if (!(await ask(t(on ? "wm_back_sure" : "wm_go_sure")))) return;
    wait(true);
    fail(null);
    try {
      const saved = await api(url, { method: "PUT", json: { production: !on, approved: !on } });
      await refresh();
      changed?.(saved);
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  return (
    <section className="stack" aria-label={t("wm_label")}>
      <div className="row gap wrap">
        <Badge tone={on ? "ok" : "warn"}>{t(on ? "wm_production" : "wm_development")}</Badge>
        <span className="small">
          {on ? t("wm_production_help") : t("wm_development_help", { n: data.episodes, time: fmtTime(data.until) })}
        </span>
        <Button small variant="secondary" disabled={busy} onClick={change}>
          {t(on ? "wm_back" : "wm_go")}
        </Button>
      </div>
      <ErrorBox error={error} />
    </section>
  );
}
