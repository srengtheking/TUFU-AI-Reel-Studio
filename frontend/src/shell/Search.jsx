import { LuFileText, LuFilm, LuImage, LuSearch } from "react-icons/lu";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { SECTIONS } from "../routes.js";
import { ICONS } from "./icons.js";

/** Pages, projects, media and movies in one box. Ctrl+K focuses it; arrows and Enter choose. */
export default function Search() {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const [found, setFound] = useState(null);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(0);
  const input = useRef(null);
  const box = useRef(null);
  useEffect(() => {
    const key = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.current?.focus();
      }
    };
    const out = (e) => !box.current?.contains(e.target) && setOpen(false);
    window.addEventListener("keydown", key);
    document.addEventListener("mousedown", out);
    return () => {
      window.removeEventListener("keydown", key);
      document.removeEventListener("mousedown", out);
    };
  }, []);
  useEffect(() => {
    setAt(0);
    const text = q.trim();
    if (!text) {
      setFound(null);
      return undefined;
    }
    const ctl = new AbortController();
    const timer = setTimeout(() => {
      api(`/api/search?q=${encodeURIComponent(text)}`, { signal: ctl.signal })
        .then(setFound)
        .catch(() => {});
    }, 200);
    return () => {
      clearTimeout(timer);
      ctl.abort();
    };
  }, [q]);
  const results = useMemo(() => {
    const text = q.trim().toLowerCase();
    if (!text) return [];
    const pages = Object.values(SECTIONS)
      .flatMap((s) =>
        s.pages.map(([route, label]) => ({
          key: route,
          href: `#/${route}`,
          title: t(label),
          kind: t("s_page"),
          icon: ICONS[s.icon],
        })),
      )
      .filter(
        (p, i, all) =>
          p.title.toLowerCase().includes(text) &&
          all.findIndex((x) => x.title === p.title) === i,
      )
      .slice(0, 6);
    return [
      ...pages,
      ...(found?.projects || []).map((p) => ({
        key: p.id,
        href: `#/projects/${p.id}`,
        title: p.title || p.id.slice(0, 8),
        kind: t("job"),
        icon: LuFileText,
      })),
      ...(found?.movies || []).map((m) => ({
        key: m.id,
        href: `#/movies/${m.id}`,
        title: m.title || m.id.slice(0, 8),
        kind: t("nav_movie"),
        icon: LuFilm,
      })),
      ...(found?.assets || []).map((a) => ({
        key: a.id,
        href: "#/media",
        title: a.title,
        kind: t("nav_media"),
        icon: LuImage,
      })),
    ];
  }, [q, found, t]);
  const go = (r) => {
    location.hash = r.href;
    setOpen(false);
    setQ("");
    input.current?.blur();
  };
  return (
    <div className="search" ref={box}>
      <LuSearch aria-hidden="true" />
      <input
        ref={input}
        type="search"
        role="combobox"
        aria-expanded={open && !!q.trim()}
        aria-controls="search-results"
        aria-activedescendant={results[at] ? `sr-${at}` : undefined}
        aria-label={t("s_search")}
        placeholder={t("s_search")}
        value={q}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setAt((i) =>
              results.length
                ? (i + (e.key === "ArrowDown" ? 1 : -1) + results.length) %
                  results.length
                : 0,
            );
          } else if (e.key === "Enter" && results[at]) go(results[at]);
          else if (e.key === "Escape") {
            setOpen(false);
            input.current?.blur();
          }
        }}
      />
      <kbd>Ctrl K</kbd>
      {open && q.trim() && (
        <ul
          id="search-results"
          className="popover left"
          role="listbox"
          aria-label={t("s_results")}
        >
          {results.length === 0 && (
            <li className="none">{t("s_no_results")}</li>
          )}
          {results.map((r, i) => (
            <li
              key={r.kind + r.key}
              id={`sr-${i}`}
              role="option"
              aria-selected={i === at}
              onMouseEnter={() => setAt(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                go(r);
              }}
            >
              <r.icon aria-hidden="true" />
              <span>{r.title}</span>
              <small>{r.kind}</small>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
