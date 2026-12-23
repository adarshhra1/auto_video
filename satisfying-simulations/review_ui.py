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
  --font: "Roboto", ui-sans-serif, -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", Helvetica, Arial, sans-serif;
  --mono: ui-monospace, "SF Mono", Menlo, Monaco, Consolas, monospace;
}

[data-theme="light"] {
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
}

*, *::before, *::after {
  box-sizing: border-box;
}

html, body {
  margin: 0;
  padding: 0;
}

body {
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
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 0.76rem;
  color: var(--muted);
}

.status-pill {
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
  grid-template-columns: auto minmax(200px, 520px) auto;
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

.toolbar {
  display: flex;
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
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  margin-top: 0.65rem;
}

.stage-nav {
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
  display: flex;
  align-items: center;
  gap: 0.6rem;
}

#jobs {
  font-size: 0.78rem;
  color: var(--muted);
  white-space: pre-wrap;
  max-width: 420px;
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
  padding: 1.5rem 1.75rem 5rem;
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
  font-size: 0.78rem;
  color: var(--muted);
  margin: 0 0 1.25rem;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.5rem;
}

/* ---------- Sections ---------- */

section {
  margin-bottom: 2rem;
}

.section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  margin-bottom: 0.9rem;
}

section h2 {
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
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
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
  max-height: 440px;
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
  bottom: 0.55rem;
  right: 0.55rem;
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
  z-index: 2;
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
  font-size: 0.8rem;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.card-meta-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem;
  font-size: 0.78rem;
  color: var(--muted);
  margin-top: 0.1rem;
}

.card-face-actions {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  margin-top: 0.35rem;
}

.card-face-actions .primary {
  flex: 1 1 auto;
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
  white-space: nowrap;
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
  gap: 0.75rem;
  padding: 1rem 1.25rem;
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}

.drawer-header h3 {
  font-size: 1.02rem;
  cursor: default;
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

/* ---------- Floating Bulk Bar ---------- */

.bulk-bar {
  position: fixed;
  bottom: 1.4rem;
  left: 50%;
  transform: translateX(-50%) translateY(130%);
  opacity: 0;
  pointer-events: none;
  z-index: 45;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.55rem;
  background: var(--surface-elevated);
  border: 1px solid var(--border-strong);
  border-radius: 999px;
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
  bottom: 1.25rem;
  z-index: 90;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  pointer-events: none;
}

.toast {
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

@media (max-width: 900px) {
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

async function post(path, payload, statusEl) {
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
    toast('Saved', 'ok');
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
  document.querySelectorAll('.nav-item[data-view]').forEach(b =>
    b.classList.toggle('active', b.dataset.view === viewName));
  document.querySelectorAll('.view-panel').forEach(p =>
    p.classList.toggle('active', p.id === 'view-' + viewName));
  const titleMap = {
    pipeline: 'Home',
    jobs: 'Jobs',
    captions: 'Caption Bank',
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

function renderJobsView(jobs) {
  const host = document.getElementById('jobs-list');
  const badge = document.getElementById('nav-jobs-count');
  const activeCount = jobs.filter(j => ['queued', 'running'].includes(j.status)).length;
  if (badge) badge.textContent = activeCount ? String(activeCount) : (jobs.length ? String(jobs.length) : '');
  if (!host) return;
  if (!jobs.length) {
    host.innerHTML = '<p class="muted">No background jobs yet.</p>';
    return;
  }
  host.innerHTML = jobs.map(j => {
    const cls = j.status === 'done' ? 'ok' : j.status === 'failed' ? 'bad' : j.status === 'running' ? 'stage' : 'warn';
    const cancel = j.status === 'queued'
      ? `<button class="sm reject" data-cancel-view="${escapeHtml(j.id)}">Cancel</button>` : '';
    return `<div class="job-row">
      <div class="job-row-head">
        <div><strong>${escapeHtml(j.action)}</strong> · ${escapeHtml(j.name)} <span class="muted">(${escapeHtml(j.id)})</span></div>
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
      if (labelEl) labelEl.textContent = active.length + ' running';
    } else {
      const last = jobs[0];
      jobsEl.textContent = 'Jobs: idle · last ' + last.action + ' ' +
        last.name + ': ' + last.status +
        (last.status === 'failed' ? '\n' + (last.log || '').slice(-400) : '');
      if (dotEl) dotEl.className = last.status === 'failed' ? 'dot bad' : 'dot ok';
      if (labelEl) labelEl.textContent = last.status;
    }
    renderJobsView(jobs);
    if (!active.length && window._hadJobs) location.reload();
    window._hadJobs = active.length > 0;
  } catch (e) {}
}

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
          !confirm('Upload ' + name + ' (' + btn.textContent + ')? This approves it.')) return;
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
  card.querySelectorAll('[data-cancel-job]').forEach(btn =>
    btn.addEventListener('click', async () => {
      if (await post('/api/job/cancel', {id: btn.dataset.cancelJob}, status)) pollJobs();
    }));
  const delBtn = card.querySelector('[data-delete]');
  if (delBtn) {
    delBtn.addEventListener('click', async () => {
      const specToo = card.querySelector('.delete-spec').checked;
      if (!confirm('Delete ' + name + '? Permanently deletes the MP4 and run folder' +
          (specToo ? ' AND spec JSON' : ' (spec kept)') + '. Uploaded posts stay online.')) return;
      if (await post('/api/delete', {names: [name], delete_spec: specToo}, status))
        setTimeout(() => location.reload(), 450);
    });
  }
});

// ---------- Bulk actions ----------

function selectedNames(section) {
  return Array.from(section.querySelectorAll('.bulk'))
    .filter(box => box.checked).map(box => box.value);
}

document.querySelectorAll('[data-bulk-job]').forEach(btn =>
  btn.addEventListener('click', async () => {
    const section = btn.closest('section');
    const names = Array.from(section.querySelectorAll('.card')).map(c => c.dataset.name);
    if (!confirm(btn.textContent + ' (' + names.length + ')?')) return;
    if (await post('/api/job', {action: btn.dataset.bulkJob, names}, document.getElementById('bulk-status')))
      pollJobs();
  }));

document.querySelectorAll('[data-bulk-job-selected]').forEach(btn =>
  btn.addEventListener('click', async () => {
    const names = selectedNames(btn.closest('section'));
    const status = document.getElementById('bulk-status');
    if (!names.length) { status.textContent = 'select videos first'; return; }
    if (!confirm(btn.textContent + ' (' + names.length + ')?')) return;
    if (await post('/api/job', {action: btn.dataset.bulkJobSelected, names}, status))
      pollJobs();
  }));

document.querySelectorAll('[data-bulk-decide]').forEach(btn =>
  btn.addEventListener('click', async () => {
    const names = selectedNames(btn.closest('section'));
    const status = document.getElementById('bulk-status');
    if (!names.length) { status.textContent = 'select videos first'; return; }
    if (!confirm(btn.textContent + ' (' + names.length + ')?')) return;
    if (await post('/api/decide', {names, decision: btn.dataset.bulkDecide}, status))
      setTimeout(() => location.reload(), 450);
  }));

document.querySelectorAll('[data-global-bulk-decide]').forEach(btn =>
  btn.addEventListener('click', async () => {
    const names = Array.from(document.querySelectorAll('.bulk:checked')).map(b => b.value);
    if (!names.length) return;
    if (!confirm(btn.textContent + ' (' + names.length + ')?')) return;
    if (await post('/api/decide', {names, decision: btn.dataset.globalBulkDecide}, document.getElementById('bulk-status')))
      setTimeout(() => location.reload(), 450);
  }));

document.querySelectorAll('[data-global-bulk-job]').forEach(btn =>
  btn.addEventListener('click', async () => {
    const names = Array.from(document.querySelectorAll('.bulk:checked')).map(b => b.value);
    if (!names.length) return;
    if (!confirm(btn.textContent + ' (' + names.length + ')?')) return;
    if (await post('/api/job', {action: btn.dataset.globalBulkJob, names}, document.getElementById('bulk-status')))
      pollJobs();
  }));

const delRej = document.getElementById('delete-rejected');
if (delRej) {
  delRej.addEventListener('click', async () => {
    const names = Array.from(document.querySelectorAll('.card[data-section="rejected"]')).map(c => c.dataset.name);
    if (!confirm('Delete all ' + names.length + ' rejected?')) return;
    if (await post('/api/delete', {names, delete_spec: false}, document.getElementById('bulk-status')))
      setTimeout(() => location.reload(), 450);
  });
}

const syncBtn = document.getElementById('sync');
if (syncBtn) {
  syncBtn.addEventListener('click', async () => {
    if (await post('/api/sync', {}, document.getElementById('bulk-status'))) location.reload();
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
const createDate = document.getElementById('create-date');
if (createDate && !createDate.value) {
  createDate.value = new Date().toISOString().slice(0, 10);
}
const createBtn = document.getElementById('create-jsons-btn');
if (createBtn) createBtn.addEventListener('click', async () => {
  const status = document.getElementById('create-status');
  const mutations = Array.from(
    document.querySelectorAll('.create-mutation:checked')).map(c => c.value);
  const count = parseInt(document.getElementById('create-count').value, 10);
  if (!mutations.length && (!count || count < 1 || count > 50)) {
    status.textContent = 'Count must be 1-50';
    toast('Count must be 1-50', 'bad');
    return;
  }
  const payload = mutations.length
    ? {mutations, seed_name: document.getElementById('create-seed').value || null}
    : {count, date: createDate.value || null};
  if (await post('/api/create-jsons', payload, status)) {
    toast(mutations.length
      ? 'Created ' + mutations.length + ' JSON(s)'
      : 'Plan job queued for ' + count + ' JSON(s)', 'ok');
    setTimeout(() => location.reload(), mutations.length ? 600 : 2500);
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
  };
  if (await post('/api/settings', payload, status)) {
    localStorage.setItem(VIEW_MODE_KEY, payload.default_layout);
    toast('Settings saved', 'ok');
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

// bulk delete selected (rejected section)
const delRejSection = document.getElementById('delete-rejected-section');
if (delRejSection) delRejSection.addEventListener('click', async () => {
  const names = selectedNames('rejected');
  const status = document.getElementById('bulk-status');
  if (!names.length) { status.textContent = 'select videos first'; return; }
  if (!confirm('Delete ' + names.length + ' selected?')) return;
  if (await post('/api/delete', {names, delete_spec: false}, status)) {
    location.reload();
  }
});
"""
