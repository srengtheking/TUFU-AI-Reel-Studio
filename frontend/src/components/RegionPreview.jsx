import { useRef, useState } from "react";
import { Button, Segmented } from "./kit.jsx";
import { Toggle } from "./ui.jsx";

/** A video on which the owner drags the area of the original caption. */
export default function RegionPreview({ player, src, region, change, t, sync, cancelStop }) {
  const [ratio, setRatio] = useState(16 / 9);
  const [drawing, setDrawing] = useState(false);
  const origin = useRef(null);
  const point = event => {
    const rect = event.currentTarget.getBoundingClientRect();
    const percent = value => Math.min(100, Math.max(0, Math.round(value * 1000) / 10));
    return [percent((event.clientX - rect.left) / rect.width), percent((event.clientY - rect.top) / rect.height)];
  };
  function drag(event) {
    if (!origin.current) return;
    const [a, b] = origin.current;
    const [x, y] = point(event);
    if (Math.abs(a - x) >= 1 && Math.abs(b - y) >= 1)
      change({mode: region.mode, x: Math.min(a,x), y: Math.min(b,y), w: Math.abs(a-x), h: Math.abs(b-y)});
  }
  return <>
    <div style={{position:"relative", width:"100%", maxWidth:360*ratio, aspectRatio:ratio, margin:"auto"}}>
      <video ref={player} className="tl-video" controls={!drawing} playsInline preload="metadata" src={src} aria-label={t("video")}
        onTimeUpdate={e => sync?.(e.currentTarget)} onPause={cancelStop} onEnded={cancelStop}
        style={{display:"block", height:"100%"}} onLoadedMetadata={({currentTarget:v}) => setRatio(v.videoWidth/v.videoHeight)} />
      {region && <div style={{position:"absolute", inset:0, touchAction:"none", cursor:"crosshair", pointerEvents:drawing ? "auto" : "none"}}
        onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); origin.current = point(e); }}
        onPointerMove={drag} onPointerUp={e => { drag(e); origin.current = null; setDrawing(false); }}
        onLostPointerCapture={() => { origin.current = null; }}>
        <div style={{position:"absolute", left:region.x+"%", top:region.y+"%", width:region.w+"%", height:region.h+"%",
          border:"2px solid var(--accent)", pointerEvents:"none"}} />
      </div>}
    </div>
    <Toggle label={t("tl_remove")} checked={!!region} onChange={on => {
      change(on ? {mode:"box", x:5, y:70, w:90, h:20} : null);
      setDrawing(on);
    }} />
    {region && <>
      <Segmented label={t("tl_remove")} value={region.mode} onChange={mode => change({...region,mode})}
        options={["box","blur"].map(value => ({value, label:t(value === "box" ? "tl_box" : "tl_blur")}))} />
      <Button variant="secondary" onClick={() => setDrawing(!drawing)}>{t(drawing ? "tl_draw_now" : "tl_draw")}</Button>
      <div className="row gap wrap">{["x","y","w","h"].map(key => {
        const max = 100 - region[({x:"w", y:"h", w:"x", h:"y"})[key]];
        return <label key={key}>{key} {Math.round(region[key])}%
          <input type="range" min={key === "w" || key === "h" ? 1 : 0} max={max} step=".1" value={region[key]}
            onChange={e => change({...region,[key]: Number(e.target.value)})} />
        </label>;
      })}</div>
    </>}
  </>;
}
