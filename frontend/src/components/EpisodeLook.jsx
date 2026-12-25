import { useEffect, useRef, useState } from "react";
import { LuDownload, LuImage, LuPlay } from "react-icons/lu";
import { isActive } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { AssetSlot } from "./RenderSettings.jsx";
import RegionPreview from "./RegionPreview.jsx";
import { Button, Card, Segmented, VideoPlayer } from "./kit.jsx";
import { Field, Progress, Select, Toggle, useAssets } from "./ui.jsx";

const CORNERS = ["top-right", "top-left", "bottom-right", "bottom-left"];
const number = (part) => `EP${String(part.number).padStart(2, "0")}`;
const film = (part) =>
  Object.entries(part?.downloads || {}).find(([name]) =>
    name.endsWith(".mp4"),
  )?.[1];

function Copy({ part, kind }) {
  const { t } = useI18n();
  const [show, open] = useState(false);
  const look = part.looks[kind];
  const name = `${number(part)} · ${t(kind === "full" ? "el_full" : "el_sample")}`;
  return (
    <li className="stack" aria-label={name}>
      <div className="row gap wrap">
        <strong>{name}</strong>
        {look.state !== "running" && (
          <span className="muted small">{t(`ep_s_${look.state}`)}</span>
        )}
        {look.state === "done" && (
          <>
            <Button
              small
              variant="secondary"
              aria-expanded={show}
              onClick={() => open(!show)}
            >
              {t(show ? "ep_close" : "ep_watch")}
            </Button>
            <a className="button ghost" href={look.video} download>
              <LuDownload aria-hidden="true" /> {t("download")}
            </a>
          </>
        )}
      </div>
      {look.state === "running" && (
        <Progress value={look.progress} label={look.message} />
      )}
      {look.error && <p className="danger-text small">{look.error}</p>}
      {look.state === "done" && !look.current && (
        <p className="warn small">{t("el_old")}</p>
      )}
      {show && look.video && (
        <div className="el-player">
          <VideoPlayer src={look.video} aspect="auto" label={name} />
        </div>
      )}
    </li>
  );
}

/** Cover, Khmer captions and logo for finished episodes. Every option is off until the owner turns it on. */
export default function EpisodeLook({ plan, rights, busy, make }) {
  const { t } = useI18n();
  const { byId, reload } = useAssets("image");
  const player = useRef(null);
  const [draft, edit] = useState(null);
  const [picked, pick] = useState("");
  const ready = plan.parts.filter((x) => x.state === "done" && !x.held);
  const part = ready.find((x) => x.id === picked) || ready[0];
  const look = draft || plan.look;
  const set = (change) => edit({ ...look, ...change });
  useEffect(() => {
    if (look.logo && !byId[look.logo]) reload();
  }, [look.logo]);
  if (!part) return null;
  const nothing = !look.region && !look.captions && !look.logo;
  const working = Object.values(part.looks).some((x) =>
    isActive({ status: x.state }),
  );
  const start = async (sample) => {
    if (await make({ look, parts: [part.id], sample })) edit(null);
  };
  return (
    <Card title={t("el_title")}>
      <div className="stack">
        <p className="muted small">{t("el_intro")}</p>
        <Field label={t("k_episode_cut")}>
          <Select
            value={part.id}
            onChange={pick}
            options={ready.map((x) => ({
              value: x.id,
              label: `${number(x)}${x.title ? ` · ${x.title}` : ""}`,
            }))}
          />
        </Field>
        <RegionPreview
          key={film(part)}
          player={player}
          src={film(part)}
          region={look.region}
          change={(region) => set({ region })}
          t={t}
        />
        {look.region && <p className="muted small">{t("el_cover_help")}</p>}
        <Toggle
          checked={look.captions}
          onChange={(captions) => set({ captions })}
          label={t("el_captions")}
        />
        {look.captions && (
          <Segmented
            label={t("el_size")}
            value={look.text}
            onChange={(text) => set({ text })}
            options={["small", "medium", "large"].map((x) => ({
              value: x,
              label: t(`el_${x}`),
            }))}
          />
        )}
        <AssetSlot
          kind="image"
          label={t("el_logo")}
          value={look.logo}
          assets={byId}
          onChange={(logo) => set({ logo })}
        />
        {look.logo && (
          <div className="grid-2">
            <Field label={t("el_corner")}>
              <Select
                value={look.corner}
                onChange={(corner) => set({ corner })}
                options={CORNERS.map((x) => ({
                  value: x,
                  label: t(`e_wm_${x}`),
                }))}
              />
            </Field>
            <Field label={`${t("el_logo_size")} ${look.logo_width}%`}>
              <input
                type="range"
                min={4}
                max={30}
                value={look.logo_width}
                onChange={(e) => set({ logo_width: Number(e.target.value) })}
              />
            </Field>
          </div>
        )}
        <p className="muted small">{t("el_rights")}</p>
        {!rights && <p className="warn small">{t("ep_need_rights")}</p>}
        <div className="row gap wrap">
          <Button
            icon={LuPlay}
            disabled={busy || !rights || nothing || working}
            onClick={() => start(true)}
          >
            {t("el_try")}
          </Button>
          <Button
            variant="secondary"
            icon={LuImage}
            disabled={busy || !rights || nothing || working}
            onClick={() => start(false)}
          >
            {t("el_make", { n: number(part) })}
          </Button>
        </div>
        <ul className="el-copies" aria-live="polite">
          {ready.flatMap((x) =>
            Object.keys(x.looks).map((kind) => (
              <Copy key={x.looks[kind].id} part={x} kind={kind} />
            )),
          )}
        </ul>
      </div>
    </Card>
  );
}
