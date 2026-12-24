import { fmtTime } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { useLive } from "../lib/live.js";
import { Progress } from "./ui.jsx";

/** Counted and measured values of a saved film. Nothing here is a quality score. */
export default function FilmStatus({ root }) {
  const { t } = useI18n();
  const { data } = useLive(root + "/status", 15000);
  if (!data?.lines) return null;
  const steps = ["written", "spoken", "accepted"];
  return (
    <section className="stack" aria-label={t("fs_label")}>
      <p className="muted small">
        {t("fs_facts", {
          lines: data.lines,
          people: data.characters,
          scenes: data.scenes,
          time: fmtTime(data.end),
        })}
      </p>
      <div className="film-status">
        {steps.map((x) => (
          <div key={x}>
            <div className="row between">
              <span>{t(`fs_${x}`)}</span>
              <strong>
                {data[x]} / {data.lines}
              </strong>
            </div>
            <Progress
              value={(100 * data[x]) / data.lines}
              label={t(`fs_${x}`)}
            />
          </div>
        ))}
      </div>
      {data.voices_left_s != null && (
        <p className="small">
          {t("fs_left", {
            time: fmtTime(data.voices_left_s),
            n: data.seconds_per_line,
          })}
        </p>
      )}
      <p className="muted small">
        {t("fs_gemini", { n: data.gemini_requests_24h })}{" "}
        <a href="#/episodes">{t("fs_episodes")}</a>
      </p>
    </section>
  );
}
