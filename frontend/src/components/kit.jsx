// Shared building blocks of the studio. Basics (Field, Select, Toggle, Modal, uploads…) live in ui.jsx.
import { LuCheck, LuCircleAlert, LuInbox, LuRefreshCw } from "react-icons/lu";
import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api.js";
import { useI18n } from "../i18n.jsx";
import { Spinner } from "./ui.jsx";

const cx = (...c) => c.filter(Boolean).join(" ");

/** variant: primary | secondary | ghost | success | danger | blue */
export function Button({
  variant = "primary",
  icon: Icon,
  busy,
  small,
  children,
  className,
  ...rest
}) {
  return (
    <button
      type="button"
      className={cx(
        "btn",
        variant,
        small && "small",
        !children && "icon-only",
        className,
      )}
      aria-busy={busy || undefined}
      {...rest}
      disabled={busy || rest.disabled}
    >
      {busy ? <Spinner /> : Icon && <Icon aria-hidden="true" />}
      {children}
    </button>
  );
}

export function Card({
  title,
  icon: Icon,
  actions,
  children,
  className,
  as: Tag = "section",
  flush,
}) {
  const id = useId();
  return (
    <Tag
      className={cx("card", flush && "flush", className)}
      aria-labelledby={title ? id : undefined}
    >
      {(title || actions) && (
        <header className="card-head">
          <h2 id={id}>
            {Icon && <Icon aria-hidden="true" />}
            {title}
          </h2>
          {actions && <div className="row gap-s wrap">{actions}</div>}
        </header>
      )}
      {children}
    </Tag>
  );
}

export function PageHead({ title, text, children }) {
  return (
    <header className="page-title">
      <div>
        <h1>{title}</h1>
        {text && <p>{text}</p>}
      </div>
      {children && <div className="row gap wrap">{children}</div>}
    </header>
  );
}

/** Tab list with arrow-key navigation. tabs: [{id, label, icon, count}] */
export function Tabs({ tabs, value, onChange, label, small }) {
  const refs = useRef({});
  const move = (e) => {
    const i = tabs.findIndex((x) => x.id === value);
    const next = {
      ArrowRight: i + 1,
      ArrowLeft: i - 1,
      Home: 0,
      End: tabs.length - 1,
    }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    onChange(tab.id);
    refs.current[tab.id]?.focus();
  };
  return (
    <div
      className={cx("tabbar", small && "small")}
      role="tablist"
      aria-label={label}
      onKeyDown={move}
    >
      {tabs.map(({ id, label: text, icon: Icon, count }) => (
        <button
          key={id}
          type="button"
          role="tab"
          ref={(el) => (refs.current[id] = el)}
          aria-selected={id === value}
          tabIndex={id === value ? 0 : -1}
          onClick={() => onChange(id)}
        >
          {Icon && <Icon aria-hidden="true" />}
          <span>{text}</span>
          {count ? <span className="count">{count}</span> : null}
        </button>
      ))}
    </div>
  );
}

/** A small set of choices where one is on. options: [{value, label, icon, title}] */
export function Segmented({ options, value, onChange, label }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          title={o.title}
          aria-label={o.title}
          disabled={o.disabled}
          onClick={() => onChange(o.value)}
        >
          {o.icon && <o.icon aria-hidden="true" />}
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Button that opens a panel; closes on Escape, outside click or choosing a link/button marked data-close. */
export function Dropdown({
  trigger,
  label,
  children,
  align = "right",
  className,
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const btn = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const out = (e) => !ref.current?.contains(e.target) && setOpen(false);
    const esc = (e) => {
      if (e.key === "Escape") {
        setOpen(false);
        btn.current?.focus();
      }
    };
    document.addEventListener("mousedown", out);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", out);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <div className={cx("dropdown", className)} ref={ref}>
      <button
        type="button"
        ref={btn}
        className="top-btn"
        aria-label={label}
        title={label}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {trigger}
      </button>
      {open && (
        <div
          className={cx("popover", align)}
          onClick={(e) => e.target.closest("a,[data-close]") && setOpen(false)}
        >
          {typeof children === "function"
            ? children(() => setOpen(false))
            : children}
        </div>
      )}
    </div>
  );
}

export function EmptyState({ icon: Icon = LuInbox, title, text, children }) {
  return (
    <div className="empty-state">
      <span className="empty-icon">
        <Icon aria-hidden="true" />
      </span>
      <strong>{title}</strong>
      {text && <p>{text}</p>}
      {children && <div className="row gap wrap center">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }) {
  const { t } = useI18n();
  return (
    <div className="error-state" role="alert">
      <LuCircleAlert aria-hidden="true" />
      <div>
        <strong>{t("s_load_failed")}</strong>
        <p>{String(error?.message || error)}</p>
      </div>
      {onRetry && (
        <Button variant="ghost" small icon={LuRefreshCw} onClick={onRetry}>
          {t("retry")}
        </Button>
      )}
    </div>
  );
}

export function Skeleton({ rows = 3, height = 18 }) {
  const { t } = useI18n();
  return (
    <div className="skeleton" role="status" aria-label={t("loading")}>
      {Array.from({ length: rows }, (_, i) => (
        <span
          key={i}
          style={{ height, width: `${[100, 82, 92, 70][i % 4]}%` }}
        />
      ))}
    </div>
  );
}

/** Loading, error, empty or content: the four states every list needs. */
export function Loaded({ live, empty, isEmpty, rows, height, children }) {
  if (live.data == null)
    return live.error ? (
      <ErrorState error={live.error} onRetry={live.refresh} />
    ) : (
      <Skeleton rows={rows} height={height} />
    );
  if (isEmpty?.(live.data)) return empty;
  return children(live.data);
}

/** tone: ok | busy | warn | bad | off */
export function StatusIndicator({ tone = "off", children }) {
  return (
    <span className={cx("status-dot", tone)}>
      <i aria-hidden="true" />
      {children}
    </span>
  );
}

export function Badge({ tone = "", children, title }) {
  return (
    <span className={cx("badge", tone)} title={title}>
      {children}
    </span>
  );
}

/** Percent ring. ``value`` null = not measurable here. */
export function Ring({ value, label, detail, tone, size = 76 }) {
  const { t } = useI18n();
  const r = 32;
  const c = 2 * Math.PI * r;
  const known = value != null;
  const level = tone || (value >= 90 ? "bad" : value >= 75 ? "warn" : "ok");
  return (
    <figure className="ring">
      <svg
        viewBox="0 0 76 76"
        width={size}
        height={size}
        role="img"
        aria-label={`${label}: ${known ? `${Math.round(value)}%` : t("s_not_measured")}`}
      >
        <circle className="ring-track" cx="38" cy="38" r={r} />
        {known && (
          <circle
            className={`ring-fill ${level}`}
            cx="38"
            cy="38"
            r={r}
            strokeDasharray={`${(c * Math.min(100, value)) / 100} ${c}`}
            transform="rotate(-90 38 38)"
          />
        )}
        <text x="38" y="43">
          {known ? `${Math.round(value)}%` : "–"}
        </text>
      </svg>
      <figcaption>
        <strong>{label}</strong>
        {detail && <small>{detail}</small>}
      </figcaption>
    </figure>
  );
}

/** Line of the last measurements (0-100). Gaps stay gaps. */
export function Sparkline({
  values = [],
  tone = "accent",
  label,
  height = 40,
}) {
  const n = Math.max(values.length - 1, 1);
  const parts = [];
  let run = [];
  values.forEach((v, i) => {
    if (v == null) {
      if (run.length) parts.push(run);
      run = [];
    } else
      run.push(
        `${((i / n) * 100).toFixed(2)},${(38 - (Math.min(100, v) / 100) * 36).toFixed(2)}`,
      );
  });
  if (run.length) parts.push(run);
  return (
    <svg
      className={`spark ${tone}`}
      viewBox="0 0 100 40"
      preserveAspectRatio="none"
      style={{ height }}
      role="img"
      aria-label={label}
    >
      {parts.map((p, i) => (
        <polyline
          key={i}
          points={p.join(" ")}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  );
}

/** columns: [{key, label, render(row), width, align}] */
export function DataTable({ columns, rows, rowKey = (r) => r.id, label }) {
  return (
    <div className="data-table" tabIndex={0} role="region" aria-label={label}>
      <table>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} style={{ width: c.width, textAlign: c.align }}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={rowKey(r, i)}>
              {columns.map((c) => (
                <td key={c.key} style={{ textAlign: c.align }}>
                  {c.render ? c.render(r, i) : r[c.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** steps: [{id, label, state: done|current|failed|waiting, note}] */
export function Steps({ steps, label }) {
  return (
    <ol className="steps" aria-label={label}>
      {steps.map((s, i) => (
        <li
          key={s.id}
          className={s.state}
          aria-current={s.state === "current" ? "step" : undefined}
        >
          <span className="step-dot">
            {s.state === "done" ? (
              <LuCheck aria-hidden="true" />
            ) : s.state === "current" ? (
              <Spinner />
            ) : (
              i + 1
            )}
          </span>
          <span className="step-text">
            {s.label}
            {s.note && <small>{s.note}</small>}
          </span>
        </li>
      ))}
    </ol>
  );
}

const waves = new Map();
/** Measured loudness of a library sound, as bars. ``from``/``to`` (0-1) cut out a part. */
export function Waveform({ assetId, from = 0, to = 1, className }) {
  const [peaks, setPeaks] = useState(() => waves.get(assetId) || null);
  useEffect(() => {
    if (!assetId || waves.has(assetId)) {
      setPeaks(waves.get(assetId) || null);
      return undefined;
    }
    let stop = false;
    api(`/api/assets/${assetId}/waveform?points=300`)
      .then((d) => {
        waves.set(assetId, d.peaks);
        if (!stop) setPeaks(d.peaks);
      })
      .catch(() => waves.set(assetId, []));
    return () => {
      stop = true;
    };
  }, [assetId]);
  if (!peaks?.length) return null;
  const part = peaks.slice(
    Math.floor(from * peaks.length),
    Math.max(Math.ceil(to * peaks.length), 1),
  );
  const d = part
    .map(
      (p, i) =>
        `M${i + 0.5} ${(20 - Math.max(0.4, p * 19)).toFixed(1)}V${(20 + Math.max(0.4, p * 19)).toFixed(1)}`,
    )
    .join("");
  return (
    <svg
      className={cx("waveform", className)}
      viewBox={`0 0 ${part.length} 40`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}

/** `aspect="auto"` takes the shape of the video itself. */
export function VideoPlayer({ src, aspect = "9:16", label, empty }) {
  const [own, setOwn] = useState("16 / 9");
  const ratio = aspect === "auto" ? own : aspect.replace(":", " / ");
  return (
    <div className="player" style={{ aspectRatio: ratio }}>
      {src ? (
        <video
          key={src}
          src={src}
          controls
          playsInline
          preload="metadata"
          aria-label={label}
          onLoadedMetadata={({ currentTarget: v }) =>
            v.videoWidth && setOwn(`${v.videoWidth} / ${v.videoHeight}`)
          }
        />
      ) : (
        <div className="player-empty">{empty}</div>
      )}
    </div>
  );
}
