import { LuClapperboard, LuClock, LuTv } from "react-icons/lu";
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import {
  Badge,
  Button,
  Card,
  ErrorState,
  PageHead,
  Skeleton,
} from "../components/kit.jsx";
import { ErrorBox, Field, Select, useToast } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";
import { refreshLive, useLive } from "../lib/live.js";

const time = (min, t) =>
  min >= 90
    ? `${(min / 60).toFixed(1)} ${t("pm_hours")}`
    : `${Math.round(min)} ${t("pm_min")}`;

function Modes() {
  const { t } = useI18n();
  const { data, error, refresh } = useLive("/api/production-modes", 60000);
  if (!data)
    return error ? (
      <ErrorState error={error} onRetry={refresh} />
    ) : (
      <Skeleton rows={5} />
    );
  return (
    <Card title={t("pm_modes")} icon={LuClapperboard}>
      <p className="muted small">{t("pm_modes_d")}</p>
      <ul className="mode-list">
        {data.map((m) => (
          <li key={m.id}>
            <div className="row between wrap">
              <a href={m.link}>
                <strong>{t(`pm_${m.id}`)}</strong>
              </a>
              <Badge tone={!m.ready ? "warn" : m.generated_video ? "ok" : ""}>
                {t(`pm_by_${m.method}`)}
              </Badge>
            </div>
            <p className="small muted">
              {t(`pm_${m.id}_d`)}
              {m.estimate?.pc_minutes != null &&
                ` ${t("pm_takes", { n: time(m.estimate.pc_minutes, t) })}`}
              {m.estimate?.shot &&
                ` ${t("pm_takes_shot", { n: time(m.estimate.shot.minutes, t) })}`}
            </p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Day() {
  const { t } = useI18n();
  const [f, setF] = useState({
    reels: 3,
    films: 0,
    film_seconds: 15,
    hours: 10,
    review_minutes: 45,
  });
  const [r, setR] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    const id = setTimeout(() => {
      api(`/api/capacity?${new URLSearchParams(f)}`)
        .then((d) => {
          setR(d);
          setError(null);
        })
        .catch(setError);
    }, 300);
    return () => clearTimeout(id);
  }, [f]);
  const num = (k, min, max) => (
    <Field label={t(`pm_f_${k}`)}>
      <input
        type="number"
        min={min}
        max={max}
        value={f[k]}
        onChange={(e) =>
          e.target.value !== "" &&
          setF({
            ...f,
            [k]: Math.min(max, Math.max(min, Number(e.target.value))),
          })
        }
      />
    </Field>
  );
  return (
    <Card title={t("pm_day")} icon={LuClock}>
      <p className="muted small">{t("pm_day_d")}</p>
      <div className="grid-2">
        {num("reels", 0, 24)}
        {num("films", 0, 10)}
        {num("film_seconds", 5, 600)}
        {num("hours", 1, 24)}
        {num("review_minutes", 5, 600)}
      </div>
      <ErrorBox error={error} />
      {r && (
        <div role="status">
          <p>
            <Badge tone={r.fits ? "ok" : "warn"}>
              {t(r.fits ? "pm_fits" : "pm_no_fit")}
            </Badge>
          </p>
          <dl className="facts-list">
            <div>
              <dt>{t("pm_pc")}</dt>
              <dd>{time(r.pc_minutes, t)}</dd>
            </div>
            <div>
              <dt>{t("pm_you")}</dt>
              <dd>{time(r.review_minutes, t)}</dd>
            </div>
            <div>
              <dt>{t("pm_film")}</dt>
              <dd>
                {t("pm_film_v", {
                  s: r.film.shots,
                  n: time(r.film.pc_minutes, t),
                })}
              </dd>
            </div>
            <div>
              <dt>{t("pm_disk")}</dt>
              <dd>
                {r.disk_gb} / {r.disk_free_gb} GB
              </dd>
            </div>
          </dl>
          {r.problems.length > 0 && (
            <ul className="notes">
              {r.problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
          <p className="small muted">
            {t(r.film.shot.basis === "measured" ? "pm_measured" : "pm_start", {
              n: r.film.shot.samples,
            })}
          </p>
        </div>
      )}
    </Card>
  );
}

const TEXT = [
  "about",
  "audience",
  "tone",
  "visual_style",
  "voice_style",
  "avoid",
];
const EMPTY = {
  name: "",
  about: "",
  audience: "",
  tone: "",
  visual_style: "",
  voice_style: "",
  avoid: "",
  langs: ["km"],
  seconds: 30,
  times: ["12:00"],
  categories: [],
  posts: {},
};

function Channels() {
  const { t } = useI18n();
  const toast = useToast();
  const { data, error, refresh } = useLive("/api/channels", 60000);
  const [p, setP] = useState(null);
  const run = (call, ok) =>
    call
      .then((x) => {
        refreshLive("/api/channels");
        ok && toast(ok);
        return x;
      })
      .catch((e) => toast(e.message, "error"));
  if (!data)
    return error ? (
      <ErrorState error={error} onRetry={refresh} />
    ) : (
      <Skeleton rows={4} />
    );
  const post = (plat) => p.posts[plat] || { hashtags: "", closing: "" };
  const setPost = (plat, k, v) =>
    setP({ ...p, posts: { ...p.posts, [plat]: { ...post(plat), [k]: v } } });
  const save = async () => {
    const saved = await run(
      api("/api/channels", { method: "POST", json: p }),
      t("saved"),
    );
    if (saved) setP(null);
  };
  return (
    <Card title={t("pm_channels")} icon={LuTv}>
      <p className="muted small">{t("pm_channels_d")}</p>
      <Field label={t("pm_active")}>
        <Select
          value={data.active}
          onChange={(id) =>
            run(api("/api/channels/active", { method: "PUT", json: { id } }))
          }
          options={[
            { value: "", label: t("pm_none") },
            ...data.profiles.map((x) => ({ value: x.id, label: x.name })),
          ]}
        />
      </Field>
      <div className="row gap wrap">
        {data.profiles.map((x) => (
          <Button key={x.id} onClick={() => setP(x)}>
            {t("pm_edit", { n: x.name })}
          </Button>
        ))}
        <Button onClick={() => setP(EMPTY)}>{t("pm_new")}</Button>
        {data.presets
          .filter((x) => !data.profiles.some((y) => y.name === x.name))
          .map((x) => (
            <Button key={x.name} onClick={() => setP({ ...x, id: "" })}>
              {t("pm_from", { n: x.name })}
            </Button>
          ))}
      </div>
      {p && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <div className="grid-2">
            <Field label={t("pm_c_name")}>
              <input
                required
                maxLength={80}
                value={p.name}
                onChange={(e) => setP({ ...p, name: e.target.value })}
              />
            </Field>
            {TEXT.map((k) => (
              <Field key={k} label={t(`pm_c_${k}`)}>
                <input
                  maxLength={300}
                  value={p[k]}
                  onChange={(e) => setP({ ...p, [k]: e.target.value })}
                />
              </Field>
            ))}
          </div>
          {[
            ["youtube", "YouTube"],
            ["facebook", "Facebook"],
            ["tiktok", "TikTok"],
          ].map(([id, name]) => (
            <div className="grid-2" key={id}>
              <Field label={`${name}: ${t("pm_c_hashtags")}`}>
                <input
                  maxLength={300}
                  value={post(id).hashtags}
                  onChange={(e) => setPost(id, "hashtags", e.target.value)}
                />
              </Field>
              <Field label={`${name}: ${t("pm_c_closing")}`}>
                <input
                  maxLength={500}
                  value={post(id).closing}
                  onChange={(e) => setPost(id, "closing", e.target.value)}
                />
              </Field>
            </div>
          ))}
          <div className="row gap">
            <button type="submit">{t("save")}</button>
            <button type="button" className="ghost" onClick={() => setP(null)}>
              {t("cancel")}
            </button>
            {p.id && (
              <button
                type="button"
                className="ghost danger-text"
                onClick={async () => {
                  if (
                    await ask(t("pm_delete", { n: p.name }), { danger: true })
                  ) {
                    await run(
                      api(`/api/channels/${p.id}`, { method: "DELETE" }),
                    );
                    setP(null);
                  }
                }}
              >
                {t("delete")}
              </button>
            )}
          </div>
        </form>
      )}
    </Card>
  );
}

/** What can be made here, how it is really made, what fits into a day, and for which channel. */
export default function Production() {
  const { t } = useI18n();
  return (
    <div className="page">
      <PageHead title={t("nav_production")} text={t("pm_intro")} />
      <Modes />
      <Day />
      <Channels />
    </div>
  );
}
