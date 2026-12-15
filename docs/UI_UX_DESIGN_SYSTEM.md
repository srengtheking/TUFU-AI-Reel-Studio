# UI/UX design system

Source of truth: `frontend/src/styles/tokens.css` (values) and `frontend/src/components/kit.jsx` (components). Screenshots: [screenshots/](screenshots/).

## Rules

1. Flat, solid colours only. No gradient, shadow, glow or glass effect anywhere. `tests/unit/design.test.mjs` fails the build check when one appears in CSS or JSX, and the browser test checks the computed styles.
2. One primary (purple) button per group of actions. Everything else is secondary or ghost; destructive actions are red and always ask first.
3. Show only real data. No sample numbers: an unknown value is a dash or "not measured", never zero.
4. Every label exists in English and Khmer. No Thai.
5. Works from 390 px to 1920 px wide, without sideways scrolling, in both themes.

## Colours (dark theme)

| Token | Value | Use |
|---|---|---|
| `--bg` | #0B0F19 | page |
| `--side` | #111827 | sidebar, top bar, quiet panels |
| `--panel` | #1E293B | cards |
| `--line` | #334155 | borders |
| `--text` / `--muted` | #F8FAFC / #94A3B8 | text |
| `--accent` | #7C3AED | primary action, selection |
| `--secondary` | #2563EB | secondary emphasis |
| `--success` / `--warning` / `--error` | #16A34A / #D97706 / #DC2626 | states |

The light theme uses the same token names with light values. Components never contain colour values of their own, with two exceptions: the timeline tracks and the flat tiles that stand for the renderer's background templates (`studio.css`).

## Type and icons

Inter for English, Kantumruy Pro for Khmer, both bundled (no request to a font service). Icons are Lucide (`react-icons/lu`); older pages still use Feather icons (`react-icons/fi`), which have the same line style.

## Layout

- Sidebar with five groups: Workspace, AI production, AI creative tools, Automation, System. It can be collapsed; the choice is remembered. Counters show active jobs and waiting approvals.
- Top bar: where you are, search (Ctrl+K), New project, assistant, background jobs, notifications, language, theme, server state, profile.
- Pages that belong together are tabs under the top bar.

## Components (`kit.jsx`)

Button, Card, PageHead, Field helpers, Segmented, Tabs, Steps, Badge, StatusIndicator, Ring and Sparkline, VideoPlayer, Waveform, EmptyState, ErrorState, Loaded (loading/error/empty in one), DataTable. Dialogs: `await ask({...})` from `lib/confirm.jsx`; browser dialogs (`window.confirm`) are not used.

## Accessibility

Visible focus ring, skip link, labels on every icon button, `aria-current` in menus, live regions for progress, reduced-motion support. The video editor can be used with the keyboard: Space, S, Delete, Ctrl+Z/Y, Ctrl+D, arrows, Home, End.
