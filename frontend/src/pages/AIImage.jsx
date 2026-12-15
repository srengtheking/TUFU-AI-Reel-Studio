import { FiImage } from "react-icons/fi";
import { useEffect, useState } from "react";
import { api, loadLocal, saveLocal } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { JobPanel, useJob } from "../components/JobPanel.jsx";
import {
  AssetThumb,
  ErrorBox,
  Field,
  Select,
  Spinner,
  useToast,
} from "../components/ui.jsx";

/** Stand-alone AI image generator (local LCM model or your ComfyUI). Results go to the media library. */
export default function AIImage() {
  const { t } = useI18n();
  const toast = useToast();
  const [caps, setCaps] = useState(null);
  const [prompt, setPrompt] = useState(() =>
    loadLocal("tufu.draft.aiimage", ""),
  );
  const [aspect, setAspect] = useState("9:16");
  const [seed, setSeed] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [jobId, setJobId] = useState(null);
  useEffect(() => {
    api("/api/capabilities")
      .then((c) => setCaps(c.ai_image))
      .catch(setError);
  }, []);
  useEffect(() => saveLocal("tufu.draft.aiimage", prompt), [prompt]);
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      const j = await api("/api/ai/image", {
        method: "POST",
        json: { prompt, aspect, seed: seed === "" ? null : Number(seed) },
      });
      setJobId(j.id);
      toast(t("queued"));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="page">
      <header className="page-head">
        <h1>
          <FiImage className="inline-icon" aria-hidden="true" />{" "}
          {t("nav_aiimage")}
        </h1>
        <p className="muted">{t("aiimage_d")}</p>
      </header>
      <ErrorBox error={error} />
      {caps && !caps.ready && <p className="warn">{caps.reason}</p>}
      <section className="card">
        <Field label={t("video_prompt")}>
          <textarea
            rows={3}
            maxLength={1500}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Golden temple at dawn, soft mist, photorealistic"
          />
        </Field>
        <div className="grid-3">
          <Field label={t("aspect")}>
            <Select
              value={aspect}
              onChange={setAspect}
              options={["9:16", "1:1", "16:9"]}
            />
          </Field>
          <Field label={t("seed")} hint={t("seed_hint")}>
            <input
              type="number"
              min={0}
              value={seed}
              onChange={(e) => setSeed(e.target.value)}
            />
          </Field>
          <Field label={t("provider")}>
            <input
              readOnly
              value={caps ? caps.backend || t("not_ready") : ""}
            />
          </Field>
        </div>
        <footer className="row end">
          <button
            onClick={go}
            disabled={busy || prompt.trim().length < 3 || (caps && !caps.ready)}
          >
            {busy ? <Spinner /> : <FiImage aria-hidden="true" />}{" "}
            {t("generate")}
          </button>
        </footer>
      </section>
      {jobId && <ImageResult key={jobId} id={jobId} />}
    </div>
  );
}

function ImageResult({ id }) {
  const { t } = useI18n();
  const { job } = useJob(id);
  const asset = job?.result?.asset;
  return (
    <>
      <JobPanel id={id} />
      {asset && (
        <section className="card">
          <AssetThumb asset={asset} />
          <div className="row wrap gap">
            <a
              className="button"
              href={`/api/assets/${asset.id}/content`}
              download
            >
              {t("download")}
            </a>
            <a className="button ghost" href="#/i2v">
              {t("nav_i2v")}
            </a>
            <a className="button ghost" href="#/media">
              {t("saved_in_library")}
            </a>
          </div>
        </section>
      )}
    </>
  );
}
