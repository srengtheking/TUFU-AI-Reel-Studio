import { LuArrowDown, LuArrowRight, LuCheck } from "react-icons/lu";
import { useI18n } from "../i18n.jsx";
import { useLive } from "../lib/live.js";
import { STEPS, countStates, nextStep } from "../lib/movieSteps.js";
import { Button, Card } from "./kit.jsx";

const root = "/api/assistant/dubbing-projects";
const PAGES = { voices: "#/voicecast", episodes: "#/episodes" };

/** Opens, shows and focuses the part of the page where a step is done. */
export function goTo(step) {
  if (PAGES[step]) {
    location.hash = PAGES[step];
    return;
  }
  const el = document.getElementById({ translate: "step-board", speak: "step-board" }[step] || `step-${step}`);
  if (!el) return;
  if (el.tagName === "DETAILS") el.open = true;
  el.scrollIntoView({ block: "start" });
  el.querySelector("summary, input:not([disabled]), button:not([disabled])")?.focus({ preventScroll: true });
}

function View({ facts, counts }) {
  const { t } = useI18n();
  const { step, again } = nextStep({ ...facts, counts });
  if (!step) return null;
  const at = STEPS.indexOf(step);
  const text = again ? "mst_again" : step === "speak" && counts.failed ? "mst_speak_failed" : `mst_h_${step}`;
  return (
    <Card title={t("mst_title", { n: at + 1, all: STEPS.length, name: t(`mst_${step}`) })} className="next-step">
      <div className="stack">
        <p aria-live="polite">{t(text, { n: counts?.failed || 0, open: counts?.untranslated || 0, ready: counts?.ready || 0, all: counts?.total || 0 })}</p>
        <div className="row gap wrap">
          <Button icon={PAGES[step] ? LuArrowRight : LuArrowDown} onClick={() => goTo(step)}>{t(`mst_go_${step}`)}</Button>
          {step === "people" && <Button variant="secondary" onClick={() => goTo("translate")}>{t("mst_people_ok")}</Button>}
        </div>
        <ol className="step-row" aria-label={t("mst_all")}>
          {STEPS.map((x, i) => (
            <li key={x} aria-current={i === at ? "step" : undefined} className={!again && i < at ? "done" : i === at ? "now" : ""}>
              {!again && i < at ? <LuCheck aria-hidden="true" /> : `${i + 1}.`} {t(`mst_${x}`)}
            </li>
          ))}
        </ol>
      </div>
    </Card>
  );
}

function Saved({ facts }) {
  const { data } = useLive(`${root}/${facts.film}/scenes`, 8000);
  const mode = useLive(`${root}/${facts.film}/mode`, 30000).data;
  return <View facts={facts} counts={data && mode ? countStates(data.scenes, mode.until) : null} />;
}

/** The one thing to do now for this film, with a button that goes there. */
export default function MovieSteps({ video, film, allowed, lines }) {
  const facts = { video, film, allowed, lines };
  return film ? <Saved key={film} facts={facts} /> : <View facts={facts} counts={null} />;
}
