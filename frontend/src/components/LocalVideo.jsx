import { useRef, useState } from "react";
import { LuFolderOpen } from "react-icons/lu";
import { uploadAsset } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Button } from "./kit.jsx";
import { ErrorBox } from "./ui.jsx";

export default function LocalVideo({ onUse, disabled = false }) {
  const { t } = useI18n();
  const input = useRef(null);
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");
  const busy = progress !== null;

  async function select(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || busy || disabled) return;
    setError("");
    setProgress(0);
    try {
      const asset = await uploadAsset(file, {
        kind: "video", license: "unverified", onProgress: setProgress,
      });
      onUse(asset.id);
    } catch (err) {
      setError(err.message);
    } finally {
      setProgress(null);
    }
  }

  return <>
    <input hidden ref={input} type="file" accept="video/*,.mp4,.ts,.mov,.mkv,.webm,.avi" onChange={select} />
    <Button icon={LuFolderOpen} disabled={busy || disabled} onClick={() => input.current.click()}>
      {!busy ? t("mm_this_pc") : progress >= 1 ? t("word_processing") : t("uploading") + " " + Math.floor(progress * 100) + "%"}
    </Button>
    <ErrorBox error={error} />
  </>;
}
