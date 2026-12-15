import { LuDownload, LuImage, LuImagePlus, LuSave } from "react-icons/lu";
import { useState } from "react";
import { api } from "../api.js";
import { Button, Card, PageHead, Segmented } from "../components/kit.jsx";
import { AssetPicker, ErrorBox, Field, Toggle, useToast } from "../components/ui.jsx";
import { useI18n } from "../i18n.jsx";

const START = { asset_id: null, aspect: "9:16", title: "", subtitle: "", footer: "", position: "bottom", align: "center", size: 1, color: "#FFFFFF", accent: "#FFFFFF", outline: "#000000", background: "#111827", panel: false, darken: 20 };

/** Posters and video covers: a picture (or a flat colour) with text, drawn on this PC. */
export default function Poster() {
  const { t } = useI18n();
  const toast = useToast();
  const [p, setP] = useState(START);
  const [picker, setPicker] = useState(false);
  const [made, setMade] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (v) => { setMade(null); setP((x) => ({ ...x, [k]: v?.target ? v.target.value : v })); };
  async function create() {
    setBusy(true);
    setError(null);
    try {
      setMade(await api("/api/posters", { method: "POST", json: p }));
      toast(t("p_saved"));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  const color = (k, label) => <Field label={t(label)}><input type="color" value={p[k]} onChange={(e) => set(k)(e.target.value.toUpperCase())} /></Field>;
  return (
    <div className="page">
      <PageHead title={t("n_poster")} text={t("p_intro")} />
      <div className="two-col poster-cols">
        <Card title={t("p_design")} icon={LuImage}>
          <div className="row gap wrap">
            <Button variant="secondary" icon={LuImagePlus} onClick={() => setPicker(true)}>{t(p.asset_id ? "p_change_picture" : "p_choose_picture")}</Button>
            {p.asset_id && <Button variant="ghost" onClick={() => set("asset_id")(null)}>{t("p_no_picture")}</Button>}
            <a className="button ghost" href="#/aiimage">{t("nav_aiimage")}</a>
          </div>
          <Field label={t("title")}><textarea rows={2} maxLength={120} value={p.title} onChange={set("title")} /></Field>
          <Field label={t("p_subtitle")}><input maxLength={200} value={p.subtitle} onChange={set("subtitle")} /></Field>
          <Field label={t("p_footer")}><input maxLength={120} value={p.footer} onChange={set("footer")} /></Field>
          <div className="stack"><span className="label">{t("aspect")}</span>
            <Segmented label={t("aspect")} value={p.aspect} onChange={set("aspect")} options={["9:16", "4:5", "1:1", "16:9", "2:3"].map((v) => ({ value: v, label: v }))} /></div>
          <div className="grid-2">
            <div className="stack"><span className="label">{t("position")}</span>
              <Segmented label={t("position")} value={p.position} onChange={set("position")} options={["top", "center", "bottom"].map((v) => ({ value: v, label: t(`e_pos_${v}`) }))} /></div>
            <div className="stack"><span className="label">{t("p_align")}</span>
              <Segmented label={t("p_align")} value={p.align} onChange={set("align")} options={["left", "center"].map((v) => ({ value: v, label: t(`p_align_${v}`) }))} /></div>
            <Field label={`${t("p_size")} ${Math.round(p.size * 100)}%`}><input type="range" min="0.5" max="1.8" step="0.05" value={p.size} onChange={(e) => set("size")(Number(e.target.value))} /></Field>
            <Field label={`${t("p_darken")} ${p.darken}%`}><input type="range" min="0" max="80" step="5" value={p.darken} disabled={!p.asset_id} onChange={(e) => set("darken")(Number(e.target.value))} /></Field>
          </div>
          <div className="grid-4">{color("color", "p_title_color")}{color("accent", "p_text_color")}{color("outline", "p_outline_color")}{color("background", "p_background")}</div>
          <Toggle checked={p.panel} onChange={set("panel")} label={t("p_panel")} />
          <ErrorBox error={error} />
          <Button icon={LuSave} busy={busy} disabled={!p.title.trim() && !p.subtitle.trim() && !p.footer.trim() && !p.asset_id} onClick={create}>{t("p_create")}</Button>
        </Card>
        <Card title={t("preview")} icon={LuImage} className="poster-preview">
          {made ? (
            <>
              <img className="poster-result" src={`/api/assets/${made.id}/content`} alt={p.title || t("n_poster")} />
              <div className="row gap wrap center">
                <a className="button" href={`/api/assets/${made.id}/content`} download={made.original_name}><LuDownload aria-hidden="true" /> {t("download")}</a>
                <a className="button ghost" href="#/media">{t("nav_media")}</a>
              </div>
            </>
          ) : (
            <>
              <div className={`poster ${p.position} ${p.align}`} style={{ aspectRatio: p.aspect.replace(":", " / "), background: p.background }}>
                {p.asset_id && <img src={`/api/assets/${p.asset_id}/content`} alt="" />}
                {p.asset_id && <i style={{ opacity: p.darken / 100 }} />}
                <div style={{ background: p.panel ? p.background : undefined, fontSize: `${p.size}em`, WebkitTextStrokeColor: p.outline }}>
                  <strong style={{ color: p.color }}>{p.title || t("p_sample")}</strong>
                  {p.subtitle && <span style={{ color: p.accent }}>{p.subtitle}</span>}
                  {p.footer && <small style={{ color: p.accent }}>{p.footer}</small>}
                </div>
              </div>
              <p className="muted small center-text">{t("p_sketch")}</p>
            </>
          )}
        </Card>
      </div>
      {picker && <AssetPicker kind="image" multiple={false} initial={p.asset_id ? [p.asset_id] : []} onClose={() => setPicker(false)} onDone={(ids) => { set("asset_id")(ids[0] || null); setPicker(false); }} />}
    </div>
  );
}
