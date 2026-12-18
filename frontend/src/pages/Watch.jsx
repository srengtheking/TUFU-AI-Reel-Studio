import { useEffect, useRef, useState } from "react";
import { api, fmtTime, loadLocal, storeLocal } from "../api.js";
import { LuBookmark, LuBookmarkCheck, LuExternalLink, LuPlay } from "react-icons/lu";
import { useI18n } from "../i18n.jsx";
import { Button, Card, PageHead } from "../components/kit.jsx";
import { ErrorBox, Field, useToast } from "../components/ui.jsx";

const picks = [
  ["2B_njMCRCvU", "Gundam · The Witch from Mercury · 01", "GUNDAM CHANNEL INTL"],
  ["9CGih4gMRlk", "Sonic X · 01 · EN Dub", "Anime! on TMS"],
  ["YXKE5sr1FiQ", "Haikyu!! · Lev Appears! · OVA", "Ani-One Asia"],
  ["OgyORlzV0uw", "Bleach · 01", "Ani-One Asia"],
  ["NZyO-FFwmHE", "Code Geass · 01", "Ani-One Asia"],
  ["7jLv_j-m8F4", "Mobile Suit Gundam 00 · 01", "GUNDAM CHANNEL INTL"],
].map(([id, title, channel]) => ({ id, title, channel }));

const savedKey = "tufu.watch.saved";
const sites = [
  ["iQIYI", "https://www.iq.com/anime?lang=en_us"],
  ["Bilibili", "https://www.bilibili.tv/en"],
  ["WeTV", "https://wetv.vip/en"],
];
const linkFor = item => item.link || "https://www.youtube.com/watch?v=" + item.id;

// Only construct player URLs from validated IDs. Never embed raw pasted HTML or arbitrary sites.
function player(value) {
  let url;
  try { url = new URL(value.trim()); } catch { return null; }
  if (url.protocol !== "https:" || url.username || url.password || url.port) return null;
  const host = url.hostname.replace(/^www\./, "");
  const parts = url.pathname.split("/").filter(Boolean);
  if (host === "vimeo.com" || host === "player.vimeo.com") {
    const id = parts[0] === "video" ? parts[1] : parts[0];
    if (/^\d{1,15}$/.test(id || "")) return { src: "https://player.vimeo.com/video/" + id, link: "https://vimeo.com/" + id };
  }
  let id;
  if (host === "youtu.be") id = parts[0];
  if (["youtube.com", "m.youtube.com", "youtube-nocookie.com"].includes(host)) {
    id = ["shorts", "embed", "live"].includes(parts[0]) ? parts[1] : url.searchParams.get("v");
  }
  if (!/^[a-zA-Z0-9_-]{11}$/.test(id || "")) return null;
  return { src: "https://www.youtube-nocookie.com/embed/" + id, link: "https://www.youtube.com/watch?v=" + id };
}

export default function Watch() {
  const { t } = useI18n();
  const toast = useToast();
  const top = useRef(null);
  const [channels, setChannels] = useState({});
  const [channel, select] = useState("");
  const [query, type] = useState("");
  const [items, list] = useState(picks);
  const [saved, setSaved] = useState(() => {
    const data = loadLocal(savedKey, []);
    return Array.isArray(data) ? data.filter(x => x && typeof x.link === "string" && player(x.link)?.link === x.link) : [];
  });
  const [view, setView] = useState("featured");
  const [filter, setFilter] = useState("");
  const [resultLabel, label] = useState("");
  const [next, more] = useState("");
  const [busy, wait] = useState(false);
  const [error, fail] = useState(null);
  const [active, display] = useState(null);
  const [copyText, fallback] = useState("");
  const visible = (view === "saved" ? saved : view === "featured" ? picks : items).filter(v =>
    (v.title + " " + v.channel).toLowerCase().includes(filter.trim().toLowerCase()));
  const position = visible.findIndex(item => linkFor(item) === active?.link);
  function changeView(value) {
    setView(value);
    setFilter("");
    fail(null);
  }
  function bookmark(item) {
    const link = linkFor(item);
    const selected = saved.some(x => x.link === link);
    const caption = selected ? t("wa_unsave") : t("wa_save");
    return <Button small variant={selected ? "secondary" : "ghost"} icon={selected ? LuBookmarkCheck : LuBookmark}
      aria-label={caption + " · " + item.title} aria-pressed={selected} onClick={() => {
        const updated = selected ? saved.filter(x => x.link !== link) :
          [{ link, title: item.title, channel: item.channel, duration_s: item.duration_s }, ...saved];
        if (storeLocal(savedKey, updated)) setSaved(updated);
        else fail(new Error(t("wa_storage")));
      }}>{caption}</Button>;
  }
  useEffect(() => { api("/api/anime/channels").then(data => {
    setChannels(data);
    select(Object.keys(data).find(id => data[id] === picks[0].channel) || Object.keys(data)[0] || "");
  }).catch(fail); }, []);
  function play(item) {
    const video = player(linkFor(item));
    if (!video) return fail(new Error(t("wa_format")));
    display({ ...item, ...video });
    fallback("");
    fail(null);
    top.current?.scrollIntoView({ block: "start" });
  }
  async function copy(link) {
    try {
      await navigator.clipboard.writeText(link);
      toast(t("lq_copied"));
    } catch { fallback(link); }
  }
  async function search(page = "", latest = false) {
    if (busy) return;
    const term = latest ? "" : query.trim();
    if (/^(?:[a-z]+:|\/\/)/i.test(term)) {
      const parsed = player(term);
      if (!parsed) return fail(new Error(t("wa_format")));
      return play({ ...parsed, title: parsed.link.split(/[=/]/).pop(), channel: new URL(parsed.link).hostname });
    }
    if (latest) type("");
    wait(true);
    fail(null);
    try {
      const params = new URLSearchParams({ channel, q: term.slice(0, 100), page });
      const result = await api("/api/anime/search?" + params);
      list(old => page ? [...old, ...result.videos.filter(v => !old.some(x => x.id === v.id))] : result.videos);
      label(channels[channel] + (term ? " · " + term : " · " + t("wa_latest")));
      if (!page) changeView("results");
      more(result.next || "");
    } catch (e) { fail(e); }
    finally { wait(false); }
  }
  return <div className="page wide">
    <PageHead title={t("n_watch")} text={t("wa_intro")}>
      <a href="#/anime" className="button ghost">{t("n_anime")}</a>
    </PageHead>
    <Card title={t("wa_find")}>
      <div className="stack">
        <div className="watch-search">
          <select aria-label={t("wa_channel")} value={channel} disabled={busy} onChange={e => {
            select(e.target.value); more(""); fail(null);
          }}>
            {Object.entries(channels).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
          <input className="grow" aria-label={t("wa_find")} value={query} maxLength={512} disabled={busy}
            placeholder={t("wa_hint")} onChange={e => { type(e.target.value); more(""); fail(null); }}
            onKeyDown={e => { if (e.key === "Enter" && !e.nativeEvent.isComposing) search(); }} />
          <Button busy={busy} onClick={() => search()}>{/^https:/i.test(query.trim()) ? t("play") : query.trim() ? t("search") : t("wa_latest")}</Button>
        </div>
        <div className="row gap wrap">
          {query && <Button variant="secondary" disabled={busy} onClick={() => search("", true)}>{t("wa_latest")}</Button>}
          {channel && <a href={"https://www.youtube.com/channel/" + channel + "/videos"} target="_blank" rel="noopener noreferrer">{channels[channel]} ↗</a>}
        </div>
        <p className="small muted">{t("wa_quota")}</p>
        <ErrorBox error={error} />
        {copyText && <Field label={t("wa_copy")}><input readOnly value={copyText} onFocus={e => e.target.select()} /></Field>}
      </div>
    </Card>
    <div ref={top} className="watch-top">
      {active && <Card title={active.title} actions={<Button variant="ghost" onClick={() => display(null)}>{t("close")}</Button>}>
        <iframe className="watch-player" key={active.src} title={active.title} src={active.src} allowFullScreen
          referrerPolicy="strict-origin-when-cross-origin" allow="encrypted-media; picture-in-picture; fullscreen" />
        <div className="row gap wrap">
          {position > 0 && <Button variant="secondary" onClick={() => play(visible[position - 1])}>{t("back")}</Button>}
          {position >= 0 && position + 1 < visible.length && <Button variant="secondary" onClick={() => play(visible[position + 1])}>{t("next")}</Button>}
          {bookmark(active)}
          <Button variant="ghost" onClick={() => copy(active.link)}>{t("wa_copy")}</Button>
          <a target="_blank" rel="noopener noreferrer" href={active.link}>{t("wa_open")}</a>
        </div>
      </Card>}
    </div>
    <div className="row gap wrap">
      <Button variant={view === "featured" ? "secondary" : "ghost"} onClick={() => changeView("featured")}>{t("wa_picks")}</Button>
      {resultLabel && <Button variant={view === "results" ? "secondary" : "ghost"} onClick={() => changeView("results")}>{t("wa_results")}</Button>}
      <Button variant={view === "saved" ? "secondary" : "ghost"} icon={LuBookmark} onClick={() => changeView("saved")}>
        {t("wa_saved")} · {saved.length}
      </Button>
      <input className="grow" type="search" value={filter} onChange={e => setFilter(e.target.value)}
        placeholder={t("wa_filter")} aria-label={t("wa_filter")} />
    </div>
    {view === "results" && <strong>{resultLabel} · {visible.length}</strong>}
    {view === "saved" && <p className="small muted">{t("wa_local")}</p>}
    {!visible.length && !busy && <p>{view === "saved" && !saved.length ? t("wa_empty") : t("no_results")}</p>}
    <div className="grid-3">
      {visible.map(v => {
        const link = linkFor(v);
        const id = new URL(link).searchParams.get("v");
        return <Card key={link}>
          <div className="stack">
            <button className="watch-cover" aria-label={t("play") + " " + v.title} onClick={() => play(v)}>
              {id ? <img alt="" loading="lazy" referrerPolicy="no-referrer" src={v.thumbnail || "https://i.ytimg.com/vi/" + id + "/mqdefault.jpg"} /> :
                <LuPlay size={36} aria-hidden="true" />}
            </button>
            <strong>{v.title}</strong>
            <span className="small muted">{v.channel}{v.duration_s ? " · " + fmtTime(v.duration_s) : ""}</span>
            <div className="row gap wrap">
              <Button small onClick={() => play(v)}>{t("play")}</Button>
              {bookmark(v)}
              <Button small variant="ghost" onClick={() => copy(link)}>{t("wa_copy")}</Button>
            </div>
          </div>
        </Card>;
      })}
    </div>
    {view === "results" && next && <Button busy={busy} variant="secondary" onClick={() => search(next)}>{t("wa_more")}</Button>}
    <Card title={t("wa_sites")}>
      <p className="muted small">{t("wa_sites_hint")}</p>
      <div className="row gap wrap">
        {sites.map(([name, href]) => <a key={name} className="button ghost" href={href} target="_blank" rel="noopener noreferrer">
          {name} <LuExternalLink aria-hidden="true" />
        </a>)}
      </div>
    </Card>
  </div>;
}
