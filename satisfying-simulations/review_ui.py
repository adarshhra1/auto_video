"""Ultra-clean YouTube / YouTube Studio–inspired dashboard CSS & JS.

Zero external dependencies (works fully offline on 127.0.0.1).
Design principles:
- Quiet, airy cards: thumbnail + title + 1 metadata line + primary action.
- Progressive disclosure: all heavy forms live in a slide-over Studio Drawer.
- Single clear hierarchy: centered YouTube-style search, clean filter chips.
"""
from __future__ import annotations

DASHBOARD_CSS = r"""
:root {
  color-scheme: dark;
  --bg: #0f0f0f;
  --surface: #181818;
  --surface-hover: #222222;
  --surface-elevated: #212121;
  --surface-inset: #121212;
  --border: rgba(255, 255, 255, 0.08);
  --border-strong: rgba(255, 255, 255, 0.16);
  --text: #f1f1f1;
  --text-soft: #d4d4d4;
  --muted: #9a9a9a;
  --accent: #3ea6ff;
  --accent-hover: #65b8ff;
  --accent-soft: rgba(62, 166, 255, 0.14);
  --accent-border: rgba(62, 166, 255, 0.4);
  --yt-red: #ff0033;
  --ok: #2ba640;
  --ok-soft: rgba(43, 166, 64, 0.14);
  --ok-border: rgba(43, 166, 64, 0.4);
  --warn: #f59e0b;
  --warn-soft: rgba(245, 158, 11, 0.14);
  --warn-border: rgba(245, 158, 11, 0.4);
  --danger: #ff4e45;
  --danger-soft: rgba(255, 78, 69, 0.14);
  --danger-border: rgba(255, 78, 69, 0.4);
  --radius-sm: 8px;
  --radius: 12px;
  --radius-lg: 14px;
  --shadow: 0 20px 50px rgba(0, 0, 0, 0.65);
  --sidebar-w: 220px;
  --panel-inset: #121212;
  --header-h: 118px;
  --font: "Roboto", ui-sans-serif, -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Helvetica, Arial, sans-serif;
  --mono: ui-monospace, "SF Mono", Menlo, Monaco, Consolas, monospace;
}

[data-theme="light"] {
  color-scheme: light;
  --bg: #ffffff;
  --surface: #f8f8f8;
  --surface-hover: #f2f2f2;
  --surface-elevated: #ffffff;
  --surface-inset: #f4f4f4;
  --border: rgba(0, 0, 0, 0.08);
  --border-strong: rgba(0, 0, 0, 0.16);
  --text: #0f0f0f;
  --text-soft: #272727;
  --muted: #606060;
  --accent: #065fd4;
  --accent-hover: #0551b5;
  --accent-soft: rgba(6, 95, 212, 0.1);
  --accent-border: rgba(6, 95, 212, 0.35);
  --ok: #1b873f;
  --ok-soft: rgba(27, 135, 63, 0.1);
  --ok-border: rgba(27, 135, 63, 0.35);
  --warn: #b45309;
  --warn-soft: rgba(180, 83, 9, 0.1);
  --warn-border: rgba(180, 83, 9, 0.32);
  --danger: #cc0000;
  --danger-soft: rgba(204, 0, 0, 0.08);
  --danger-border: rgba(204, 0, 0, 0.32);
  --shadow: 0 20px 50px rgba(0, 0, 0, 0.16);
  --panel-inset: #f4f4f4;
}

*, *::before, *::after {
  box-sizing: border-box;
}

html, body {
  margin: 0;
  padding: 0;
}

body {
  overflow-x: hidden;
  font-family: var(--font);
  background: var(--bg);
  color: var(--text);
  font-size: 14px;
  line-height: 1.45;
  -webkit-font-smoothing: antialiased;
}

body.drawer-open {
  overflow: hidden;
}

a {
  color: var(--accent);
  text-decoration: none;
}

a:hover {
  text-decoration: underline;
}

h1, h2, h3, h4 {
  margin: 0;
  font-weight: 500;
  letter-spacing: -0.01em;
}

kbd {
  display: inline-block;
  padding: 0.05rem 0.35rem;
  font-family: var(--mono);
  font-size: 0.7rem;
  border-radius: 4px;
  background: var(--surface-inset);
  border: 1px solid var(--border-strong);
  color: var(--muted);
}

::-webkit-scrollbar {
  width: 8px;
  height: 8px;
}
::-webkit-scrollbar-track {
  background: transparent;
}
::-webkit-scrollbar-thumb {
  background: rgba(128, 128, 128, 0.3);
  border-radius: 999px;
}
::-webkit-scrollbar-thumb:hover {
  background: rgba(128, 128, 128, 0.5);
}

/* ---------- App Shell ---------- */

.app-shell {
  display: grid;
  grid-template-columns: var(--sidebar-w) minmax(0, 1fr);
  min-height: 100vh;
}

.sidebar {
  min-width: 0;
  overflow-y: auto;
  overflow-x: hidden;
  position: sticky;
  top: 0;
  height: 100vh;
  background: var(--bg);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 0.85rem 0.7rem;
  gap: 0.9rem;
  z-index: 30;
}

.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  padding: 0.25rem 0.6rem 0.5rem;
}

.brand-mark {
  width: 30px;
  height: 22px;
  border-radius: 6px;
  background: var(--yt-red);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.brand-mark svg {
  width: 16px;
  height: 16px;
}

.brand-title {
  font-size: 1rem;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text);
}

.brand-sub {
  font-size: 0.7rem;
  color: var(--muted);
}

.nav-group {
  display: flex;
  flex-direction: column;
  gap: 0.12rem;
}

.nav-item {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 0.85rem;
  width: 100%;
  padding: 0.6rem 0.75rem;
  border-radius: 10px;
  border: none;
  background: transparent;
  color: var(--text-soft);
  font: inherit;
  font-size: 0.88rem;
  font-weight: 400;
  cursor: pointer;
  text-align: left;
  transition: background 0.12s ease;
}

.nav-item svg {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  opacity: 0.85;
}

.nav-item:hover {
  background: var(--surface-hover);
  color: var(--text);
}

.nav-item.active {
  background: var(--surface-hover);
  color: var(--text);
  font-weight: 600;
}

.nav-badge {
  margin-left: auto;
  font-size: 0.74rem;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.sidebar-spacer {
  flex: 1;
}

.sidebar-status {
  border-top: 1px solid var(--border);
  padding: 0.75rem 0.6rem 0.2rem;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
}

.status-row {
  gap: 0.5rem;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 0.76rem;
  color: var(--muted);
}

.status-pill {
  min-width: 0;
  overflow-wrap: anywhere;
  text-align: right;
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  color: var(--text-soft);
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: var(--muted);
}
.dot.ok { background: var(--ok); }
.dot.warn { background: var(--warn); }
.dot.bad { background: var(--danger); }
.dot.pulse {
  background: var(--accent);
  animation: pulse 1.5s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}

.workspace {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

/* ---------- YouTube-style Top Header ---------- */

header {
  position: sticky;
  top: 0;
  z-index: 20;
  background: color-mix(in srgb, var(--bg) 92%, transparent);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  padding: 0.65rem 1.75rem 0.55rem;
  border-bottom: 1px solid var(--border);
}

.topbar {
  display: grid;
  grid-template-columns: minmax(72px, auto) minmax(180px, 520px) minmax(0, auto);
  gap: 1rem;
  align-items: center;
  justify-content: space-between;
}

.brand h1 {
  font-size: 1.05rem;
  font-weight: 600;
  white-space: nowrap;
}

.search-wrap {
  min-width: 0;
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
}

.search-wrap svg {
  position: absolute;
  left: 0.9rem;
  width: 16px;
  height: 16px;
  color: var(--muted);
  pointer-events: none;
}

#search {
  width: 100%;
  padding: 0.55rem 2.2rem 0.55rem 2.5rem;
  font-size: 0.9rem;
  background: var(--surface-inset);
  border: 1px solid var(--border-strong);
  border-radius: 999px;
  color: var(--text);
  transition: border-color 0.14s ease;
}

#search:focus {
  outline: none;
  border-color: var(--accent);
}

.search-kbd {
  position: absolute;
  right: 0.85rem;
  pointer-events: none;
}

body:not([data-view="pipeline"]) .search-wrap,
body:not([data-view="pipeline"]) #sort,
body:not([data-view="pipeline"]) #layout-toggle,
body:not([data-view="pipeline"]) #delete-rejected { display: none !important; }
.toolbar {
  display: flex;
  flex-wrap: wrap;
  min-width: 0;
  gap: 0.4rem;
  align-items: center;
  justify-content: flex-end;
}

#sort {
  width: auto;
  padding: 0.42rem 0.7rem;
  font-size: 0.82rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--text);
  cursor: pointer;
}

.chips-bar {
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  margin-top: 0.65rem;
}

.stage-nav {
  flex: 1 1 520px;
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
  align-items: center;
}

.stage-btn {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.38rem 0.85rem;
  border-radius: 8px;
  border: none;
  background: var(--surface);
  color: var(--text);
  cursor: pointer;
  font: inherit;
  font-size: 0.84rem;
  font-weight: 500;
  transition: background 0.12s ease, color 0.12s ease;
}

.stage-btn:hover {
  background: var(--surface-hover);
}

.stage-btn.active {
  background: var(--text);
  color: var(--bg);
}

.stage-btn strong {
  font-weight: 500;
  opacity: 0.72;
  font-variant-numeric: tabular-nums;
}

.arrow {
  display: none;
}

.meta-right {
  flex: 0 1 340px;
  min-width: 0;
  justify-content: flex-end;
  display: flex;
  align-items: center;
  gap: 0.6rem;
}

#jobs {
  font-size: 0.78rem;
  color: var(--muted);
  white-space: pre-wrap;
  max-width: 340px;
  overflow-wrap: anywhere;
  text-align: right;
}

/* ---------- Buttons ---------- */

button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.35rem;
  padding: 0.45rem 0.9rem;
  border-radius: 999px;
  border: none;
  background: var(--surface);
  color: var(--text);
  cursor: pointer;
  font: inherit;
  font-size: 0.83rem;
  font-weight: 500;
  transition: background 0.12s ease, opacity 0.12s ease;
  white-space: nowrap;
}

button:hover:not(:disabled) {
  background: var(--surface-hover);
}

button:disabled {
  opacity: 0.38;
  cursor: not-allowed;
}

button.icon-btn {
  width: 34px;
  height: 34px;
  padding: 0;
  background: transparent;
  color: var(--text-soft);
}

button.icon-btn:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}

button.icon-btn svg {
  width: 18px;
  height: 18px;
}

button.primary {
  background: var(--text);
  color: var(--bg);
  font-weight: 600;
}

button.primary:hover:not(:disabled) {
  opacity: 0.88;
  background: var(--text);
}

button.approve {
  background: var(--ok-soft);
  color: var(--ok);
  font-weight: 600;
}

button.approve:hover:not(:disabled) {
  background: rgba(43, 166, 64, 0.24);
}

button.reject {
  background: var(--danger-soft);
  color: var(--danger);
  font-weight: 600;
}

button.reject:hover:not(:disabled) {
  background: rgba(255, 78, 69, 0.24);
}

button.revise {
  background: var(--warn-soft);
  color: var(--warn);
  font-weight: 600;
}

button.delete {
  background: transparent;
  color: var(--danger);
  border: 1px solid var(--danger-border);
}

button.delete:hover:not(:disabled) {
  background: var(--danger-soft);
}

button.ghost {
  background: transparent;
  color: var(--muted);
}

button.ghost:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}

button.sm {
  padding: 0.34rem 0.72rem;
  font-size: 0.79rem;
}

/* ---------- Main ---------- */

main {
  min-width: 0;
  padding: 1.5rem 1.75rem 7rem;
  max-width: 1480px;
  width: 100%;
  margin: 0 auto;
}

.view-panel {
  display: none;
}

.view-panel.active {
  display: block;
}

.sr-summary {
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 0.78rem;
  color: var(--muted);
  margin: 0 0 1.25rem;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.5rem;
}


/* ---------- KPI / stat cards (Home) ---------- */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(148px, 1fr));
  gap: 0.75rem;
  margin: 0 0 1.6rem;
  min-width: 0;
}
.kpi-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: flex-start;
  gap: 0.18rem;
  min-width: 0;
  min-height: 92px;
  padding: 0.85rem 0.95rem;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  color: var(--text);
  text-align: left;
  white-space: normal;
  overflow: hidden;
}
.kpi-card:hover:not(:disabled) { background: var(--surface-hover); }
.kpi-label {
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.kpi-value {
  font-size: 1.55rem;
  line-height: 1.1;
  font-weight: 700;
  color: var(--text);
  overflow-wrap: anywhere;
}
.kpi-value.accent { color: var(--accent); }
.kpi-value.ok { color: var(--ok); }
.kpi-value.warn { color: var(--warn); }
.kpi-value.bad { color: var(--danger); }
.kpi-sub {
  font-size: 0.74rem;
  line-height: 1.35;
  color: var(--muted);
  overflow-wrap: anywhere;
}

/* ---------- Sections ---------- */

section {
  margin-bottom: 2rem;
}

.section-head {
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  margin-bottom: 0.9rem;
}

section h2 {
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 1.05rem;
  font-weight: 600;
  color: var(--text);
}

section.empty {
  margin-bottom: 0.5rem;
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--border);
}

section.empty h2 {
  font-size: 0.85rem;
  font-weight: 400;
  color: var(--muted);
}

/* ---------- YouTube Video Grid ---------- */

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(280px, 100%), 1fr));
  gap: 1.6rem 1.15rem;
}

body.list-view .grid {
  grid-template-columns: 1fr;
  gap: 0.75rem;
}

body.list-view .card-face {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: 1rem;
  align-items: center;
}

body.list-view .media-wrap video,
body.list-view .placeholder {
  aspect-ratio: 9 / 16;
  max-height: 199px;
}

/* ---------- Minimal YouTube-Style Card Face ---------- */

.card {
  overflow: hidden;
  position: relative;
  min-width: 0;
}

.card:focus {
  outline: none;
}

.card:focus-visible .media-wrap {
  box-shadow: 0 0 0 2px var(--accent);
}

.card-face {
  display: flex;
  flex-direction: column;
  gap: 0.65rem;
}

.media-wrap {
  isolation: isolate;
  position: relative;
  border-radius: var(--radius);
  overflow: hidden;
  background: var(--surface);
  transition: border-radius 0.15s ease, transform 0.15s ease;
}

.media-wrap video {
  display: block;
  width: 100%;
  aspect-ratio: 9 / 16;
  max-height: 520px;
  object-fit: contain;
  background: #000;
}

.placeholder {
  width: 100%;
  aspect-ratio: 9 / 16;
  max-height: 520px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: 0.5rem;
  padding: 1.25rem;
  background:
    radial-gradient(circle at 25% 20%, rgba(62, 166, 255, 0.14), transparent 55%),
    radial-gradient(circle at 80% 80%, rgba(255, 0, 51, 0.08), transparent 55%),
    var(--surface);
  cursor: pointer;
}

.placeholder strong {
  font-size: 0.92rem;
  font-weight: 600;
  color: var(--text);
}

.swatch-row {
  display: inline-flex;
  gap: 0.3rem;
}

.swatch {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, 0.3);
}

.media-badge {
  position: absolute;
  top: 0.55rem;
  right: 0.55rem;
  z-index: 3;
  max-width: calc(100% - 1.1rem);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: rgba(0, 0, 0, 0.8);
  color: #fff;
  font-size: 0.72rem;
  font-weight: 600;
  padding: 0.15rem 0.45rem;
  border-radius: 4px;
  pointer-events: none;
}

.media-badge.bad {
  background: rgba(204, 0, 0, 0.92);
}

.media-badge.ok {
  background: rgba(27, 135, 63, 0.9);
}

.card-select-wrap {
  position: absolute;
  top: 0.55rem;
  left: 0.55rem;
  z-index: 4;
  background: rgba(0, 0, 0, 0.65);
  border-radius: 6px;
  padding: 0.22rem 0.32rem;
  display: inline-flex;
  align-items: center;
  opacity: 0.35;
  transition: opacity 0.14s ease;
}

.card:hover .card-select-wrap,
.card-select-wrap:has(input:checked) {
  opacity: 1;
}

.card-select-wrap input {
  margin: 0;
  accent-color: var(--accent);
  width: 15px;
  height: 15px;
  cursor: pointer;
}

.card-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  padding: 0 0.1rem;
}

.card-title-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.5rem;
}

.card h3 {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 0.96rem;
  font-weight: 600;
  line-height: 1.3;
  color: var(--text);
  overflow-wrap: anywhere;
  cursor: pointer;
}

.card h3:hover {
  color: var(--accent);
}

.card-sub {
  overflow-wrap: anywhere;
  font-size: 0.8rem;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.card-meta-line {
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem;
  font-size: 0.78rem;
  color: var(--muted);
  margin-top: 0.1rem;
}

.card-face-actions {
  flex-wrap: wrap;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 0.4rem;
  margin-top: 0.35rem;
}

.card-face-actions .primary {
  flex: 1 1 100%;
  min-width: 0;
}
.card-face-actions button {
  max-width: 100%;
  flex: 1 1 auto;
  min-width: 0;
  white-space: normal;
  overflow-wrap: anywhere;
  text-align: center;
  line-height: 1.25;
  padding-inline: 0.65rem;
  font-size: 0.8rem;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  border-radius: 6px;
  padding: 0.12rem 0.48rem;
  font-size: 0.72rem;
  font-weight: 500;
  background: var(--surface);
  color: var(--text-soft);
  white-space: normal;
  overflow-wrap: anywhere;
  max-width: 100%;
  line-height: 1.3;
}

.chip.ok {
  background: var(--ok-soft);
  color: var(--ok);
}
.chip.ok a {
  color: var(--ok);
  font-weight: 600;
}
.chip.bad {
  background: var(--danger-soft);
  color: var(--danger);
  font-weight: 600;
}
.chip.warn {
  background: var(--warn-soft);
  color: var(--warn);
}
.chip.stage {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

/* ---------- Slide-Over Studio Drawer (Progressive Disclosure) ---------- */

.card-drawer {
  display: none;
}

.card.is-open .card-drawer {
  display: flex;
  flex-direction: column;
  position: fixed;
  top: 0;
  right: 0;
  width: min(560px, 100vw);
  height: 100vh;
  background: var(--surface-elevated);
  border-left: 1px solid var(--border-strong);
  box-shadow: var(--shadow);
  z-index: 60;
  animation: drawerIn 0.18s ease-out;
}

@keyframes drawerIn {
  from { transform: translateX(32px); opacity: 0.5; }
  to { transform: translateX(0); opacity: 1; }
}

.drawer-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(3px);
  z-index: 50;
  display: none;
}

body.drawer-open .drawer-backdrop {
  display: block;
}

.drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  min-width: 0;
  gap: 0.5rem 0.75rem;
  padding: 1rem 1.5rem 1rem 1.25rem;
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}

.drawer-header h3 {
  flex: 1 1 180px;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 1.02rem;
  cursor: default;
}
.drawer-header button {
  flex: 0 0 auto;
  white-space: nowrap;
}

.drawer-header h3:hover {
  color: var(--text);
}

.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 1.1rem 1.25rem 2rem;
  display: flex;
  flex-direction: column;
  gap: 0.9rem;
}

.card-tabs {
  display: flex;
  gap: 1.1rem;
  border-bottom: 1px solid var(--border);
  padding: 0 1.25rem;
  flex-shrink: 0;
}

.card-tab {
  padding: 0.65rem 0.1rem;
  border: none;
  border-radius: 0;
  background: transparent;
  color: var(--muted);
  font-size: 0.85rem;
  font-weight: 500;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}

.card-tab:hover:not(.active) {
  background: transparent;
  color: var(--text);
}

.card-tab.active {
  background: transparent;
  color: var(--text);
  font-weight: 600;
  border-bottom-color: var(--text);
}

.tab-pane {
  display: none;
  flex-direction: column;
  gap: 0.75rem;
}

.tab-pane.active {
  display: flex;
}

/* ---------- Forms ---------- */

.field {
  display: block;
  font-size: 0.8rem;
  font-weight: 500;
  color: var(--text-soft);
}

.field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 0.3rem;
}

.counter {
  font-size: 0.72rem;
  font-family: var(--mono);
  color: var(--muted);
}

.counter.over {
  color: var(--danger);
  font-weight: 600;
}

input[type="text"],
input[type="number"],
input[type="date"],
input[type="search"],
input.title,
input.hashtags,
input.param,
select,
textarea {
  width: 100%;
  background: var(--surface-inset);
  color: var(--text);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 0.55rem 0.7rem;
  font: inherit;
  font-size: 0.87rem;
  line-height: 1.45;
}

input:focus, select:focus, textarea:focus {
  outline: none;
  border-color: var(--accent);
}

input[type="color"].param {
  padding: 2px;
  height: 38px;
  cursor: pointer;
}

textarea {
  min-height: 4.5em;
  resize: vertical;
}

textarea.raw-json {
  font-family: var(--mono);
  font-size: 0.76rem;
  min-height: 320px;
}

.readonly {
  display: block;
  margin-top: 0.25rem;
  padding: 0.55rem 0.7rem;
  background: var(--surface-inset);
  border-radius: var(--radius-sm);
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.param-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.65rem 0.85rem;
}

.actions, .primary-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
  align-items: center;
}

.pick {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.8rem;
  color: var(--muted);
  cursor: pointer;
  user-select: none;
}

.pick input[type="checkbox"] {
  accent-color: var(--accent);
  width: 15px;
  height: 15px;
  cursor: pointer;
}

details.panel {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 0.6rem 0.8rem;
  background: var(--surface-inset);
}

details.panel summary {
  cursor: pointer;
  font-size: 0.82rem;
  font-weight: 500;
  color: var(--text-soft);
}

.error {
  margin: 0;
  color: var(--danger);
  background: var(--danger-soft);
  border-radius: var(--radius-sm);
  padding: 0.55rem 0.75rem;
  font-size: 0.78rem;
  font-family: var(--mono);
  overflow-wrap: anywhere;
}

.change {
  margin: 0;
  font-size: 0.84rem;
  color: var(--text-soft);
}

.dates, .paths, .muted {
  color: var(--muted);
  font-size: 0.78rem;
  margin: 0;
}

.paths {
  font-family: var(--mono);
  font-size: 0.72rem;
  overflow-wrap: anywhere;
}

.joblog pre {
  white-space: pre-wrap;
  max-height: 240px;
  overflow: auto;
  font-family: var(--mono);
  font-size: 0.73rem;
  background: var(--bg);
  padding: 0.65rem;
  border-radius: 6px;
  margin: 0.5rem 0 0;
}

.status {
  min-height: 1em;
  font-size: 0.78rem;
  color: var(--muted);
  margin: 0;
}

/* ---------- Secondary Views (Jobs / Captions / System) ---------- */

.panel-card {
  background: var(--surface);
  border-radius: var(--radius-lg);
  padding: 1.25rem 1.4rem;
  margin-bottom: 1.1rem;
}

.panel-card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.6rem;
  margin-bottom: 0.9rem;
}

.panel-card-head h2 {
  font-size: 1.05rem;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 0.75rem;
}

.info-tile {
  background: var(--surface-inset);
  border-radius: var(--radius);
  padding: 0.9rem 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}

.info-tile-label {
  font-size: 0.72rem;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

.info-tile-value {
  font-size: 0.95rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.table-wrap {
  overflow-x: auto;
}

table.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.85rem;
}

table.data-table th,
table.data-table td {
  text-align: left;
  padding: 0.65rem 0.75rem;
  border-bottom: 1px solid var(--border);
}

table.data-table th {
  font-size: 0.72rem;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}

.story-item {
  padding: 0.75rem 0.9rem;
  border-radius: var(--radius-sm);
  background: var(--surface-inset);
  margin-bottom: 0.5rem;
  font-size: 0.86rem;
  line-height: 1.5;
  display: flex;
  justify-content: space-between;
  gap: 0.8rem;
  align-items: flex-start;
}

.story-item.used {
  opacity: 0.6;
}

.job-row {
  background: var(--surface-inset);
  border-radius: var(--radius);
  padding: 0.85rem 1rem;
  margin-bottom: 0.65rem;
}

.job-row-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}

.job-row pre {
  margin: 0.6rem 0 0;
  background: var(--bg);
  border-radius: 6px;
  padding: 0.65rem;
  font-family: var(--mono);
  font-size: 0.73rem;
  max-height: 240px;
  overflow: auto;
  white-space: pre-wrap;
}

/* ---------- Music pool ---------- */

.music-slots {
  display: grid;
  grid-template-columns: repeat(10, 1fr);
  gap: 0.45rem;
  margin: 0.6rem 0 0.9rem;
}

.music-slot {
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 0.55rem 0.2rem;
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 0.15rem;
  font-size: 0.72rem;
  color: var(--muted);
  background: var(--surface-inset);
}

.music-slot strong { color: var(--text); font-size: 0.95rem; }
.music-slot.available { border-color: var(--ok-border); background: var(--ok-soft); }
.music-slot.assigned { border-color: var(--warn-border); background: var(--warn-soft); }
.music-slot.empty { opacity: 0.55; border-style: dashed; }

.music-track {
  background: var(--surface-inset);
  border-radius: var(--radius);
  padding: 0.85rem 1rem;
  margin-bottom: 0.65rem;
}

.music-track-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.45rem;
  margin-bottom: 0.5rem;
}

.music-track audio, .music-card audio { width: 100%; height: 36px; }
.music-credit { white-space: pre-wrap; overflow-wrap: anywhere; }
.music-cap-bar {
  height: 10px; border-radius: 5px; background: var(--surface-inset);
  border: 1px solid var(--border-strong); overflow: hidden;
  margin: 0.6rem 0 0.9rem;
}
.music-cap-bar span { display: block; height: 100%; background: var(--ok); }
.music-curve { color: var(--ok); display: block; margin: 0.4rem 0; }
.music-segment { font-size: 0.82rem; margin: 0.4rem 0; }

/* ---------- Meme Images ---------- */
.meme-progress-panel { margin: 1rem 0; }
.meme-progress-row { display: flex; gap: 0.8rem; flex-wrap: wrap; align-items: center; margin: 0.55rem 0; }
.meme-progress-count { font-weight: 700; font-variant-numeric: tabular-nums; }
.meme-progress-bar { flex-basis: 100%; height: 10px; border-radius: 5px; background: var(--surface-inset); border: 1px solid var(--border-strong); overflow: hidden; }
.meme-progress-bar span { display: block; height: 100%; background: var(--ok); }
.meme-controls { align-items: center; flex-wrap: wrap; }
.meme-controls input[type="search"] { min-width: 220px; }
.meme-filter.active { border-color: var(--accent, #39c2d7); color: var(--text); }
.meme-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 1rem; margin-top: 1rem; }
.meme-card { border: 1px solid var(--border); border-radius: 12px; overflow: hidden; background: var(--surface, transparent); }
.meme-thumb { width: 100%; height: 190px; object-fit: contain; display: block; background: #000; }
.meme-card-body { padding: 0.7rem; display: flex; flex-direction: column; gap: 0.45rem; }
.meme-meta { display: flex; gap: 0.4rem; flex-wrap: wrap; align-items: center; font-size: 0.82rem; }
.meme-fame { font-size: 0.82rem; margin: 0; }
.meme-delete.confirming { background: #b91c1c; color: #fff; }
.meme-card-actions { display: flex; gap: 0.5rem; }
.meme-card-actions .meme-create { flex: 1; }
.meme-select { font-size: 0.85rem; display: flex; gap: 0.35rem; align-items: center; }

#music-fetch-log pre {
  background: var(--bg); border-radius: 6px; padding: 0.65rem;
  font-family: var(--mono); font-size: 0.73rem; max-height: 240px;
  overflow: auto; white-space: pre-wrap;
}

@media (max-width: 760px) {
  .music-slots { grid-template-columns: repeat(5, 1fr); }
}

/* ---------- Floating Bulk Bar ---------- */

html { scroll-padding-top: var(--header-h); scroll-padding-bottom: 140px; }
.workspace main, .workspace { padding-bottom: 7rem; }
.card, .panel-card, section { scroll-margin-top: var(--header-h); scroll-margin-bottom: 140px; }
.audio-preview { display: inline-flex; align-items: center; gap: 0.5rem; }
.audio-duration { font-variant-numeric: tabular-nums; }
.bulk-bar {
  position: fixed;
  bottom: 1.4rem;
  left: calc(50% + (var(--sidebar-w) / 2));
  transform: translateX(-50%) translateY(130%);
  opacity: 0;
  pointer-events: none;
  z-index: 45;
  width: max-content;
  max-width: min(calc(100vw - var(--sidebar-w) - 2rem), 720px);
  justify-content: center;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.55rem;
  background: var(--surface-elevated);
  border: 1px solid var(--border-strong);
  border-radius: 18px;
  padding: 0.5rem 0.9rem;
  box-shadow: var(--shadow);
  transition: transform 0.18s ease, opacity 0.18s ease;
}

.bulk-bar.show {
  transform: translateX(-50%) translateY(0);
  opacity: 1;
  pointer-events: auto;
}

/* ---------- Theater Modal ---------- */

.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 70;
  background: rgba(0, 0, 0, 0.88);
  display: none;
  align-items: center;
  justify-content: center;
  padding: 1.5rem;
}

.modal-backdrop.open {
  display: flex;
}

.modal-box {
  background: var(--surface-elevated);
  border-radius: var(--radius-lg);
  max-width: 480px;
  width: 100%;
  padding: 1rem;
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

.modal-box video {
  display: block;
  width: auto;
  max-width: 100%;
  aspect-ratio: 9 / 16;
  max-height: 76vh;
  margin: 0 auto;
  object-fit: contain;
  border-radius: var(--radius-sm);
  background: #000;
}

/* ---------- Toasts ---------- */

#toast-root {
  position: fixed;
  right: 1.25rem;
  bottom: 5.5rem;
  max-width: min(92vw, 420px);
  z-index: 90;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  pointer-events: none;
}

.toast {
  overflow-wrap: anywhere;
  pointer-events: auto;
  background: var(--surface-elevated);
  border: 1px solid var(--border-strong);
  border-left: 3px solid var(--accent);
  color: var(--text);
  border-radius: 8px;
  padding: 0.65rem 0.95rem;
  font-size: 0.83rem;
  box-shadow: var(--shadow);
}

.toast.ok { border-left-color: var(--ok); }
.toast.bad { border-left-color: var(--danger); }

/* ---------- Responsive ---------- */

@media (max-width: 1280px) {
  :root { --sidebar-w: 196px; --header-h: 150px; }
  header { padding-inline: 1.1rem; }
  main { padding-inline: 1.1rem; }
  .topbar { grid-template-columns: minmax(64px, auto) minmax(160px, 1fr); }
  .toolbar { grid-column: 1 / -1; justify-content: flex-start; }
  .meta-right { flex-basis: 100%; justify-content: flex-start; }
  #jobs { text-align: left; max-width: 100%; }
}
@media (max-width: 900px) {
  :root { --sidebar-w: 0px; --header-h: 190px; }
  .app-shell {
    grid-template-columns: 1fr;
  }
  .sidebar {
    position: relative;
    height: auto;
    flex-direction: row;
    flex-wrap: wrap;
    border-right: none;
    border-bottom: 1px solid var(--border);
    padding: 0.6rem 1rem;
  }
  .nav-group {
    flex-direction: row;
    flex-wrap: wrap;
  }
  .nav-item {
    width: auto;
    padding: 0.45rem 0.65rem;
  }
  .sidebar-spacer,
  .sidebar-status {
    display: none;
  }
  .topbar {
    grid-template-columns: 1fr;
  }
  .toolbar { grid-column: auto; }
  .bulk-bar { left: 50%; max-width: calc(100vw - 1.5rem); bottom: 0.75rem; }
  #toast-root { right: 0.75rem; bottom: 6.5rem; }
  .kpi-grid { grid-template-columns: repeat(auto-fit, minmax(132px, 1fr)); }
  .grid { gap: 1.2rem 0.85rem; }
  body.list-view .card-face { grid-template-columns: 88px minmax(0, 1fr); }
}
@media (max-width: 560px) {
  header { padding-inline: 0.8rem; }
  main { padding-inline: 0.8rem; }
  .stage-btn { padding-inline: 0.6rem; }
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .card-face-actions .primary { flex-basis: 100%; }
}
/* ---------- Drawer, progress, timeline, forms, activity ---------- */
.detail-extra { display: none; }
.card-drawer .detail-extra { display: block; margin: 0.6rem 0; }
.progress {
  height: 6px; border-radius: 999px; overflow: hidden;
  background: var(--panel-inset); border: 1px solid var(--border);
  margin: 0.45rem 0;
}
.progress > span {
  display: block; height: 100%; background: var(--accent);
  transition: width 0.4s ease;
}
.timeline {
  display: flex; gap: 0; list-style: none; margin: 0.4rem 0 0.8rem;
  padding: 0; flex-wrap: wrap;
}
.timeline li {
  display: flex; align-items: center; gap: 0.35rem;
  font-size: 0.75rem; color: var(--muted); padding-right: 0.9rem;
  position: relative;
}
.timeline .tl-dot {
  width: 9px; height: 9px; border-radius: 50%;
  border: 2px solid var(--border-strong); background: var(--panel-inset);
}
.timeline li.done { color: var(--text); }
.timeline li.done .tl-dot { background: var(--ok); border-color: var(--ok); }
.path-row {
  display: flex; align-items: center; gap: 0.5rem; padding: 0.3rem 0;
  border-bottom: 1px solid var(--border); font-size: 0.78rem;
}
.path-row code {
  flex: 1; overflow-wrap: anywhere; font-family: var(--mono);
  font-size: 0.72rem; color: var(--text-soft);
}
.form-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 0.8rem; margin-bottom: 0.8rem;
}
.mutation-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 0.45rem; margin: 0.8rem 0;
}
.mutation-pick {
  align-items: flex-start; background: var(--panel-inset);
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  padding: 0.5rem 0.65rem;
}
.create-form-grid {
  display: grid;
  grid-template-columns: 170px 190px minmax(240px, 1fr);
  gap: 14px; align-items: end; margin-bottom: 22px;
}
.create-form-grid .field { display: grid; gap: 7px; margin: 0; }
.create-form-grid input, .create-form-grid select { height: 42px; margin: 0; }
#view-create h3 { margin: 20px 0 4px; font-size: 15px; }
#view-create .asset-intro { margin: 0 0 12px; }
.asset-toolbar {
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px;
  margin: 0 0 14px;
}
.asset-search { flex: 1 1 260px; max-width: 420px; height: 38px; }
.asset-filter { display: inline-flex; padding: 3px; gap: 2px;
  background: var(--surface-inset); border: 1px solid var(--border);
  border-radius: 999px; }
.asset-filter button { border: 0; background: transparent; color: var(--muted);
  padding: 6px 13px; border-radius: 999px; cursor: pointer; font: inherit;
  font-size: 13px; }
.asset-filter button.active { background: var(--surface-elevated);
  color: var(--text); box-shadow: inset 0 0 0 1px var(--border-strong); }
.asset-count { margin-left: auto; color: var(--muted); font-size: 12px; }
.asset-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(252px, 100%), 1fr));
  align-items: stretch; gap: 12px; margin: 0 0 18px;
}
.asset-choice {
  position: relative; display: flex; flex-direction: column;
  height: 238px; padding: 10px; overflow: hidden;
  border: 1px solid var(--border); border-radius: 14px;
  background: var(--surface-inset); min-width: 0; cursor: pointer;
  transition: border-color .14s ease, box-shadow .14s ease, background .14s ease;
}
.asset-choice:hover { border-color: var(--border-strong);
  background: var(--surface-hover); }
.asset-choice:has(input:checked) {
  border-color: var(--accent); background: var(--accent-soft);
  box-shadow: 0 0 0 1px var(--accent), 0 8px 24px rgba(0,0,0,.28);
}
.asset-choice-main {
  display: grid; grid-template-columns: 96px minmax(0, 1fr);
  gap: 12px; align-items: start; flex: 1; min-height: 0; cursor: pointer;
}
.asset-choice-main > input {
  position: absolute; opacity: 0; pointer-events: none;
}
.asset-thumb { position: relative; display: block; width: 96px;
  aspect-ratio: 9 / 16; max-height: 171px; overflow: hidden;
  border-radius: 9px; background: #080b0f; }
.asset-thumb img { width: 100%; height: 100%; display: block;
  object-fit: contain; object-position: center; }
.asset-selected-check {
  position: absolute; top: 6px; left: 6px; width: 22px; height: 22px;
  display: grid; place-items: center; border-radius: 50%;
  background: var(--accent); color: #fff; font-size: 13px; font-weight: 700;
  opacity: 0; transform: scale(.7); transition: .14s ease;
}
.asset-choice:has(input:checked) .asset-selected-check {
  opacity: 1; transform: scale(1);
}
.asset-copy { display: flex; flex-direction: column; min-width: 0;
  padding-right: 30px; }
.asset-copy strong { display: block; font-size: 14px; line-height: 1.25;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.asset-desc { display: -webkit-box; -webkit-line-clamp: 3;
  -webkit-box-orient: vertical; overflow: hidden; color: var(--muted);
  font-size: 12px; line-height: 1.4; margin-top: 6px; }
.asset-chips { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 10px; }
.asset-chip { padding: 3px 8px; border-radius: 999px; font-size: 11px;
  line-height: 1.3; color: var(--text-soft); background: var(--surface);
  border: 1px solid var(--border); white-space: nowrap;
  max-width: 100%; overflow: hidden; text-overflow: ellipsis; }
.asset-chip.mechanic { color: var(--accent); border-color: var(--accent-border);
  background: var(--accent-soft); }
.asset-foot { display: flex; align-items: center; gap: 8px;
  margin-top: 9px; padding-top: 9px; border-top: 1px solid var(--border);
  color: var(--muted); font-size: 11.5px; min-height: 29px; }
.asset-foot .asset-use { white-space: nowrap; }
.asset-foot .asset-kind { text-transform: capitalize; }
.asset-reference { margin-left: auto; white-space: nowrap; font-size: 12px; }
.asset-choice .asset-delete {
  position: absolute; top: 8px; right: 8px; z-index: 2;
  width: 30px; height: 30px; padding: 0; display: grid; place-items: center;
  border-radius: 8px; border: 1px solid var(--border);
  background: var(--surface); color: var(--muted); cursor: pointer;
}
.asset-choice .asset-delete svg { width: 16px; height: 16px; }
.asset-choice .asset-delete:not([disabled]):hover {
  color: var(--danger); background: var(--danger-soft);
  border-color: var(--danger-border);
}
.asset-choice .asset-duplicate {
  position: absolute; top: 8px; right: 44px; z-index: 2;
  width: 30px; height: 30px; padding: 0; display: grid; place-items: center;
  border-radius: 8px; border: 1px solid var(--border);
  background: var(--surface); color: var(--muted); cursor: pointer;
  font-size: 16px;
}
.asset-choice .asset-duplicate:hover { color: var(--accent);
  border-color: var(--accent-border); background: var(--accent-soft); }
.asset-add-panel { display: grid; grid-template-columns: 1fr 1fr;
  gap: 12px; margin: 0 0 14px; }
.asset-add-box { display: grid; gap: 8px; padding: 12px;
  border: 1px dashed var(--border-strong); border-radius: 12px;
  background: var(--surface-inset); }
.asset-add-box input, .asset-add-box select { height: 38px; }
@media (max-width: 900px) { .asset-add-panel { grid-template-columns: 1fr; } }
.asset-choice .asset-delete.confirming {
  width: auto; height: 30px; padding: 0 9px; background: var(--danger);
  border-color: var(--danger); color: #fff; font-size: 11px; font-weight: 600;
}
.asset-empty { grid-column: 1 / -1; padding: 28px; text-align: center;
  color: var(--muted); border: 1px dashed var(--border-strong);
  border-radius: 12px; }
@media (max-width: 900px) {
  .create-form-grid { grid-template-columns: 1fr 1fr; }
  .create-form-grid .field:last-child { grid-column: 1 / -1; }
}
@media (max-width: 560px) {
  .create-form-grid { grid-template-columns: 1fr; }
  .asset-count { margin-left: 0; }
}
#view-create .pick {
  display: flex; align-items: flex-start; gap: 0.55rem;
  margin: 0.65rem 0; line-height: 1.45;
}
#view-create .pick input[type="checkbox"] { flex: 0 0 auto; margin-top: 2px; }
#view-create .pick .muted { display: block; margin-top: 2px; }
#create-preview { display: block; clear: both; margin: 14px 0 12px;
  line-height: 1.5; }
.activity-row {
  display: flex; flex-wrap: wrap; gap: 0.55rem; align-items: center;
  padding: 0.5rem 0; border-bottom: 1px solid var(--border);
  font-size: 0.83rem;
}
.activity-when { margin-left: auto; font-family: var(--mono); font-size: 0.72rem; }
.shortcuts-box { max-width: 440px; }

"""

DASHBOARD_JS = r"""// ---------- Toasts & API helpers ----------

function toast(msg, kind = 'info') {
  const root = document.getElementById('toast-root');
  if (!root) return;
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transition = 'opacity 0.2s ease';
    setTimeout(() => el.remove(), 220);
  }, 3000);
}

async function post(path, payload, statusEl, opts) {
  if (statusEl) statusEl.textContent = 'working…';
  try {
    const res = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || res.status);
    if (statusEl) statusEl.textContent = 'saved';
    if (!(opts && opts.quiet)) toast('Saved', 'ok');
    return data;
  } catch (err) {
    if (statusEl) statusEl.textContent = 'error: ' + err.message;
    toast('Error: ' + err.message, 'bad');
  }
}

// ---------- Drawer open/close ----------

let openCard = null;

function openDrawer(card, initialTab) {
  if (openCard && openCard !== card) {
    openCard.classList.remove('is-open');
  }
  openCard = card;
  card.classList.add('is-open');
  document.body.classList.add('drawer-open');
  if (initialTab) {
    card.querySelectorAll('.card-tab').forEach(t =>
      t.classList.toggle('active', t.dataset.tab === initialTab));
    card.querySelectorAll('.tab-pane').forEach(p =>
      p.classList.toggle('active', p.dataset.pane === initialTab));
  }
}

function closeDrawer() {
  if (openCard) {
    openCard.classList.remove('is-open');
    openCard = null;
  }
  document.body.classList.remove('drawer-open');
}

const drawerBackdrop = document.getElementById('drawer-backdrop');
if (drawerBackdrop) drawerBackdrop.addEventListener('click', closeDrawer);

// ---------- Theme toggle ----------

const THEME_KEY = 'tbl_studio_theme';
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
}
applyTheme(localStorage.getItem(THEME_KEY) || 'dark');
const themeBtn = document.getElementById('theme-toggle');
if (themeBtn) {
  themeBtn.addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    localStorage.setItem(THEME_KEY, next);
    applyTheme(next);
  });
}

// ---------- Grid / List view toggle ----------

const VIEW_MODE_KEY = 'tbl_studio_layout';
function applyLayout(mode) {
  document.body.classList.toggle('list-view', mode === 'list');
  const toggleBtn = document.getElementById('layout-toggle');
  if (toggleBtn) toggleBtn.dataset.nextLayout = mode === 'list' ? 'grid' : 'list';
}
applyLayout(localStorage.getItem(VIEW_MODE_KEY) || 'grid');
const layoutBtn = document.getElementById('layout-toggle');
if (layoutBtn) {
  layoutBtn.addEventListener('click', () => {
    const next = document.body.classList.contains('list-view') ? 'grid' : 'list';
    localStorage.setItem(VIEW_MODE_KEY, next);
    applyLayout(next);
    toast(next === 'list' ? 'List view' : 'Grid view', 'info');
  });
}

// ---------- Sidebar Navigation ----------

function switchView(viewName) {
  closeDrawer();
  document.body.dataset.view = viewName;
  document.querySelectorAll('.nav-item[data-view]').forEach(b =>
    b.classList.toggle('active', b.dataset.view === viewName));
  document.querySelectorAll('.view-panel').forEach(p =>
    p.classList.toggle('active', p.id === 'view-' + viewName));
  const titleMap = {
    pipeline: 'Home',
    jobs: 'Jobs',
    captions: 'Caption Bank',
    music: 'Music',
    memes: 'Meme Images',
    create: 'Create JSONs',
    activity: 'Activity',
    settings: 'Settings',
    system: 'System'
  };
  const heading = document.getElementById('view-heading');
  if (heading && titleMap[viewName]) heading.textContent = titleMap[viewName];
  const stageNav = document.getElementById('stage-nav-wrap');
  if (stageNav) stageNav.style.display = viewName === 'pipeline' ? '' : 'none';
  if (viewName === 'captions') loadCaptionBank();
  if (viewName === 'music') loadMusic();
  if (viewName === 'system') loadSystemInfo();
  if (viewName === 'jobs') renderJobsView(window._lastJobs || []);
  if (viewName === 'activity') loadActivity();
}

document.querySelectorAll('.nav-item[data-view]').forEach(btn =>
  btn.addEventListener('click', () => switchView(btn.dataset.view)));

// ---------- Job polling & Jobs View ----------

function escapeHtml(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function renderJobsView(jobs, pools) {
  pools = pools || window._lastPools || {};
  const host = document.getElementById('jobs-list');
  const badge = document.getElementById('nav-jobs-count');
  const activeCount = jobs.filter(j => ['queued', 'running'].includes(j.status)).length;
  if (badge) badge.textContent = activeCount ? String(activeCount) : (jobs.length ? String(jobs.length) : '');
  if (!host) return;
  if (!jobs.length) {
    host.innerHTML = '<p class="muted">No background jobs yet.</p>';
    return;
  }
  const poolLine = ['render', 'upload', 'other'].filter(c => pools[c])
    .map(c => c + ' ' + pools[c].running + '/' + pools[c].limit +
      ' running' + (pools[c].queued ? ' · ' + pools[c].queued + ' queued' : ''))
    .join(' &nbsp;|&nbsp; ');
  const diskWarn = pools.disk_warning
    ? '<p class="muted">Warning: less than 5 GB disk free.</p>' : '';
  host.innerHTML = (poolLine
    ? '<p class="muted">Pools: ' + poolLine +
      ' (uploads always one by one)</p>' + diskWarn : '') + jobs.map(j => {
    const cls = j.status === 'done' ? 'ok' : j.status === 'failed' ? 'bad' : j.status === 'running' ? 'stage' : 'warn';
    const cancel = ['queued', 'running'].includes(j.status)
      ? `<button class="sm reject" data-cancel-view="${escapeHtml(j.id)}">Cancel</button>` : '';
    return `<div class="job-row">
      <div class="job-row-head">
        <div><strong>${escapeHtml(j.action)}</strong> · ${escapeHtml(j.name)} <span class="muted">(${escapeHtml(j.id)}${j.category ? ' · ' + escapeHtml(j.category) + ' pool' : ''}${j.depends_on ? ' · waits for ' + escapeHtml(j.depends_on) : ''})</span></div>
        <div class="actions"><span class="chip ${cls}">${escapeHtml(j.status)}</span>${cancel}</div>
      </div>
      <div class="progress" role="progressbar" aria-valuenow="${j.progress || 0}"><span style="width:${j.progress || 0}%"></span></div>
      ${j.log ? `<pre>${escapeHtml(j.log.slice(-3000))}</pre>` : ''}
    </div>`;
  }).join('');
  host.querySelectorAll('[data-cancel-view]').forEach(btn =>
    btn.addEventListener('click', async () => {
      if (await post('/api/job/cancel', {id: btn.dataset.cancelView})) pollJobs();
    }));
}

async function pollJobs() {
  try {
    const res = await fetch('/api/jobs');
    const data = await res.json();
    const jobs = data.jobs || [];
    window._lastJobs = jobs;
    window._lastPools = data.pools || {};
    const active = jobs.filter(j => ['queued', 'running'].includes(j.status));
    const jobsEl = document.getElementById('jobs');
    const dotEl = document.getElementById('sidebar-job-dot');
    const labelEl = document.getElementById('sidebar-job-label');
    if (!jobs.length) {
      jobsEl.textContent = 'Jobs: idle';
      if (dotEl) dotEl.className = 'dot ok';
      if (labelEl) labelEl.textContent = 'Idle';
    } else if (active.length) {
      jobsEl.textContent = 'Jobs: ' + active
        .map(j => j.action + ' ' + j.name + ': ' + j.status).join(' · ');
      if (dotEl) dotEl.className = 'dot pulse';
      const running = active.filter(j => j.status === 'running').length;
      if (labelEl) labelEl.textContent = running + ' running' +
        (active.length > running ? ' · ' + (active.length - running) + ' queued' : '');
    } else {
      const last = jobs[0];
      jobsEl.textContent = 'Jobs: idle · last ' + last.action + ' ' +
        last.name + ': ' + last.status +
        (last.status === 'failed' ? '\n' + (last.log || '').slice(-400) : '');
      if (dotEl) dotEl.className = last.status === 'failed' ? 'dot bad' : 'dot ok';
      if (labelEl) labelEl.textContent = last.status;
    }
    renderJobsView(jobs, window._lastPools);
    // Refresh sections as EACH job completes (parallel renders
    // finish at different times), not only when all are done.
    // Skip reload while typing in a field/drawer edit.
    const finished = jobs.filter(j =>
      ['done', 'failed', 'cancelled'].includes(j.status)).length;
    const typing = /INPUT|TEXTAREA|SELECT/.test(
      (document.activeElement || {}).tagName || '');
    if (window._finishedJobs !== undefined &&
        finished > window._finishedJobs && !typing) {
      window._finishedJobs = finished;
      location.reload();
      return;
    }
    window._finishedJobs = finished;
  } catch (e) {}
}

document.addEventListener('error', (e) => {
  const el = e.target;
  if (el && el.tagName === 'VIDEO' && el.closest('.media-wrap')) {
    const wrap = el.closest('.media-wrap');
    el.remove();
    const ph = document.createElement('div');
    ph.className = 'placeholder';
    ph.innerHTML = '<strong>Video unavailable</strong>' +
      '<span class="muted">file missing or not playable; re-render to recreate it</span>';
    wrap.appendChild(ph);
  }
}, true);
setInterval(pollJobs, 2000);
pollJobs();

const clearJobsBtn = document.getElementById('clear-jobs');
if (clearJobsBtn) {
  clearJobsBtn.addEventListener('click', async () => {
    if (await post('/api/jobs/clear', {})) pollJobs();
  });
}

// ---------- Caption Bank View ----------

async function loadCaptionBank() {
  const readyHost = document.getElementById('caption-ready-list');
  const usedHost = document.getElementById('caption-used-list');
  if (!readyHost || !usedHost) return;
  try {
    const res = await fetch('/api/caption-bank');
    const data = await res.json();
    const ready = data.ready || [];
    const used = data.used || [];
    const rCount = document.getElementById('caption-ready-count');
    const uCount = document.getElementById('caption-used-count');
    if (rCount) rCount.textContent = String(ready.length);
    if (uCount) uCount.textContent = String(used.length);
    const navBadge = document.getElementById('nav-captions-count');
    if (navBadge) navBadge.textContent = String(ready.length);
    readyHost.innerHTML = ready.length ? ready.map(s =>
      `<div class="story-item"><span>${escapeHtml(s)}</span><button class="sm ghost" data-copy-story="${escapeHtml(s)}">Copy</button></div>`
    ).join('') : '<p class="muted">No ready stories.</p>';
    usedHost.innerHTML = used.length ? used.map(s =>
      `<div class="story-item used"><span>${escapeHtml(s)}</span></div>`
    ).join('') : '<p class="muted">None used yet.</p>';
    readyHost.querySelectorAll('[data-copy-story]').forEach(btn =>
      btn.addEventListener('click', () => {
        navigator.clipboard?.writeText(btn.dataset.copyStory);
        toast('Copied', 'ok');
      }));
  } catch (err) {
    readyHost.innerHTML = '<div class="error">Failed to load caption bank.</div>';
  }
}

const addStoryBtn = document.getElementById('add-story-btn');
if (addStoryBtn) {
  addStoryBtn.addEventListener('click', async () => {
    const input = document.getElementById('new-story-input');
    const status = document.getElementById('add-story-status');
    const text = (input.value || '').trim();
    if (!text) { status.textContent = 'Write a story first'; return; }
    if (await post('/api/caption-bank/add', {story: text}, status)) {
      input.value = '';
      loadCaptionBank();
    }
  });
}

// ---------- System View ----------

async function loadSystemInfo() {
  const host = document.getElementById('system-info-grid');
  const batchHost = document.getElementById('batch-table-body');
  if (!host) return;
  try {
    const res = await fetch('/api/system');
    const data = await res.json();
    const tiles = [
      {label: 'YouTube OAuth', value: data.youtube_ready ? 'Ready' : 'Missing token', cls: data.youtube_ready ? 'ok' : 'bad'},
      {label: 'Instagram OAuth', value: data.instagram_ready ? 'Ready' : 'Blocked (Meta OAuth)', cls: data.instagram_ready ? 'ok' : 'warn'},
      {label: 'Python', value: data.python_version || 'unknown'},
      {label: 'FFmpeg', value: data.ffmpeg_available ? 'Available' : 'Missing', cls: data.ffmpeg_available ? 'ok' : 'bad'},
      {label: 'Runs Disk', value: data.runs_size || '0 B'},
      {label: 'Outputs Disk', value: data.outputs_size || '0 B'},
      {label: 'Seed Video', value: (data.last_seed && data.last_seed.video_id) || 'Not set'},
      {label: 'Seed Path', value: (data.last_seed && data.last_seed.spec_path) || '—'}
    ];
    host.innerHTML = tiles.map(t =>
      `<div class="info-tile"><div class="info-tile-label">${escapeHtml(t.label)}</div><div class="info-tile-value" style="${t.cls === 'ok' ? 'color:var(--ok)' : t.cls === 'warn' ? 'color:var(--warn)' : t.cls === 'bad' ? 'color:var(--danger)' : ''}">${escapeHtml(t.value)}</div></div>`
    ).join('');
    if (batchHost) {
      const batches = data.batches || [];
      batchHost.innerHTML = batches.length ? batches.map(b =>
        `<tr><td><strong>${escapeHtml(b.date)}</strong></td><td>${escapeHtml(b.count)}</td><td>${escapeHtml(b.seed_video_id || '—')}</td><td>${escapeHtml(b.next_seed_video_id || '—')}</td><td>${escapeHtml(b.rendered)} / ${escapeHtml(b.count)}</td><td>${escapeHtml(b.uploaded_yt)} YT · ${escapeHtml(b.uploaded_ig)} IG</td></tr>`
      ).join('') : '<tr><td colspan="6" class="muted">No batches found.</td></tr>';
    }
  } catch (e) {
    host.innerHTML = '<div class="error">Failed to load system status.</div>';
  }
}

// ---------- Search, Filter, Sort ----------

let stageFilter = 'all';

function applyFilter() {
  const q = document.getElementById('search').value.toLowerCase();
  document.querySelectorAll('main section').forEach(sec => {
    let visible = 0;
    sec.querySelectorAll('.card').forEach(card => {
      const show = (stageFilter === 'all' || card.dataset.section === stageFilter) &&
        (!q || card.dataset.search.includes(q));
      card.style.display = show ? '' : 'none';
      if (show) visible++;
    });
    const sectionMatch = (stageFilter === 'all') || (sec.dataset.section === stageFilter);
    sec.style.display = (sectionMatch && (visible || !q)) ? '' : 'none';
  });
}

document.querySelectorAll('.stage-btn').forEach(btn =>
  btn.addEventListener('click', () => {
    stageFilter = btn.dataset.filterSection;
    document.querySelectorAll('.stage-btn').forEach(b =>
      b.classList.toggle('active', b === btn));
    switchView('pipeline');
    applyFilter();
  }));

const searchInput = document.getElementById('search');
searchInput.addEventListener('input', applyFilter);

document.addEventListener('keydown', e => {
  if (e.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
    e.preventDefault();
    searchInput.focus();
  }
  if (e.key === 'Escape') {
    closeDrawer();
    closeTheater();
  }
});

const sortSelect = document.getElementById('sort');
const stageRank = {};
['awaiting_render', 'awaiting_review', 'approved_upload', 'uploaded', 'rejected']
  .forEach((key, i) => { stageRank[key] = i; });
sortSelect.addEventListener('change', e => {
  const mode = e.target.value;
  document.querySelectorAll('main section .grid').forEach(grid => {
    const cards = Array.from(grid.querySelectorAll('.card'));
    cards.sort((a, b) => {
      if (mode === 'name') return a.dataset.name.localeCompare(b.dataset.name);
      if (mode === 'stage') {
        const ra = stageRank[a.dataset.section] ?? 99;
        const rb = stageRank[b.dataset.section] ?? 99;
        return ra - rb || a.dataset.name.localeCompare(b.dataset.name);
      }
      return b.dataset.name.localeCompare(a.dataset.name);
    });
    cards.forEach(c => grid.appendChild(c));
  });
});

// ---------- Theater Modal ----------

const modal = document.getElementById('theater-modal');
const modalVideo = document.getElementById('theater-video');
const modalTitle = document.getElementById('theater-title');
let theaterName = null;

function openTheater(name, src) {
  theaterName = name;
  modalTitle.textContent = name;
  modalVideo.src = src;
  modal.classList.add('open');
}

function closeTheater() {
  if (!modal) return;
  modal.classList.remove('open');
  modalVideo.pause();
  modalVideo.removeAttribute('src');
  theaterName = null;
}

if (modal) modal.addEventListener('click', e => { if (e.target === modal) closeTheater(); });
const closeTheaterBtn = document.getElementById('theater-close');
if (closeTheaterBtn) closeTheaterBtn.addEventListener('click', closeTheater);
const theaterApprove = document.getElementById('theater-approve');
if (theaterApprove) theaterApprove.addEventListener('click', async () => {
  if (!theaterName) return;
  if (await post('/api/decide', {names: [theaterName], decision: 'approved'})) {
    closeTheater(); setTimeout(() => location.reload(), 400);
  }
});
const theaterReject = document.getElementById('theater-reject');
if (theaterReject) theaterReject.addEventListener('click', async () => {
  if (!theaterName) return;
  if (await post('/api/decide', {names: [theaterName], decision: 'rejected'})) {
    closeTheater(); setTimeout(() => location.reload(), 400);
  }
});

// ---------- Floating Bulk Bar ----------

function updateBulkBar() {
  const checked = Array.from(document.querySelectorAll('.bulk:checked'));
  const bar = document.getElementById('bulk-bar');
  const countEl = document.getElementById('bulk-bar-count');
  if (!bar) return;
  bar.classList.toggle('show', checked.length > 0);
  if (countEl) countEl.textContent = checked.length + ' selected';
}

document.addEventListener('change', e => {
  if (e.target.classList.contains('bulk') || e.target.classList.contains('select-all')) {
    updateBulkBar();
  }
});

const bulkClear = document.getElementById('bulk-bar-clear');
if (bulkClear) {
  bulkClear.addEventListener('click', () => {
    document.querySelectorAll('.bulk, .select-all').forEach(cb => { cb.checked = false; });
    updateBulkBar();
  });
}

// ---------- Per-card wiring ----------

function uploadOptions(card) {
  const privacy = card.querySelector('.privacy');
  const kids = card.querySelector('.made-for-kids');
  const subs = card.querySelector('.notify-subscribers');
  return {
    privacy: privacy ? privacy.value : 'public',
    made_for_kids: !!(kids && kids.checked),
    notify_subscribers: !!(subs && subs.checked)
  };
}

document.querySelectorAll('.card').forEach(card => {
  const status = card.querySelector('.status');
  const name = card.dataset.name;

  // Open drawer triggers
  card.querySelectorAll('[data-open-drawer]').forEach(el =>
    el.addEventListener('click', () => openDrawer(card, el.dataset.openDrawer || null)));
  card.querySelectorAll('[data-close-drawer]').forEach(el =>
    el.addEventListener('click', closeDrawer));

  // Drawer tab switching
  card.querySelectorAll('.card-tab').forEach(tab => {
    tab.addEventListener('click', () => {
      const target = tab.dataset.tab;
      card.querySelectorAll('.card-tab').forEach(t => t.classList.toggle('active', t === tab));
      card.querySelectorAll('.tab-pane').forEach(p => p.classList.toggle('active', p.dataset.pane === target));
    });
  });

  // Live counters
  const titleInp = card.querySelector('.title');
  const titleCounter = card.querySelector('.title-counter');
  if (titleInp && titleCounter) {
    const syncCount = () => {
      const n = titleInp.value.length;
      titleCounter.textContent = n + '/100';
      titleCounter.classList.toggle('over', n > 100);
    };
    titleInp.addEventListener('input', syncCount);
    syncCount();
  }
  const capInp = card.querySelector('.caption');
  const capCounter = card.querySelector('.caption-counter');
  if (capInp && capCounter) {
    const syncCap = () => {
      const words = capInp.value.trim() ? capInp.value.trim().split(/\s+/).length : 0;
      capCounter.textContent = words + ' words';
    };
    capInp.addEventListener('input', syncCap);
    syncCap();
  }

  const decide = async decision => {
    const commentEl = card.querySelector('.comment');
    const comment = commentEl ? commentEl.value : '';
    if (decision === 'revise_requested' && !comment.trim()) {
      if (status) status.textContent = 'error: write a comment first';
      toast('Write a review comment first', 'bad');
      return;
    }
    if (await post('/api/decide', {names: [name], decision, comment}, status)) {
      setTimeout(() => location.reload(), 450);
    }
  };

  card.querySelectorAll('[data-act]').forEach(btn =>
    btn.addEventListener('click', () => decide(btn.dataset.act)));

  card.addEventListener('keydown', e => {
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
    if (e.key === 'a') decide('approved');
    if (e.key === 'r') decide('rejected');
  });

  card.querySelectorAll('[data-job]').forEach(btn =>
    btn.addEventListener('click', async () => {
      if (btn.dataset.job.startsWith('upload') &&
          !armConfirm(btn, 'upload ' + name + ' (approves it)')) return;
      if (await post('/api/job',
          {action: btn.dataset.job, names: [name], options: uploadOptions(card)}, status)) {
        toast('Queued ' + btn.dataset.job, 'ok');
        pollJobs();
      }
    }));

  const on = (sel, fn) => {
    const el = card.querySelector(sel);
    if (el) el.addEventListener('click', fn);
  };

  on('[data-theater]', () => {
    const vid = card.querySelector('video');
    if (vid) openTheater(name, vid.getAttribute('src'));
  });
  on('[data-copy-id]', () => {
    navigator.clipboard?.writeText(name);
    toast('Copied ID: ' + name, 'ok');
  });
  on('[data-save]', () => {
    post('/api/edit', {
      name: name,
      title: card.querySelector('.title').value,
      caption: card.querySelector('.caption').value}, status);
  });
  on('[data-next-story]', async () => {
    if (await post('/api/next-story', {name: name}, status))
      setTimeout(() => location.reload(), 450);
  });
  on('[data-hashtags-save]', async () => {
    if (await post('/api/hashtags',
        {name: name, hashtags: card.querySelector('.hashtags').value}, status))
      setTimeout(() => location.reload(), 450);
  });
  on('[data-params-save]', async () => {
    const params = {};
    card.querySelectorAll('.param').forEach(inp => {
      const v = inp.value;
      params[inp.dataset.param] = (inp.type === 'number') ? (v === '' ? null : Number(v)) : v;
    });
    if (await post('/api/params', {name: name, params}, status)) {
      if (status) status.textContent = 'parameters saved — render when ready';
      toast('Parameters saved', 'ok');
    }
  });
  on('[data-json-format]', () => {
    const area = card.querySelector('.raw-json');
    try { area.value = JSON.stringify(JSON.parse(area.value), null, 2); toast('Formatted', 'ok'); }
    catch (err) { toast('Invalid JSON: ' + err.message, 'bad'); }
  });
  on('[data-json-copy]', () => {
    const area = card.querySelector('.raw-json');
    if (area) { navigator.clipboard?.writeText(area.value); toast('Copied JSON', 'ok'); }
  });
  on('[data-raw-save]', async () => {
    if (await post('/api/raw-json',
        {name: name, text: card.querySelector('.raw-json').value}, status)) {
      if (status) status.textContent = 'JSON validated + saved';
      toast('JSON saved', 'ok');
    }
  });
  on('[data-duplicate]', async () => {
    if (await post('/api/duplicate', {name: name}, status))
      setTimeout(() => location.reload(), 450);
  });
  on('[data-next-variant]', async () => {
    const mutation = card.querySelector('.mutation-select').value;
    if (await post('/api/next-variant', {name: name, mutation: mutation}, status))
      setTimeout(() => location.reload(), 450);
  });
  on('[data-mark-seed]', () => {
    post('/api/mark-seed', {name: name}, status);
  });
  const musicPayload = enabled => ({
    name: name,
    enabled: enabled,
    sync_mode: (card.querySelector('.music-sync-mode') || {}).value,
    pulse_strength: Number((card.querySelector('.music-pulse') || {}).value),
    song_volume: Number((card.querySelector('.music-song-vol') || {}).value),
    click_volume: Number((card.querySelector('.music-click-vol') || {}).value),
    start_offset_s: Number((card.querySelector('.music-offset') || {}).value),
    rotations_per_beat: Number((card.querySelector('.music-rot') || {}).value),
    drop_mode: !!(card.querySelector('.music-drop-mode') || {}).checked,
    volume_envelope: !!(card.querySelector('.music-volume-envelope') || {}).checked,
    calm_volume_factor: Number((card.querySelector('.music-calm-vol') || {}).value) / 100,
    chaos_volume_factor: Number((card.querySelector('.music-chaos-vol') || {}).value) / 100,
    calm_multiplier: Number((card.querySelector('.music-calm') || {}).value),
    chaos_multiplier: Number((card.querySelector('.music-chaos') || {}).value),
    drop_target_min_s: Number((card.querySelector('.music-drop-min') || {}).value),
    drop_target_max_s: Number((card.querySelector('.music-drop-max') || {}).value),
    drop_behaviour: (card.querySelector('.music-drop-behaviour') || {}).value,
    buildup_s: Number((card.querySelector('.music-buildup') || {}).value),
    pre_drop_volume_factor: Number((card.querySelector('.music-pre-drop-vol') || {}).value) / 100,
    speed_ramp_s: Number((card.querySelector('.music-speed-ramp') || {}).value),
    pre_drop_pulse_factor: Number((card.querySelector('.music-pre-drop-pulse') || {}).value) / 100,
  });
  on('[data-music-reroll]', async () => {
    if (await post('/api/music/reroll', {name: name}, status)) {
      toast('Song re-rolled — re-render before uploading', 'ok');
      setTimeout(() => location.reload(), 500);
    }
  });
  on('[data-music-reroll-segment]', async () => {
    if (await post('/api/music/reroll-segment', {name: name}, status)) {
      toast('Segment re-rolled — re-render before uploading', 'ok');
      setTimeout(() => location.reload(), 500);
    }
  });
  on('[data-music-toggle]', async () => {
    const btn = card.querySelector('[data-music-toggle]');
    const turnOn = btn.textContent.includes('Turn music on');
    if (await post('/api/music/toggle', musicPayload(turnOn), status)) {
      toast(turnOn ? 'Music on' : 'Music off, song released', 'ok');
      setTimeout(() => location.reload(), 500);
    }
  });
  on('[data-music-save]', async () => {
    const btn = card.querySelector('[data-music-toggle]');
    const isOn = btn && btn.textContent.includes('Turn music off');
    if (await post('/api/music/toggle', musicPayload(isOn), status)) {
      toast('Music settings saved — re-render before uploading', 'ok');
    }
  });
  card.querySelectorAll('[data-cancel-job]').forEach(btn =>
    btn.addEventListener('click', async () => {
      if (await post('/api/job/cancel', {id: btn.dataset.cancelJob}, status)) pollJobs();
    }));
  const delBtn = card.querySelector('[data-delete]');
  if (delBtn) {
    delBtn.addEventListener('click', async () => {
      const specToo = card.querySelector('.delete-spec').checked;
      if (!armConfirm(btn, 'delete ' + name + ' permanently' +
          (specToo ? ' incl. spec JSON' : ' (spec kept)'))) return;
      if (await post('/api/delete', {names: [name], delete_spec: specToo}, status))
        setTimeout(() => location.reload(), 450);
    });
  }
});

// ---------- Bulk actions ----------
// Event delegation (not per-button binding at load) so buttons keep
// working after any DOM refresh. No native confirm(): dialogs can be
// suppressed by the browser/automation and silently return false,
// which made every bulk button look inert (2026-12-23) while
// per-card Render (no confirm) worked. Render/approve/reject run
// immediately; upload/cleanup/delete arm on first click and run on
// a second click within 6s.

function selectedNames(section) {
  let root = section;
  if (typeof section === 'string') {
    root = document.querySelector(
      'section[data-section="' + section + '"]');
  }
  if (!root) return [];
  return Array.from(root.querySelectorAll('.bulk:checked'))
    .map(box => box.value);
}

function bulkStatus() {
  return document.getElementById('bulk-status');
}

function armConfirm(btn, label) {
  const now = Date.now();
  if (btn.dataset.armedUntil && Number(btn.dataset.armedUntil) > now) {
    btn.dataset.armedUntil = '';
    if (btn.dataset.origLabel) btn.textContent = btn.dataset.origLabel;
    return true;
  }
  btn.dataset.origLabel = btn.dataset.origLabel || btn.textContent;
  btn.dataset.armedUntil = String(now + 6000);
  btn.textContent = 'Click again to ' + label;
  toast('Click again to ' + label, 'info');
  setTimeout(() => {
    if (btn.dataset.armedUntil &&
        Number(btn.dataset.armedUntil) <= Date.now()) {
      btn.dataset.armedUntil = '';
      if (btn.dataset.origLabel) btn.textContent = btn.dataset.origLabel;
    }
  }, 6100);
  return false;
}

async function bulkJob(btn, action, names) {
  const status = bulkStatus();
  names = Array.from(new Set(names));
  if (!names.length) {
    if (status) status.textContent = 'select videos first';
    toast('Select videos first', 'bad');
    return;
  }
  const needsArm = action.startsWith('upload') || action === 'cleanup';
  if (needsArm && !armConfirm(btn, btn.dataset.origLabel ||
      btn.textContent.trim().toLowerCase() + ' (' + names.length + ')')) {
    return;
  }
  try {
    const data = await post('/api/job', {action, names}, status,
                            {quiet: true});
    if (!data) return;  // post() already toasted the error
    const jobs = data.jobs || [];
    const deduped = jobs.filter(j => j.deduped).length;
    const fresh = jobs.length - deduped;
    let msg = 'Queued ' + fresh + ' ' + action + ' job' +
      (fresh === 1 ? '' : 's');
    if (deduped) msg += ' (' + deduped + ' already queued)';
    if (status) status.textContent = msg;
    toast(msg, 'ok');
    (data.errors || []).forEach(e =>
      toast('Skipped ' + e.name + ': ' + e.error, 'bad'));
    pollJobs();
  } catch (err) {
    toast('Bulk ' + action + ' failed: ' + err.message, 'bad');
  }
}

async function bulkDecide(btn, decision, names) {
  const status = bulkStatus();
  names = Array.from(new Set(names));
  if (!names.length) {
    if (status) status.textContent = 'select videos first';
    toast('Select videos first', 'bad');
    return;
  }
  try {
    const data = await post('/api/decide', {names, decision}, status,
                            {quiet: true});
    if (!data) return;
    toast(decision + ' ' + names.length + ' video' +
          (names.length === 1 ? '' : 's'), 'ok');
    setTimeout(() => location.reload(), 450);
  } catch (err) {
    toast('Bulk ' + decision + ' failed: ' + err.message, 'bad');
  }
}

async function bulkDelete(btn, names) {
  const status = bulkStatus();
  names = Array.from(new Set(names));
  if (!names.length) {
    if (status) status.textContent = 'select videos first';
    toast('Select videos first', 'bad');
    return;
  }
  if (!armConfirm(btn, 'delete ' + names.length + ' selected')) return;
  const data = await post('/api/delete',
    {names, delete_spec: false}, status, {quiet: true});
  if (data) {
    toast('Deleted ' + names.length, 'ok');
    setTimeout(() => location.reload(), 450);
  }
}

document.addEventListener('click', e => {
  const btn = e.target.closest(
    '[data-bulk-job],[data-bulk-job-selected],[data-bulk-decide],' +
    '[data-global-bulk-job],[data-global-bulk-decide],' +
    '#delete-rejected,#delete-rejected-section');
  if (!btn) return;
  e.preventDefault();
  const section = btn.closest('section');
  try {
    if (btn.dataset.bulkJob) {
      const names = section
        ? Array.from(section.querySelectorAll('.card'))
            .filter(c => c.style.display !== 'none')
            .map(c => c.dataset.name)
        : [];
      bulkJob(btn, btn.dataset.bulkJob, names);
    } else if (btn.dataset.bulkJobSelected) {
      bulkJob(btn, btn.dataset.bulkJobSelected, selectedNames(section));
    } else if (btn.dataset.bulkDecide) {
      bulkDecide(btn, btn.dataset.bulkDecide, selectedNames(section));
    } else if (btn.dataset.globalBulkJob) {
      bulkJob(btn, btn.dataset.globalBulkJob,
              Array.from(document.querySelectorAll('.bulk:checked'))
                .map(b => b.value));
    } else if (btn.dataset.globalBulkDecide) {
      bulkDecide(btn, btn.dataset.globalBulkDecide,
                 Array.from(document.querySelectorAll('.bulk:checked'))
                   .map(b => b.value));
    } else if (btn.id === 'delete-rejected') {
      bulkDelete(btn, Array.from(
        document.querySelectorAll('.card[data-section="rejected"]'))
        .map(c => c.dataset.name));
    } else if (btn.id === 'delete-rejected-section') {
      bulkDelete(btn, selectedNames(section || 'rejected'));
    }
  } catch (err) {
    toast('Bulk action failed: ' + err.message, 'bad');
  }
});

const syncBtn = document.getElementById('sync');
if (syncBtn) {
  syncBtn.addEventListener('click', async () => {
    if (await post('/api/sync', {}, bulkStatus())) location.reload();
  });
}

document.querySelectorAll('.select-all').forEach(box => {
  box.addEventListener('change', () => {
    const sec = box.closest('section');
    if (!sec) return;
    sec.querySelectorAll('.bulk').forEach(cb => { cb.checked = box.checked; });
    updateBulkBar();
  });
});

document.querySelectorAll('[data-copy-text]').forEach(btn =>
  btn.addEventListener('click', () => {
    navigator.clipboard?.writeText(btn.dataset.copyText);
    toast('Copied', 'ok');
  }));

// ---------- Stat cards ----------
document.querySelectorAll('[data-kpi-filter]').forEach(card =>
  card.addEventListener('click', () => {
    const target = card.dataset.kpiFilter;
    if (target === 'captions') { switchView('captions'); return; }
    if (target === 'jobs') { switchView('jobs'); return; }
    if (target === 'settings') { switchView('settings'); return; }
    if (target === 'music') { switchView('music'); return; }
    stageFilter = target;
    document.querySelectorAll('.stage-btn').forEach(b =>
      b.classList.toggle('active', b.dataset.filterSection === target));
    switchView('pipeline');
    applyFilter();
  }));

// ---------- Shortcuts help ----------
const shortcutsModal = document.getElementById('shortcuts-modal');
function toggleShortcuts(show) {
  if (shortcutsModal) shortcutsModal.classList.toggle('open', show);
}
const shortcutsBtn = document.getElementById('shortcuts-btn');
if (shortcutsBtn) shortcutsBtn.addEventListener('click', () => toggleShortcuts(true));
const shortcutsClose = document.getElementById('shortcuts-close');
if (shortcutsClose) shortcutsClose.addEventListener('click', () => toggleShortcuts(false));
if (shortcutsModal) shortcutsModal.addEventListener('click', e => {
  if (e.target === shortcutsModal) toggleShortcuts(false);
});
document.addEventListener('keydown', e => {
  const tag = document.activeElement && document.activeElement.tagName;
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) return;
  if (e.key === '?') { e.preventDefault(); toggleShortcuts(true); }
  if (e.key === 'Escape') { toggleShortcuts(false); }
  if (e.key === 'd') {
    const card = document.activeElement.closest
      ? document.activeElement.closest('.card') : null;
    if (card) openDrawer(card, 'details');
  }
  if (e.key === 'g') {
    const next = document.body.classList.contains('list-view') ? 'grid' : 'list';
    localStorage.setItem(VIEW_MODE_KEY, next);
    applyLayout(next);
  }
  const stages = ['awaiting_render', 'awaiting_review', 'approved_upload',
                  'uploaded', 'rejected'];
  const n = parseInt(e.key, 10);
  if (n >= 1 && n <= 5) {
    stageFilter = stages[n - 1];
    document.querySelectorAll('.stage-btn').forEach(b =>
      b.classList.toggle('active', b.dataset.filterSection === stageFilter));
    switchView('pipeline');
    applyFilter();
  }
});

// ---------- Create JSONs ----------
// Count is always the total. Selected mutations are a pool cycled in
// order; none selected = full catalog. Combine applies all selected
// mutations to each JSON.
const createDate = document.getElementById('create-date');
if (createDate && !createDate.value) {
  createDate.value = new Date().toISOString().slice(0, 10);
}
function createSelection() {
  const boxes = Array.from(document.querySelectorAll(
    '.mutation-pick:not([hidden]) .create-mutation'));
  return {
    catalog: boxes.map(c => c.value),
    selected: boxes.filter(c => c.checked).map(c => c.value),
    count: parseInt(document.getElementById('create-count').value, 10),
    combine: document.getElementById('create-combine').checked,
    asset: (document.querySelector('.create-asset:checked') || {}).value || '',
  };
}
function filterCreateMutations() {
  const asset = (document.querySelector('.create-asset:checked') || {}).value || '';
  document.querySelectorAll('.mutation-pick').forEach(row => {
    const compatible = (row.dataset.assets || '').split(',').includes(asset);
    row.hidden = !compatible;
    const box = row.querySelector('.create-mutation');
    if (!compatible && box) box.checked = false;
  });
  updateCreatePreview();
}
function createPreviewText(sel) {
  if (!sel.count || sel.count < 1 || sel.count > 50) {
    return 'Enter how many JSONs to create (1-50).';
  }
  const pool = sel.selected.length ? sel.selected : sel.catalog;
  if (!pool.length) return 'No mutation catalog available yet.';
  if (sel.combine && !sel.selected.length) {
    return 'Select at least one mutation to combine, or turn combine off.';
  }
  const noun = sel.count === 1 ? 'JSON' : 'JSONs';
  if (sel.combine) {
    return 'Will create ' + sel.count + ' ' + noun + ': each combines ' +
      sel.selected.join(' + ') +
      (sel.count > 1 ? ' (later ones cycle-scaled)' : '') + '.';
  }
  const sequence = [];
  for (let i = 0; i < sel.count; i++) sequence.push(pool[i % pool.length]);
  const cycles = Math.ceil(sel.count / pool.length);
  let text = 'Will create ' + sel.count + ' ' + noun + ': ' +
    sequence.join(', ');
  if (cycles > 1) {
    text += ' (' + pool.join(', ') + ' x' + cycles + ' cycles, ' +
      'repeats cycle-scaled)';
  }
  if (!sel.selected.length) text += ' (full catalog pool)';
  return text + '.';
}
function updateCreatePreview() {
  const el = document.getElementById('create-preview');
  if (el) el.textContent = createPreviewText(createSelection());
}
['create-count', 'create-combine'].forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener('input', updateCreatePreview);
  if (el) el.addEventListener('change', updateCreatePreview);
});
document.querySelectorAll('.create-mutation').forEach(box =>
  box.addEventListener('change', updateCreatePreview));
document.querySelectorAll('.create-asset').forEach(box =>
  box.addEventListener('change', filterCreateMutations));
filterCreateMutations();
updateCreatePreview();


// Asset picker: click anywhere on card selects; search + kind filter.
document.querySelectorAll('[data-asset-card]').forEach(card =>
  card.addEventListener('click', e => {
    if (e.target.closest('button, a')) return;
    const radio = card.querySelector('.create-asset');
    if (radio && !radio.checked) {
      radio.checked = true;
      radio.dispatchEvent(new Event('change', {bubbles: true}));
    }
  }));
let assetKindFilter = 'all';
function filterAssets() {
  const q = (document.getElementById('asset-search') || {}).value || '';
  const needle = q.trim().toLowerCase();
  let shown = 0;
  document.querySelectorAll('[data-asset-card]').forEach(card => {
    const kindOk = assetKindFilter === 'all' ||
      card.dataset.assetKind === assetKindFilter;
    const textOk = !needle ||
      (card.dataset.search || '').includes(needle);
    card.hidden = !(kindOk && textOk);
    if (!card.hidden) shown++;
  });
  const count = document.getElementById('asset-count');
  if (count) count.textContent = shown + ' of ' +
    document.querySelectorAll('[data-asset-card]').length + ' assets';
  const empty = document.getElementById('asset-empty');
  if (empty) empty.hidden = shown !== 0;
}
const assetSearch = document.getElementById('asset-search');
if (assetSearch) assetSearch.addEventListener('input', filterAssets);
document.querySelectorAll('[data-asset-filter]').forEach(btn =>
  btn.addEventListener('click', () => {
    assetKindFilter = btn.dataset.assetFilter;
    document.querySelectorAll('[data-asset-filter]').forEach(b =>
      b.classList.toggle('active', b === btn));
    filterAssets();
  }));
filterAssets();

// ---------- Asset delete (click-again confirm, 6s) ----------
// The button lives outside the radio label, so it never selects
// the asset. Every asset has one; the server re-checks path and
// in-use refs and refuses with the count when still referenced.
function resetAssetDelete(btn) {
  btn.classList.remove('confirming');
  btn.innerHTML = btn.dataset.icon || 'Delete';
  if (btn._confirmTimer) clearTimeout(btn._confirmTimer);
  btn._confirmTimer = null;
}
document.querySelectorAll('[data-delete-asset]:not([disabled])')
  .forEach(btn => btn.addEventListener('click', async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const assetId = btn.dataset.deleteAsset;
    if (!btn.classList.contains('confirming')) {
      btn.classList.add('confirming');
      btn.textContent = 'Click again to delete';
      btn._confirmTimer = setTimeout(() => resetAssetDelete(btn), 6000);
      return;
    }
    if (btn._confirmTimer) clearTimeout(btn._confirmTimer);
    btn.disabled = true;
    btn.textContent = 'Deleting…';
    try {
      const res = await fetch('/api/assets/delete', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({asset_id: assetId, confirm: true})
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || res.status);
      toast('Deleted asset ' + assetId, 'ok');
      const card = btn.closest('[data-asset-card]');
      if (card) card.remove();
      if (!document.querySelector('.create-asset:checked')) {
        const radios = Array.from(document.querySelectorAll('.create-asset'));
        const next = radios.find(r => r.value === 'spiked-ball-arena')
          || radios[0];
        if (next) next.checked = true;
        filterCreateMutations();
      }
      try {
        sessionStorage.setItem('tbl_asset_deleted', assetId);
      } catch (err) {}
      // Reload so the picker + mutation catalog rebuild without it.
      setTimeout(() => location.reload(), 700);
    } catch (err) {
      toast('Delete failed: ' + err.message, 'bad');
      btn.disabled = false;
      resetAssetDelete(btn);
    }
  }));
try {
  const deletedAsset = sessionStorage.getItem('tbl_asset_deleted');
  if (deletedAsset) {
    sessionStorage.removeItem('tbl_asset_deleted');
    switchView('create');
    toast('Deleted asset ' + deletedAsset, 'ok');
  }
} catch (err) {}


// ---------- Asset add: duplicate / register ----------
async function postAssetAdd(payload, statusEl) {
  const res = await fetch('/api/assets/add', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)});
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.status);
  toast('Added asset ' + data.asset_id, 'ok');
  try { sessionStorage.setItem('tbl_asset_added', data.asset_id); } catch (e) {}
  setTimeout(() => location.reload(), 500);
}
const assetAddStatus = document.getElementById('asset-add-status');
const dupBtn = document.getElementById('asset-duplicate-btn');
if (dupBtn) dupBtn.addEventListener('click', async () => {
  try {
    await postAssetAdd({mode: 'duplicate',
      source_asset_id: document.getElementById('asset-duplicate-source').value,
      name: document.getElementById('asset-duplicate-name').value.trim(),
      asset_id: document.getElementById('asset-duplicate-id').value.trim() || null},
      assetAddStatus);
  } catch (err) {
    if (assetAddStatus) assetAddStatus.textContent = err.message;
    toast('Add failed: ' + err.message, 'bad');
  }
});
document.querySelectorAll('[data-duplicate-asset]').forEach(btn =>
  btn.addEventListener('click', (e) => {
    e.preventDefault(); e.stopPropagation();
    const source = document.getElementById('asset-duplicate-source');
    const name = document.getElementById('asset-duplicate-name');
    if (source) source.value = btn.dataset.duplicateAsset;
    if (name) { name.value = (btn.dataset.assetName || '') + ' Copy'; name.focus(); }
    document.querySelector('.asset-add-panel')?.scrollIntoView({behavior: 'smooth'});
  }));
const regBtn = document.getElementById('asset-register-btn');
if (regBtn) regBtn.addEventListener('click', async () => {
  const folder = document.getElementById('asset-register-folder-name').value.trim()
    || document.getElementById('asset-register-folder').value;
  try {
    await postAssetAdd({mode: 'register', folder,
      name: document.getElementById('asset-register-name').value.trim() || null,
      asset_id: document.getElementById('asset-register-id').value.trim() || null},
      assetAddStatus);
  } catch (err) {
    if (assetAddStatus) assetAddStatus.textContent = err.message;
    toast('Add failed: ' + err.message, 'bad');
  }
});
try {
  const addedAsset = sessionStorage.getItem('tbl_asset_added');
  if (addedAsset) {
    sessionStorage.removeItem('tbl_asset_added');
    switchView('create');
    toast('Added asset ' + addedAsset, 'ok');
  }
} catch (err) {}

const createBtn = document.getElementById('create-jsons-btn');
if (createBtn) createBtn.addEventListener('click', async () => {
  const status = document.getElementById('create-status');
  const sel = createSelection();
  if (!sel.count || sel.count < 1 || sel.count > 50) {
    status.textContent = 'How many JSONs must be 1-50';
    toast('How many JSONs must be 1-50', 'bad');
    return;
  }
  if (sel.combine && !sel.selected.length) {
    status.textContent = 'Select mutations to combine first';
    toast('Select mutations to combine first', 'bad');
    return;
  }
  const payload = {
    count: sel.count,
    mutations: sel.selected,
    combine: sel.combine,
    date: createDate.value || null,
    seed_name: document.getElementById('create-seed').value || null,
    asset_id: sel.asset || null,
    music_enabled: document.getElementById('create-music')
      ? document.getElementById('create-music').checked : true,
    formation_shape: document.getElementById('create-formation-shape')?.value || null,
    formation_text: document.getElementById('create-formation-text')?.value || null,
    formation_image: document.getElementById('create-formation-image')?.value || null,
    formation_grid_columns: Number(document.getElementById('create-formation-grid-columns')?.value) || null,
    formation_quantize_colors: Number(document.getElementById('create-formation-quantize-colors')?.value) || null,
    formation_background_threshold: document.getElementById('create-formation-background-threshold')?.value === '' ? null : Number(document.getElementById('create-formation-background-threshold')?.value),
    formation_reform_at_seconds: Number(document.getElementById('create-formation-reform')?.value) || null,
  };
  if (await post('/api/create-jsons', payload, status)) {
    toast('Created ' + sel.count + ' JSON(s)', 'ok');
    setTimeout(() => location.reload(), 600);
  }
});

// ---------- Settings + seed ----------
const settingsSave = document.getElementById('settings-save');
if (settingsSave) settingsSave.addEventListener('click', async () => {
  const status = document.getElementById('settings-status');
  const payload = {
    default_privacy: document.getElementById('set-privacy').value,
    default_platform: document.getElementById('set-platform').value,
    default_layout: document.getElementById('set-layout').value,
    default_sort: document.getElementById('set-sort').value,
    default_made_for_kids: document.getElementById('set-kids').checked,
    default_notify_subscribers: document.getElementById('set-notify').checked,
    music_enabled_default: document.getElementById('set-music-default').checked,
    music_sync_mode: document.getElementById('set-music-mode').value,
    music_pulse_strength: Number(document.getElementById('set-music-pulse').value),
    music_song_volume: Number(document.getElementById('set-music-song-vol').value),
    music_click_volume: Number(document.getElementById('set-music-click-vol').value),
    music_rotations_per_beat: Number(document.getElementById('set-music-rot').value),
    music_genres: document.getElementById('set-music-genres').value,
    music_drop_mode: document.getElementById('set-music-drop-mode').checked,
    music_volume_envelope: document.getElementById('set-music-volume-envelope').checked,
    music_calm_volume_factor: Number(document.getElementById('set-music-calm-vol').value) / 100,
    music_chaos_volume_factor: Number(document.getElementById('set-music-chaos-vol').value) / 100,
    music_calm_multiplier: Number(document.getElementById('set-music-calm').value),
    music_chaos_multiplier: Number(document.getElementById('set-music-chaos').value),
    music_drop_target_min_s: Number(document.getElementById('set-music-drop-min').value),
    music_drop_target_max_s: Number(document.getElementById('set-music-drop-max').value),
    music_drop_behaviour: document.getElementById('set-music-drop-behaviour').value,
    music_buildup_s: Number(document.getElementById('set-music-buildup').value),
    music_pre_drop_volume_factor: Number(document.getElementById('set-music-pre-drop-vol').value) / 100,
    music_speed_ramp_s: Number(document.getElementById('set-music-speed-ramp').value),
    music_pre_drop_pulse_factor: Number(document.getElementById('set-music-pre-drop-pulse').value) / 100,
    render_concurrency: Number(
      document.getElementById('set-render-concurrency').value),
  };
  if (await post('/api/settings', payload, status)) {
    localStorage.setItem(VIEW_MODE_KEY, payload.default_layout);
    toast('Settings saved — applied immediately, no restart needed', 'ok');
  }
});
const seedChange = document.getElementById('seed-change');
if (seedChange) seedChange.addEventListener('click', async () => {
  const status = document.getElementById('seed-status');
  const name = document.getElementById('seed-select').value;
  if (name && await post('/api/mark-seed', {name}, status)) {
    toast('Seed set to ' + name, 'ok');
  }
});

// ---------- Music pool ----------

async function loadMusic() {
  const list = document.getElementById('music-track-list');
  const slots = document.getElementById('music-slots');
  const logHost = document.getElementById('music-fetch-log');
  if (!list) return;
  try {
    const res = await fetch('/api/music/status');
    const data = await res.json();
    const badge = document.getElementById('nav-music-count');
    if (badge) badge.textContent = String(data.pool_remaining);
    const fetchBtn = document.getElementById('music-fetch-btn');
    if (fetchBtn) {
      fetchBtn.disabled = !data.can_fetch || !!data.fetch_running;
      fetchBtn.textContent = data.fetch_running
        ? 'Fetching songs…' : data.fetch_label;
    }
    const delBtn = document.getElementById('music-delete-used-btn');
    if (delBtn) {
      delBtn.disabled = !data.used_on_upload;
      delBtn.textContent = 'Delete used songs (' + data.used_on_upload + ')';
      delBtn.dataset.usedCount = String(data.used_on_upload);
    }
    if (slots) {
      const pct = data.cap ? Math.round(100 * data.stored_count / data.cap) : 0;
      slots.innerHTML = '<div class="music-cap-bar"><span style="width:' +
        pct + '%"></span></div><p class="muted">' + data.stored_count +
        '/' + data.cap + ' stored · ' + data.used_on_upload +
        ' used on upload · ' + data.never_uploaded +
        ' never uploaded · reuse allowed</p>';
    }
    const tracks = data.tracks || [];
    list.innerHTML = tracks.length ? tracks.map(t =>
      '<div class="music-track"><div class="music-track-head">' +
      '<strong>' + escapeHtml(t.title || 'Untitled') + '</strong>' +
      '<span class="muted">' + escapeHtml(t.artist || '') + '</span>' +
      '<span class="chip">' + escapeHtml(t.source || '') + '</span>' +
      '<span class="chip">' + (t.bpm ? Number(t.bpm).toFixed(1) + ' BPM' : 'BPM ?') + '</span>' +
      '<span class="chip">uploaded ' + (t.upload_count || 0) + 'x</span>' +
      ((t.assigned_videos && t.assigned_videos.length)
        ? '<span class="muted">pending: ' + escapeHtml(t.assigned_videos.join(', ')) + '</span>' : '') +
      '</div>' +
      '<p class="muted music-segment">' + escapeHtml(t.best_segment
        ? ((t.applied_segments && t.applied_segments.length)
            ? 'applied segment for ' + t.applied_segments[0].name
            : 'best segment') +
          ': offset ' + Number(t.best_segment.start_offset_s).toFixed(1) +
          's, drop ' + Number(t.best_segment.drop_time_s).toFixed(1) +
          's, calm ' + Number(t.best_segment.calm_score).toFixed(2) +
          ' → chaos ' + Number(t.best_segment.chaos_score).toFixed(2) +
          ' (ratio ' + Number(t.best_segment.intensity_ratio).toFixed(2) + 'x)'
        : (t.profile_ready ? 'profile ready, no segment found'
           : 'intensity profile analysing in background…')) + '</p>' +
      ((t.applied_segments || []).slice(1).map(a =>
        '<p class="muted music-segment">' + escapeHtml(
          'applied segment for ' + a.name + ': offset ' +
          Number(a.start_offset_s || 0).toFixed(1) + 's, drop ' +
          Number(a.drop_time_s || 0).toFixed(1) + 's, calm ' +
          Number(a.calm_score || 0).toFixed(2) + ' → chaos ' +
          Number(a.chaos_score || 0).toFixed(2) + ' (ratio ' +
          Number(a.intensity_ratio || 0).toFixed(2) + 'x)') + '</p>'
      ).join('')) +
      '<span class="audio-preview"><audio controls preload="metadata" data-duration="' +
      escapeHtml(t.duration_s || '') + '" src="' + escapeHtml(t.preview_url) + '"></audio>' +
      (t.duration_s ? '<span class="muted audio-duration">' +
        Math.floor(t.duration_s / 60) + ':' +
        String(Math.round(t.duration_s % 60)).padStart(2, '0') + '</span>' : '') +
      '</span>' +
      '<p class="muted music-credit">' + escapeHtml(t.credit_text || '') + '</p></div>'
    ).join('') : '<p class="muted">No songs yet. Click Fetch songs to download the first batch (toward 100 stored).</p>';
    if (logHost) {
      const jobs = data.fetch_jobs || [];
      logHost.innerHTML = jobs.length ? jobs.map(j =>
        '<div class="job-row"><div class="job-row-head"><strong>Fetch songs</strong>' +
        '<span class="chip">' + escapeHtml(j.status) + '</span></div>' +
        '<div class="progress"><span style="width:' + (j.progress || 0) + '%"></span></div>' +
        (j.log ? '<pre>' + escapeHtml(j.log.slice(-3000)) + '</pre>' : '') +
        '</div>').join('') : '';
    }
  } catch (err) {
    list.innerHTML = '<div class="error">Failed to load music pool.</div>';
  }
}

const musicFetchBtn = document.getElementById('music-fetch-btn');
if (musicFetchBtn) musicFetchBtn.addEventListener('click', async () => {
  const status = document.getElementById('music-status');
  if (await post('/api/music/fetch', {count: 10}, status)) {
    toast('Fetching songs (partial is normal: NCS 3/day signed out)', 'ok');
    pollJobs();
    setTimeout(loadMusic, 800);
  }
});

const musicRefreshBtn = document.getElementById('music-refresh-segments-btn');
if (musicRefreshBtn) musicRefreshBtn.addEventListener('click', async () => {
  const status = document.getElementById('music-status');
  const data = await post('/api/music/refresh-segments', {}, status);
  if (data) {
    const queued = (data.queued_renders || []).length;
    toast('Segments applied to ' + (data.updated || []).length +
      ' video(s); queued ' + queued + ' re-render(s)', 'ok');
    if (typeof pollJobs === 'function') pollJobs();
    setTimeout(() => location.reload(), 900);
  }
});
const musicDeleteBtn = document.getElementById('music-delete-used-btn');
if (musicDeleteBtn) musicDeleteBtn.addEventListener('click', async () => {
  const used = musicDeleteBtn.dataset.usedCount || '?';
  if (!armConfirm(musicDeleteBtn, 'delete ' + used +
      ' used song(s) permanently')) return;
  const status = document.getElementById('music-status');
  if (await post('/api/music/delete-used', {confirm: true}, status)) {
    toast('Used songs deleted', 'ok');
    loadMusic();
  }
});


// ---------- Meme Images ----------
function applyMemeFilter() {
  const q = (document.getElementById('meme-search')?.value || '').toLowerCase();
  const active = document.querySelector('.meme-filter.active');
  const cat = active ? active.dataset.memeFilter : 'all';
  document.querySelectorAll('[data-meme-card]').forEach(card => {
    const okCat = cat === 'all' || card.dataset.category === cat;
    const okQ = !q || (card.dataset.search || '').includes(q);
    card.style.display = (okCat && okQ) ? '' : 'none';
  });
}
document.querySelectorAll('.meme-filter').forEach(btn =>
  btn.addEventListener('click', () => {
    document.querySelectorAll('.meme-filter').forEach(b =>
      b.classList.toggle('active', b === btn));
    applyMemeFilter();
  }));
const memeSearch = document.getElementById('meme-search');
if (memeSearch) memeSearch.addEventListener('input', applyMemeFilter);
document.querySelectorAll('[data-meme-delete]').forEach(btn => {
  btn.addEventListener('click', async () => {
    if (!btn.classList.contains('confirming')) {
      btn.classList.add('confirming');
      btn.textContent = 'Click again to delete';
      btn._confirmTimer = setTimeout(() => {
        btn.classList.remove('confirming');
        btn.textContent = 'Delete';
      }, 6000);
      return;
    }
    clearTimeout(btn._confirmTimer);
    const status = document.getElementById('meme-status');
    const data = await post('/api/meme-images/delete',
      {id: btn.dataset.memeDelete, confirm: true}, status);
    if (data) {
      toast('Meme image deleted', 'ok');
      const card = btn.closest('[data-meme-card]');
      if (card) card.remove();
      if (data.counts) {
        const counts = document.getElementById('meme-counts');
        if (counts) counts.textContent = data.counts.cat + ' cats \u00b7 ' +
          data.counts.dog + ' dogs \u00b7 ' + data.total + ' total';
        const badge = document.getElementById('nav-memes-count');
        if (badge) badge.textContent = String(data.total);
      }
    } else {
      btn.classList.remove('confirming');
      btn.textContent = 'Delete';
    }
  });
});


function memeSelectedIds() {
  return [...document.querySelectorAll('[data-meme-select]:checked')]
    .map(el => el.dataset.memeSelect);
}
function updateMemeSelected() {
  const el = document.getElementById('meme-selected-count');
  if (el) el.textContent = memeSelectedIds().length + ' selected';
}
document.querySelectorAll('[data-meme-select]').forEach(el =>
  el.addEventListener('change', updateMemeSelected));
const memeSelectAll = document.getElementById('meme-select-all');
if (memeSelectAll) memeSelectAll.addEventListener('click', () => {
  document.querySelectorAll('[data-meme-card]').forEach(card => {
    if (card.style.display === 'none') return;
    const box = card.querySelector('[data-meme-select]');
    if (box) box.checked = true;
  });
  updateMemeSelected();
});
async function createMemeVideos(ids, btn) {
  if (!ids.length) { toast('Select at least one meme image', 'error'); return; }
  const status = document.getElementById('meme-status');
  if (btn) btn.disabled = true;
  const data = await post('/api/meme-images/create-video',
    {ids: ids, render: true}, status);
  if (btn) btn.disabled = false;
  if (data && data.created && data.created.length) {
    const first = data.created[0];
    toast('Created ' + data.created.length + ' video(s), render queued: ' +
      first.title + ' (search "' + first.search + '")', 'ok');
    if (typeof pollJobs === 'function') pollJobs();
  }
  if (data && data.skipped && data.skipped.length) {
    toast(data.skipped.length + ' skipped (already have a video): ' +
      data.skipped.map(x => x.id).join(', '), 'ok');
  }
  if (data && data.errors && data.errors.length) {
    toast(data.errors.length + ' failed: ' + data.errors[0].error, 'error');
  }
}
document.querySelectorAll('[data-meme-create]').forEach(btn =>
  btn.addEventListener('click', () =>
    createMemeVideos([btn.dataset.memeCreate], btn)));
const memeCreateSelected = document.getElementById('meme-create-selected');
if (memeCreateSelected) memeCreateSelected.addEventListener('click', () =>
  createMemeVideos(memeSelectedIds(), memeCreateSelected));
const memeAddBtn = document.getElementById('meme-add-btn');
if (memeAddBtn) memeAddBtn.addEventListener('click', async () => {
  const input = document.getElementById('meme-add-file');
  const file = input && input.files && input.files[0];
  if (!file) { toast('Choose an image file first', 'error'); return; }
  const status = document.getElementById('meme-status');
  const dataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
  const data = await post('/api/meme-images/add', {
    filename: file.name,
    category: document.getElementById('meme-add-category')?.value || 'other',
    data_base64: String(dataUrl).split(',')[1] || '',
  }, status);
  if (data) {
    toast('Image added: ' + data.added, 'ok');
    setTimeout(() => location.reload(), 700);
  }
});

// ---------- Activity ----------
async function loadActivity() {
  const host = document.getElementById('activity-list');
  if (!host) return;
  try {
    const res = await fetch('/api/activity');
    const data = await res.json();
    const rows = data.activity || [];
    host.innerHTML = rows.length ? rows.map(e =>
      `<div class="activity-row"><span class="chip">${escapeHtml(e.kind)}</span>` +
      `<strong>${escapeHtml(e.name)}</strong>` +
      `<span class="muted">${escapeHtml((e.detail || '').slice(0, 140))}</span>` +
      `<span class="muted activity-when">${escapeHtml((e.when || '').slice(0, 19))}</span></div>`
    ).join('') : '<div class="muted">No activity yet.</div>';
  } catch (err) {
    host.innerHTML = '<div class="error">Failed to load activity.</div>';
  }
}
const activityRefresh = document.getElementById('activity-refresh');
if (activityRefresh) activityRefresh.addEventListener('click', loadActivity);

"""
