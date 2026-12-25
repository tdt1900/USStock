"""OKX-inspired desktop & mobile dark trading terminal CSS (antislop compliant)."""

from __future__ import annotations

from usstock.portal.ui_tokens import ROOT_CSS

# R-31: Modular 8px-radius panes on pitch-black #07080A ground with crisp white primary CTAs
# and a dedicated mobile bottom navigation bar for thumb reachability (R-03).
TERMINAL_CSS: str = (
    ROOT_CSS
    + """
* { box-sizing: border-box; margin: 0; padding: 0; }
html { overflow-y: scroll; overflow-x: clip; -webkit-text-size-adjust: 100%; }
@media (prefers-reduced-motion: no-preference) { html { scroll-behavior: smooth; } }
body {
  background: var(--bg-page); color: var(--text-primary);
  font-family: var(--font-ui); font-size: var(--fs-body); line-height: 1.45;
  min-height: 100vh; display: flex; flex-direction: column;
  overflow-x: clip; -webkit-font-smoothing: antialiased;
}
/* Base interaction affordances & keyboard focus (R-32, R-39) */
a[href], button, summary, select, label[for], input[type="checkbox"], input[type="radio"],
[role="button"], [role="tab"] { cursor: pointer; }
button:disabled, select:disabled, input:disabled, [aria-disabled="true"] { cursor: not-allowed; }
:focus-visible { outline: 2px solid var(--accent-focus); outline-offset: 1px; }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition-duration: 0.01ms !important; animation-duration: 0.01ms !important; }
}
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
}
.ico { width: 14px; height: 14px; flex-shrink: 0; display: inline-block; vertical-align: middle; }
.num {
  font-family: var(--font-num); font-variant-numeric: tabular-nums;
  font-feature-settings: "tnum" 1; text-align: right; white-space: nowrap;
}
.mono { font-family: var(--font-num); font-variant-numeric: tabular-nums; font-feature-settings: "tnum" 1; }
/* Sticky 48px OKX-style topbar */
.topbar-wrap {
  position: sticky; top: 0; z-index: 50;
  background: var(--bg-page); border-bottom: 1px solid var(--border);
}
.topnav {
  max-width: 1560px; margin: 0 auto; min-height: var(--toolbar-height);
  padding: 0 var(--space-6); display: flex; align-items: center; justify-content: space-between; gap: var(--space-5);
}
.nav-brand {
  color: var(--text-primary); text-decoration: none; font-size: 15px; font-weight: 700;
  letter-spacing: -0.02em; flex-shrink: 0; padding-right: var(--space-5);
  border-right: 1px solid var(--border); display: inline-flex; align-items: center; gap: var(--space-3);
}
.nav-brand span { color: var(--text-secondary); font-weight: 500; }
.nav-links { display: flex; align-items: center; gap: var(--space-2); flex: 1; overflow-x: auto; scrollbar-width: none; }
.nav-links::-webkit-scrollbar { display: none; }
.nav-links a {
  color: var(--text-secondary); text-decoration: none; font-size: 13px; font-weight: 500;
  height: var(--toolbar-height); padding: 0 var(--space-5); border-bottom: 2px solid transparent;
  white-space: nowrap; display: inline-flex; align-items: center;
  transition: color 140ms ease-out;
}
.nav-links a:hover { color: var(--text-primary); }
.nav-links a.active { color: var(--text-primary); border-bottom-color: var(--text-primary); font-weight: 600; }
.nav-links a.nav-alert { color: var(--warning); }
.nav-links a.active.nav-alert { color: var(--warning); border-bottom-color: var(--warning); }
.nav-search { display: flex; align-items: center; gap: var(--space-2); flex-shrink: 0; }
.search-wrap { position: relative; display: inline-flex; align-items: center; }
.search-wrap .ico { position: absolute; left: var(--space-4); color: var(--text-secondary); pointer-events: none; }
.nav-search input {
  width: 128px; height: var(--control-height); padding: 0 var(--space-4) 0 var(--space-8);
  font-size: 12px; font-family: var(--font-num); border-radius: var(--radius-control);
  background: var(--bg-panel); border: 1px solid var(--border); color: var(--text-primary);
  -webkit-appearance: none; appearance: none;
  transition: border-color 140ms ease-out;
}
.nav-search input::placeholder { color: var(--text-secondary); }
.nav-search input:focus { border-color: var(--accent); outline: none; box-shadow: 0 0 0 2px var(--accent-focus); }
.mkt-pill {
  display: inline-flex; align-items: center; gap: var(--space-2); font-size: var(--fs-meta);
  height: var(--control-height); padding: 0 var(--space-4); border-radius: var(--radius-control);
  background: var(--bg-panel); border: 1px solid var(--border-subtle);
  color: var(--text-secondary); white-space: nowrap; font-family: var(--font-num); font-variant-numeric: tabular-nums;
}
.mkt-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--text-tertiary); flex-shrink: 0; }
.mkt-OPEN .mkt-dot { background: var(--accent); }
.mkt-PRE .mkt-dot, .mkt-AFTER .mkt-dot { background: var(--warning); }
.mkt-PRE, .mkt-AFTER { color: var(--warning); }
/* Main layout */
.page-wrap {
  max-width: 1560px; width: 100%; margin: 0 auto; flex: 1; display: flex; flex-direction: column;
  padding: var(--space-5) var(--space-6) var(--space-7);
}
header.page-head {
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: var(--space-4);
  margin-bottom: var(--space-5); padding-bottom: var(--space-4); border-bottom: 1px solid var(--border-subtle);
}
h1, h2 { text-wrap: balance; }
h1 { font-size: var(--fs-page-title); font-weight: 600; line-height: 1.3; color: var(--text-primary); letter-spacing: -0.01em; }
.subtitle { color: var(--text-secondary); font-size: 12px; margin-top: var(--space-1); }
.hdr-right { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
/* OKX Controls: crisp white primary button, dark slate secondary */
.sel, .inp {
  height: var(--control-height); background: var(--bg-page); color: var(--text-primary);
  border: 1px solid var(--border); border-radius: var(--radius-control);
  padding: 0 var(--space-4); font-size: 12.5px; font-family: var(--font-ui);
  transition: border-color 140ms ease-out;
}
.inp::placeholder { color: var(--text-secondary); }
.sel:focus, .inp:focus { border-color: var(--accent); outline: none; box-shadow: 0 0 0 2px var(--accent-focus); }
.btn {
  height: var(--control-height); padding: 0 var(--space-5); border-radius: var(--radius-control);
  font-weight: 600; font-size: 12.5px; font-family: var(--font-ui);
  background: var(--cta-bg); color: var(--cta-ink); border: 1px solid var(--cta-bg);
  text-decoration: none; display: inline-flex; align-items: center; justify-content: center; gap: var(--space-2);
  white-space: nowrap; transition: background-color 140ms ease-out, border-color 140ms ease-out;
}
.btn:hover:not(:disabled) { background: var(--cta-hover); border-color: var(--cta-hover); }
.btn:active:not(:disabled) { opacity: 0.9; }
.btn:disabled { background: var(--bg-panel); color: var(--text-disabled); border-color: var(--border-subtle); }
.btn-lg { height: var(--control-height-lg); padding: 0 var(--space-6); }
.btn-alt { background: var(--bg-hover); color: var(--text-primary); border: 1px solid var(--border); }
.btn-alt:hover:not(:disabled) { background: var(--bg-active); border-color: var(--line-strong); }
.btn-alt.is-on { background: var(--bg-active); color: var(--text-primary); border-color: var(--line-strong); }
.btn-danger { background: transparent; color: var(--warning); border: 1px solid var(--warning); }
.btn-danger:hover:not(:disabled) { background: var(--warning-bg); }
.btn-xs { height: 26px; padding: 0 var(--space-4); font-size: 11.5px; }
.btn.nav-menu-btn { display: none; }
.chk-pill {
  height: var(--control-height); padding: 0 var(--space-4); border-radius: var(--radius-control);
  background: var(--bg-panel); border: 1px solid var(--border); color: var(--text-secondary);
  font-size: 12px; display: inline-flex; align-items: center; gap: var(--space-2); white-space: nowrap;
  transition: border-color 140ms ease-out, color 140ms ease-out;
}
.chk-pill:hover { border-color: var(--line-strong); color: var(--text-primary); }
.chk-pill input { accent-color: var(--accent); margin: 0; }
/* Segmented controls (OKX chart toolbar) */
.seg-group {
  display: inline-flex; align-items: center; gap: var(--space-1); padding: var(--space-1);
  background: var(--bg-page); border: 1px solid var(--border-subtle); border-radius: var(--radius-control);
}
.seg-btn {
  height: 24px; padding: 0 var(--space-4); border: 0; border-radius: var(--radius-tag);
  background: transparent; color: var(--text-secondary);
  font-size: 11.5px; font-weight: 500; font-family: var(--font-num);
  transition: background-color 140ms ease-out, color 140ms ease-out;
}
.seg-btn:hover { color: var(--text-primary); }
.seg-btn.is-on { background: var(--bg-active); color: var(--text-primary); font-weight: 600; }
/* Telemetry Strip */
.kpi-strip {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--radius-panel);
  margin-bottom: var(--space-4); overflow: hidden;
}
.kpi-cell {
  padding: var(--space-4) var(--space-6); min-width: 0;
  border-right: 1px solid var(--border-subtle); border-bottom: 1px solid var(--border-subtle);
}
.kpi-top { display: flex; justify-content: space-between; align-items: baseline; gap: var(--space-2); margin-bottom: var(--space-2); }
.kpi-label { font-size: var(--fs-meta); font-weight: 500; color: var(--text-secondary); }
.kpi-sub { font-size: var(--fs-meta); color: var(--text-secondary); text-decoration: none; }
a.kpi-sub:hover { color: var(--accent-text); }
.kpi-val {
  font-size: 18px; font-weight: 600; font-family: var(--font-num); font-variant-numeric: tabular-nums;
  line-height: 1.25; color: var(--text-primary); letter-spacing: -0.01em;
}
.kpi-meta { font-size: var(--fs-meta); color: var(--text-secondary); margin-top: var(--space-2); font-variant-numeric: tabular-nums; }
/* Two-Column Exchange Workbench */
.term-grid {
  display: grid; grid-template-columns: minmax(0, 1.8fr) minmax(330px, 1fr);
  gap: var(--space-4); align-items: start; margin-bottom: var(--space-4);
}
.term-col { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
/* Modular Panes */
section.panel {
  background: var(--bg-panel); color: var(--text-primary); border: 1px solid var(--border);
  border-radius: var(--radius-panel); margin-bottom: var(--space-4);
}
.term-col section.panel { margin-bottom: 0; }
section.panel.panel-priority { border-color: var(--line-strong); }
.panel-head {
  min-height: var(--panel-header-height); padding: var(--space-4) var(--space-6);
  border-bottom: 1px solid var(--border-subtle);
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--space-2);
}
.panel-head h2 { font-size: var(--fs-panel-title); font-weight: 600; line-height: 1.3; color: var(--text-primary); }
.panel-body { padding: var(--space-5) var(--space-6); }
.panel-foot {
  padding: var(--space-4) var(--space-6); border-top: 1px solid var(--border-subtle);
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--space-3);
}
.filter-bar {
  padding: var(--space-4) var(--space-6); border-bottom: 1px solid var(--border-subtle);
  display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2);
}
.filter-bar .inp { min-width: 180px; flex: 1 1 200px; max-width: 280px; }
.hint { font-size: var(--fs-meta); color: var(--text-secondary); font-weight: 400; }
/* Callouts */
.callouts {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  border: 1px solid var(--border); border-radius: var(--radius-panel);
  background: var(--bg-panel); margin-bottom: var(--space-4); overflow: hidden;
}
.callout {
  padding: var(--space-4) var(--space-6);
  border-left: 2px solid transparent;
  border-right: 1px solid var(--border-subtle);
}
.callout:last-child { border-right: 0; }
.callout-danger { border-left-color: var(--down); }
.callout-warning { border-left-color: var(--warning); }
.callout-success { border-left-color: var(--up); }
.callout-info { border-left-color: var(--accent); }
.callout-title { font-weight: 600; font-size: var(--fs-body); margin-bottom: var(--space-1); color: var(--text-primary); }
.callout-body { font-size: var(--fs-body); color: var(--text-secondary); }
/* Heat bar */
.heat-strip { padding: var(--space-4) var(--space-6); border-bottom: 1px solid var(--border-subtle); }
.heat-meta { display: flex; justify-content: space-between; flex-wrap: wrap; gap: var(--space-4); font-size: var(--fs-body); margin-bottom: var(--space-2); }
.heat-track { width: 100%; height: 4px; background: var(--bg-page); border-radius: var(--radius-tag); overflow: hidden; }
.heat-fill { height: 100%; border-radius: var(--radius-tag); }
.bar-ok { background: var(--accent); }
.bar-warn { background: var(--warning); }
.bar-limit { background: var(--down); }
/* High-density exchange tables */
.tbl-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; }
table { width: 100%; border-collapse: collapse; font-size: var(--fs-table); }
thead th {
  height: var(--table-header-height);
  padding: 0 var(--cell-padding-x); text-align: left;
  background: var(--bg-panel); color: var(--text-secondary);
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-meta); font-weight: 500; white-space: nowrap;
}
thead th.num { text-align: right; }
tbody tr { height: var(--row-height); transition: background-color 120ms ease-out; }
tbody tr:hover { background: var(--bg-hover); }
tbody tr.is-selected { background: var(--bg-selected); }
tbody td {
  padding: var(--space-2) var(--cell-padding-x); border-bottom: 1px solid var(--border-subtle);
  vertical-align: middle; color: var(--text-primary);
}
tbody td.wrap { min-width: 180px; max-width: 360px; white-space: normal; }
tbody tr:last-child td { border-bottom: 0; }
.sort-btn {
  background: transparent; border: 0; color: inherit; font: inherit;
  display: inline-flex; align-items: center; gap: var(--space-1); padding: var(--space-1) 0;
}
.sort-btn:hover { color: var(--text-primary); }
.sort-btn.is-sorted { color: var(--accent-text); }
.sort-btn.is-sorted::after { content: "↓"; font-size: 10px; }
.sort-btn.is-sorted.is-asc::after { content: "↑"; }
.sub-line { font-size: var(--fs-meta); color: var(--text-secondary); margin-top: var(--space-1); line-height: 1.3; }
.warn-line { font-size: var(--fs-meta); color: var(--warning); margin-top: var(--space-1); }
.pos { color: var(--up); font-weight: 500; }
.neg { color: var(--down); font-weight: 500; }
.warn { color: var(--warning); font-weight: 500; }
.neu, .muted { color: var(--text-secondary); }
/* Tags & status labels */
.tag {
  display: inline-flex; align-items: center; height: 20px; padding: 0 var(--space-4);
  border-radius: var(--radius-tag); font-size: var(--fs-tag); font-weight: 500; line-height: 20px;
  white-space: nowrap; background: var(--bg-hover); border: 1px solid var(--border-subtle);
  color: var(--text-secondary); margin: 0 var(--space-2) var(--space-1) 0;
}
.tag-up { background: var(--up-bg); color: var(--up); border-color: transparent; }
.tag-down { background: var(--down-bg); color: var(--down); border-color: transparent; }
.tag-warn { background: var(--warning-bg); color: var(--warning); border-color: transparent; }
.tag-accent { background: var(--accent-bg); color: var(--accent-text); border-color: transparent; }
.tag-neutral { background: var(--bg-hover); color: var(--text-secondary); border-color: var(--border); }
/* Interactive ticker chip */
.ticker {
  display: inline-flex; align-items: center; height: 24px; padding: 0 var(--space-4);
  border-radius: var(--radius-tag); font-family: var(--font-num); font-size: 12px; font-weight: 600;
  background: var(--bg-hover); border: 1px solid var(--border); color: var(--text-primary);
  margin: 0 var(--space-2) var(--space-1) 0; transition: background-color 140ms ease-out, border-color 140ms ease-out;
}
.ticker:hover { background: var(--bg-active); border-color: var(--line-strong); color: var(--text-primary); }
.ticker.active-hl { background: var(--cta-bg); border-color: var(--cta-bg); color: var(--cta-ink); }
.tos-box { margin-top: var(--space-2); padding-top: var(--space-2); border-top: 1px solid var(--border-subtle); }
.tos-code {
  display: inline-block; background: var(--bg-page); color: var(--text-primary);
  border: 1px solid var(--border-subtle); border-radius: var(--radius-tag); padding: var(--space-1) var(--space-4);
  font-size: 11px; font-family: var(--font-num); word-break: break-all;
}
.btn-row { display: flex; gap: var(--space-2); flex-wrap: wrap; align-items: center; }
.copy-btn {
  height: 26px; padding: 0 var(--space-4); border-radius: var(--radius-control);
  background: var(--bg-hover); color: var(--text-primary); border: 1px solid var(--border);
  font-size: 11px; font-weight: 500; font-family: var(--font-ui);
  display: inline-flex; align-items: center; gap: var(--space-2);
}
.copy-btn:hover { background: var(--bg-active); border-color: var(--line-strong); }
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(460px, 100%), 1fr)); gap: var(--space-4); }
.avoid-row { padding: var(--space-4) var(--space-6); border-bottom: 1px solid var(--border-subtle); }
.avoid-row:last-child { border-bottom: 0; }
.avoid-body { font-size: var(--fs-body); color: var(--text-secondary); margin-top: var(--space-1); }
.empty-box { font-size: var(--fs-body); color: var(--text-secondary); padding: var(--space-6); }
.empty-state {
  padding: var(--space-8) var(--space-6); text-align: center;
  display: flex; flex-direction: column; align-items: center; gap: var(--space-3);
}
.empty-state-title { font-size: var(--fs-panel-title); font-weight: 600; color: var(--text-primary); }
.empty-state-desc { font-size: var(--fs-body); color: var(--text-secondary); max-width: 560px; text-wrap: balance; }
.err-inline { font-size: var(--fs-meta); color: var(--warning); display: flex; align-items: center; gap: var(--space-2); padding: var(--space-5); }
.toast {
  position: fixed; bottom: var(--space-7); right: var(--space-7); z-index: 1200;
  background: var(--bg-hover); color: var(--text-primary);
  border: 1px solid var(--line-strong); border-radius: var(--radius-control);
  padding: var(--space-4) var(--space-5); font-size: 12px;
  opacity: 0; pointer-events: none; transition: opacity 140ms ease-out;
}
.toast.toast-warn { border-color: var(--warning); color: var(--warning); }
.toast.show { opacity: 1; }
ol, ul { margin: var(--space-2) 0 0 var(--space-6); font-size: var(--fs-body); }
li { margin-bottom: var(--space-2); color: var(--text-secondary); }
.form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: var(--space-4); align-items: end; }
.field label { display: block; font-size: var(--fs-meta); color: var(--text-secondary); margin-bottom: var(--space-2); }
.field input, .field select { width: 100%; }
footer.foot {
  border-top: 1px solid var(--border-subtle); padding-top: var(--space-5); margin-top: auto;
  color: var(--text-secondary); font-size: var(--fs-meta); display: flex; justify-content: space-between; flex-wrap: wrap; gap: var(--space-2);
}
/* Stock Deep-Dive Drawer */
.drawer-mask { position: fixed; inset: 0; background: var(--mask-scrim); z-index: 900; display: none; }
.drawer-mask.open { display: block; }
.drawer {
  position: fixed; top: 0; right: 0; width: min(560px, 100%); height: 100vh;
  background: var(--bg-panel); color: var(--text-primary); border-left: 1px solid var(--line-strong); z-index: 950;
  transform: translateX(100%); transition: transform 160ms ease-out; display: flex; flex-direction: column;
}
.drawer.open { transform: translateX(0); }
.drawer-head {
  padding: var(--space-5) var(--space-6); border-bottom: 1px solid var(--border);
  display: flex; justify-content: space-between; align-items: center; gap: var(--space-4);
}
.drawer-body { padding: var(--space-5) var(--space-6) var(--space-8); overflow-y: auto; flex: 1; }
/* Tabs & Sub-navigation */
.tabs {
  display: flex; gap: var(--space-2); border-bottom: 1px solid var(--border);
  margin-bottom: var(--space-5); overflow-x: auto; scrollbar-width: none;
}
.tabs::-webkit-scrollbar { display: none; }
.tab-btn, a.tab-link {
  height: var(--control-height-lg); padding: 0 var(--space-5); background: transparent; color: var(--text-secondary);
  border: 0; border-bottom: 2px solid transparent; font-size: 13px; font-weight: 500;
  text-decoration: none; white-space: nowrap; display: inline-flex; align-items: center;
  transition: color 140ms ease-out, border-color 140ms ease-out;
}
.tab-btn:hover, a.tab-link:hover { color: var(--text-primary); }
.tab-btn.active, a.tab-link.active { color: var(--text-primary); border-bottom-color: var(--text-primary); font-weight: 600; }
.tab-pane { display: none; }
.tab-pane.active { display: block; }
/* Quick-jump anchors */
.anchor-bar {
  display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2);
  margin-bottom: var(--space-4); padding: var(--space-4) var(--space-5);
  background: var(--bg-panel); border: 1px solid var(--border); border-radius: var(--radius-panel);
}
.anchor-label { font-size: var(--fs-meta); color: var(--text-secondary); font-weight: 500; margin-right: var(--space-2); }
.anchor-pill {
  display: inline-flex; align-items: center; height: 24px; padding: 0 var(--space-4);
  border-radius: var(--radius-tag); font-size: var(--fs-meta); font-weight: 500;
  color: var(--text-secondary); background: var(--bg-page); border: 1px solid var(--border-subtle);
  text-decoration: none; transition: color 140ms ease-out, border-color 140ms ease-out;
}
.anchor-pill:hover { color: var(--text-primary); border-color: var(--line-strong); }
/* Collapsible panels */
details.fold-card {
  background: var(--bg-panel); color: var(--text-primary); border: 1px solid var(--border);
  border-radius: var(--radius-panel); margin-bottom: var(--space-4); overflow: hidden;
}
details.fold-card > summary {
  list-style: none; padding: var(--space-4) var(--space-6); display: flex; align-items: center;
  justify-content: space-between; gap: var(--space-4); font-size: var(--fs-panel-title); font-weight: 600; user-select: none;
}
details.fold-card > summary::-webkit-details-marker { display: none; }
details.fold-card > summary .fold-left { display: inline-flex; align-items: center; gap: var(--space-2); }
details.fold-card > summary .hint { white-space: nowrap; flex-shrink: 0; }
details.fold-card > summary .fold-arrow { display: inline-block; font-size: 10px; color: var(--text-secondary); transition: transform 140ms ease-out; }
details.fold-card[open] > summary .fold-arrow { transform: rotate(90deg); color: var(--text-primary); }
details.fold-card[open] > summary { border-bottom: 1px solid var(--border-subtle); }
details.fold-card .fold-body { padding: var(--space-5) var(--space-6); }
.scroll-target { scroll-margin-top: 56px; }
/* Flat Risk-Reward Ladder */
.rladder { margin-top: var(--space-2); padding: var(--space-4); background: var(--bg-page); border: 1px solid var(--border-subtle); border-radius: var(--radius-control); }
.rladder-track { position: relative; height: 4px; background: var(--border); border-radius: var(--radius-tag); margin: var(--space-2) 0; }
.rladder-mark { position: absolute; top: -4px; width: 2px; height: 12px; background: var(--text-secondary); transform: translateX(-50%); }
.rladder-mark.m-stop { background: var(--down); }
.rladder-mark.m-entry { background: var(--text-primary); }
.rladder-mark.m-lock { background: var(--accent); }
.rladder-mark.m-live { top: -5px; width: 6px; height: 14px; border-radius: 2px; background: var(--up); }
.rladder-labels { display: flex; justify-content: space-between; font-size: var(--fs-meta); color: var(--text-secondary); font-variant-numeric: tabular-nums; gap: var(--space-2); }
.inline-stop { display: inline-flex; align-items: center; gap: var(--space-2); margin-top: var(--space-2); }
.inline-stop input { width: 76px; height: 26px; padding: 0 var(--space-2); font-size: 11.5px; font-family: var(--font-num); }
/* Command Palette (Cmd+K) */
.cmdk-mask { position: fixed; inset: 0; background: var(--mask-scrim); z-index: 1100; display: none; align-items: flex-start; justify-content: center; padding-top: 12vh; }
.cmdk-mask.open { display: flex; }
.cmdk-box {
  width: min(540px, 92%); background: var(--bg-panel); border: 1px solid var(--line-strong);
  border-radius: var(--radius-modal); overflow: hidden;
}
.cmdk-box input {
  width: 100%; background: transparent; border: 0; border-bottom: 1px solid var(--border);
  color: var(--text-primary); font-size: 13.5px; padding: var(--space-5) var(--space-6); font-family: var(--font-ui);
}
.cmdk-box input:focus { outline: none; border-bottom-color: var(--accent); }
.cmdk-list { max-height: 320px; overflow-y: auto; padding: var(--space-2); }
.cmdk-item {
  width: 100%; text-align: left; background: transparent; border: 0;
  display: flex; justify-content: space-between; align-items: center;
  padding: var(--space-4) var(--space-5); border-radius: var(--radius-control); font-size: 12.5px;
  color: var(--text-primary); text-decoration: none; font-family: var(--font-ui);
}
.cmdk-item:hover { background: var(--bg-hover); color: var(--accent-hover); }
.rs-pill {
  display: inline-block; min-width: 30px; text-align: center; padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-tag); font-family: var(--font-num); font-weight: 600; font-size: 11px; font-variant-numeric: tabular-nums;
}
.rs-hi { background: var(--up-bg); color: var(--up); }
.rs-mid { background: var(--accent-bg); color: var(--accent-text); }
.rs-lo { background: var(--bg-hover); color: var(--text-secondary); }
.star-btn {
  background: transparent; border: 0; font-size: 13px; color: var(--text-secondary);
  padding: var(--space-1) var(--space-2); border-radius: var(--radius-tag);
  display: inline-flex; align-items: center; justify-content: center;
}
.star-btn:hover { color: var(--text-primary); background: var(--bg-hover); }
.star-btn.pinned { color: var(--warning); }
.star-btn.pinned svg { fill: currentColor; }
/* Mobile Bottom Tab Bar (OKX App pattern for <= 768px, safe-area aware) */
.mob-nav { display: none; }
@media (max-width: 1080px) {
  .term-grid { grid-template-columns: 1fr; }
}
@media (max-width: 960px) {
  .topnav { flex-wrap: wrap; padding: var(--space-2) var(--space-4); gap: var(--space-2); }
  .nav-brand { border-right: 0; padding-right: 0; order: 1; }
  .btn.nav-menu-btn { display: inline-flex; order: 2; }
  .nav-search { order: 2; flex: 1 1 auto; justify-content: flex-end; min-width: 0; gap: var(--space-2); }
  .nav-links {
    display: none; order: 4; flex: 1 0 100%; flex-direction: column; align-items: stretch;
    border-top: 1px solid var(--border-subtle); padding: var(--space-2) 0;
  }
  .nav-links.open { display: flex; }
  .nav-links a { height: 44px; border-bottom: 0; border-left: 2px solid transparent; padding: 0 var(--space-4); }
  .nav-links a.active { border-bottom-color: transparent; border-left-color: var(--text-primary); }
  #mktCd { display: none; }
}
@media (max-width: 768px) {
  .page-wrap { padding: var(--space-4) var(--space-4) calc(76px + env(safe-area-inset-bottom, 0px)); }
  .toast { bottom: calc(68px + env(safe-area-inset-bottom, 0px)); right: var(--space-4); }
  .mob-nav {
    display: grid; grid-template-columns: repeat(5, 1fr);
    position: fixed; left: 0; right: 0; bottom: 0; z-index: 80;
    background: var(--bg-panel); border-top: 1px solid var(--border);
    padding-bottom: env(safe-area-inset-bottom, 0px);
  }
  .mob-nav a {
    height: 52px; display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 3px; text-decoration: none; color: var(--text-secondary); font-size: 11px; font-weight: 500;
  }
  .mob-nav a.active { color: var(--text-primary); font-weight: 600; }
  .mob-nav svg { width: 16px; height: 16px; }
}
@media (max-width: 640px) {
  .hdr-right { width: 100%; }
  .nav-cmdk-btn { display: none; }
  .kpi-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .kpi-cell { padding: var(--space-4); }
  .kpi-val { font-size: 14.5px; }
  .grid-2, .callouts { grid-template-columns: 1fr; }
  .drawer { width: 100%; }
  .nav-search input { width: 92px; }
  .mkt-et-hide { display: none; }
  .btn, .btn-xs, .seg-btn, .copy-btn, .star-btn, .ticker { position: relative; }
  .btn::after, .btn-xs::after, .seg-btn::after, .copy-btn::after, .star-btn::after, .ticker::after {
    content: ""; position: absolute; inset: -6px 0;
  }
}
"""
)
