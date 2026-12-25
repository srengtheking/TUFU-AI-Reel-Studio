import { useState } from "react";
import { useI18n } from "../i18n.jsx";
import { Badge, Button, Card } from "./kit.jsx";
import { CLASS_TONES } from "./ReviewCenter.jsx";
import { Toggle } from "./ui.jsx";
import { fmtTime } from "../api.js";

const ENGINES = { voxcpm: "VoxCPM2", edge: "Edge", recording: "" };

/** Measured takes of one render. Shown after the render and later from the saved project. */
export default function QualityReport({ report, url, jumpTo }) {
  const { t } = useI18n();
  const labels = {
    silent: t("aq_silent"),
    long: t("aq_long"),
    synthesis: t("aq_synthesis"),
    unreadable: t("aq_unreadable"),
    rewritten: t("aq_rewritten"),
    similarity: t("aq_similarity"),
    wording: t("aq_wording"),
    pronunciation: t("aq_pronunciation"),
    distorted: t("aq_distorted"),
    flat: t("aq_flat"),
    register: t("aq_register"),
    unsteady: t("aq_unsteady"),
    fast: t("aq_fast"),
  };
  const [onlyIssues, filter] = useState(false);
  return (
    <Card title={t("aq_title")}>
      <p role="status">{report.blocked ? t("aq_blocked") : t("aq_listen")}</p>
      <div className="row gap wrap">
        <span>
          {t("aq_retries")} {report.retried}
        </span>
        <span>
          {t("an_fix")} {report.blocked}
        </span>
        {url && (
          <a href={url} download>
            quality.json
          </a>
        )}
      </div>
      {report.repair?.doubtful > 0 && <p>{t("aq_repair", { n: report.repair.doubtful, better: report.repair.improved, kept: report.repair.kept })}</p>}
      {report.classes && (
        <div className="row gap-s wrap">
          {Object.entries(report.classes)
            .filter(([, n]) => n)
            .map(([k, n]) => (
              <Badge key={k} tone={CLASS_TONES[k]}>
                {t(`rc_c_${k}`)} {n}
              </Badge>
            ))}
        </div>
      )}
      {report.sound &&
        ["leaks", "quieter", "unspoken"]
          .filter((k) => report.sound[k]?.length)
          .map((k) => (
            <p key={k} className={k === "leaks" ? "warn" : ""}>
              {t(`aq_sound_${k}`)} · {report.sound[k].map(fmtTime).join(", ")}
            </p>
          ))}
      {report.sound?.clipped > 0 && <p className="warn">{t("aq_sound_clipped", { n: report.sound.clipped })}</p>}
      {report.picture_same === false && <p className="warn">{t("aq_picture_changed")}</p>}
      <p>{t("aq_limits")}</p>
      {report.missing?.length > 0 && (
        <details>
          <summary className="warn">
            {t("aq_missing", { n: report.missing.length })}
          </summary>
          <p className="small">{t("aq_missing_help")}</p>
          <ul>
            {report.missing.map((x) => (
              <li key={x.start}>
                {fmtTime(x.start)} - {fmtTime(x.end)}
                {x.text && " · " + x.text}
                {x.partly && " · " + t("aq_missing_part")}
              </li>
            ))}
          </ul>
        </details>
      )}
      <Toggle checked={onlyIssues} onChange={filter} label={t("aq_filter")} />
      {report.lines
        .filter((r) => !onlyIssues || r.flags.length || r.attempts.length > 1)
        .map((r) => (
          <details key={r.number}>
            <summary>
              #{r.number} · {r.speaker} · {t("aq_take")} {r.selected}/
              {r.attempts.length}
              {r.flags.map((f) => " · " + (labels[f] || f)).join("")}
            </summary>
            <p>
              {t("an_km")} · {r.text}
            </p>
            {r.emotion && (
              <p>
                {t("an_emotion")} · {r.emotion}
              </p>
            )}
            {r.engine && (
              <p>
                {t("aq_engine")} · {ENGINES[r.engine] || r.engine}
                {r.hz && r.voice_hz && (
                  <>
                    {" "}
                    · {t("aq_pitch", { line: Math.round(r.hz), voice: Math.round(r.voice_hz) })}
                  </>
                )}
              </p>
            )}
            {r.spoken !== r.text && (
              <p>
                {t("aq_spoken")} · {r.spoken}
              </p>
            )}
            <p>
              {t("aq_heard")} · {r.heard || t("aq_no_transcript")}
            </p>
            {r.attempts.map((take, index) => (
              <p key={index}>
                {t("aq_take")} {index + 1} · {take.seconds}s · {take.speed}×
                {take.cosine != null && (
                  <>
                    {" "}
                    · {t("an_cosine")} {take.cosine}
                  </>
                )}
                {take.problem && <> · {labels[take.problem] || take.problem}</>}{" "}
                · {take.text}
              </p>
            ))}
            <Button
              small
              variant="secondary"
              onClick={() => jumpTo(r.number - 1)}
            >
              {t("aq_jump")} #{r.number}
            </Button>
          </details>
        ))}
    </Card>
  );
}
