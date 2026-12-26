"""HTML, CSS, and browser script for the local GoalPilot workspace."""

from __future__ import annotations


LOCAL_PAGE_HTML = r'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GoalPilot Local · 本地工作区</title>
<style>
:root {
  --bg: #f4f6f8;
  --surface: #ffffff;
  --surface-soft: #f8fafc;
  --ink: #14212b;
  --muted: #5c6b78;
  --line: #d9e1e8;
  --navy: #12384a;
  --teal: #0f766e;
  --teal-soft: #e6f5f2;
  --blue: #2563eb;
  --blue-soft: #eef4ff;
  --green: #15803d;
  --green-soft: #ecfdf3;
  --amber: #b45309;
  --amber-soft: #fff7e6;
  --red: #b42318;
  --red-soft: #fef0ef;
  --shadow: 0 8px 24px rgba(18, 56, 74, 0.08);
  --radius: 16px;
}

* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body { margin: 0; padding: 0; max-width: 100%; overflow-x: hidden; }
body {
  background: var(--bg);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
    "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  line-height: 1.5;
  font-size: 14px;
}
button, input { font: inherit; }
button { cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: 0.52; }
a { color: inherit; }
h1, h2, h3, p { margin: 0; }
ul { margin: 0; padding-left: 18px; }

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px 12px;
  background: linear-gradient(135deg, #12384a 0%, #0f5c63 100%);
  color: #fff;
}
.brand { display: flex; align-items: center; gap: 12px; min-width: 0; }
.brand-mark {
  width: 40px;
  height: 40px;
  flex: 0 0 40px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: rgba(255, 255, 255, 0.16);
  border: 1px solid rgba(255, 255, 255, 0.28);
  font-weight: 800;
  letter-spacing: 0.04em;
}
.brand h1 { font-size: 18px; line-height: 1.2; }
.brand p { color: rgba(255, 255, 255, 0.78); font-size: 12px; margin-top: 2px; }
.top-actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 12px;
  font-weight: 650;
  white-space: nowrap;
}
.badge-local { background: rgba(255, 255, 255, 0.14); border-color: rgba(255, 255, 255, 0.28); color: #fff; }
.badge-draft { background: var(--blue-soft); border-color: #bfd3ff; color: var(--blue); }
.badge-saved { background: var(--green-soft); border-color: #a7e3bd; color: var(--green); }
.badge-gap { background: var(--amber-soft); border-color: #f2cf93; color: var(--amber); }
.badge-ok { background: var(--teal-soft); border-color: #a9ddd7; color: var(--teal); }
.badge-rejected { background: var(--red-soft); border-color: #f2b8b2; color: var(--red); }
.legacy-link {
  display: inline-flex;
  align-items: center;
  padding: 6px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
  border: 1px solid rgba(255, 255, 255, 0.32);
  color: #fff;
  text-decoration: none;
  font-size: 12px;
  font-weight: 650;
}
.legacy-link:hover { background: rgba(255, 255, 255, 0.2); }

.capacity-bar {
  position: sticky;
  top: 0;
  z-index: 30;
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  padding: 9px 20px;
  background: rgba(255, 255, 255, 0.96);
  border-bottom: 1px solid var(--line);
  backdrop-filter: blur(8px);
}
.capacity-title { font-weight: 800; color: var(--navy); }
.capacity-metrics { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.metric {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 8px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--muted);
  font-size: 12px;
}
.metric strong { color: var(--ink); font-size: 14px; }
.metric.gap.has-gap { background: var(--amber-soft); border-color: #f0c77e; color: var(--amber); }
.metric.gap.has-gap strong { color: var(--amber); }
.capacity-state { margin-left: auto; font-size: 12px; color: var(--muted); font-weight: 650; }

.workspace {
  display: grid;
  grid-template-columns: minmax(250px, 310px) minmax(0, 1fr) minmax(280px, 350px);
  gap: 16px;
  align-items: start;
  max-width: 1680px;
  margin: 0 auto;
  padding: 16px 20px 28px;
}
.panel {
  min-width: 0;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 16px;
}
.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 14px;
}
.panel-head h2 { font-size: 16px; color: var(--navy); }
.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin: 16px 0 8px;
}
.section-head h3 { font-size: 14px; color: var(--navy); }

.field { display: flex; flex-direction: column; gap: 5px; margin-bottom: 12px; min-width: 0; }
.field label { font-size: 12px; font-weight: 700; color: var(--muted); }
.field input {
  width: 100%;
  min-width: 0;
  padding: 9px 10px;
  border: 1px solid #c7d2dc;
  border-radius: 10px;
  background: #fff;
  color: var(--ink);
  outline: none;
}
.field input:focus { border-color: var(--teal); box-shadow: 0 0 0 3px rgba(15, 118, 110, 0.12); }
.field-row { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0; }
.field-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 5px; }
.field-head label { font-size: 12px; font-weight: 700; color: var(--muted); }
.busy-list { display: flex; flex-direction: column; gap: 8px; }
.busy-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  gap: 6px;
  padding: 8px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface-soft);
}
.busy-row input { padding: 7px 8px; border: 1px solid #c7d2dc; border-radius: 8px; width: 100%; min-width: 0; }
.busy-row .busy-label { grid-column: 1 / 3; }
.busy-row .remove-busy {
  align-self: end;
  padding: 6px 8px;
  border: 1px solid #e7c2be;
  border-radius: 8px;
  background: #fff;
  color: var(--red);
  font-size: 12px;
}
.link-btn {
  border: 0;
  background: transparent;
  color: var(--teal);
  font-size: 12px;
  font-weight: 750;
  padding: 2px 4px;
}
.form-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 38px;
  padding: 8px 12px;
  border-radius: 10px;
  border: 1px solid #c7d2dc;
  background: #fff;
  color: var(--ink);
  font-weight: 700;
  text-align: center;
}
.btn:hover:not(:disabled) { background: var(--surface-soft); }
.btn.primary { background: var(--teal); border-color: var(--teal); color: #fff; }
.btn.primary:hover:not(:disabled) { background: #0b625b; }
.btn.warn { border-color: #efc37c; background: var(--amber-soft); color: var(--amber); }
.btn.danger { border-color: #e7b1ab; background: var(--red-soft); color: var(--red); }
.boundary-note, .small-note {
  margin-top: 12px;
  color: var(--muted);
  font-size: 12px;
  overflow-wrap: anywhere;
}

.notice {
  margin: 10px 0;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid #c8d8e6;
  background: #f2f8fc;
  color: #23465b;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.notice.error { border-color: #efb9b3; background: var(--red-soft); color: var(--red); }
.notice.warn { border-color: #efc987; background: var(--amber-soft); color: var(--amber); }
.notice.ok { border-color: #a9ddb9; background: var(--green-soft); color: var(--green); }
.notice strong { display: block; margin-bottom: 2px; }
.notice ul { margin-top: 4px; }

.plan-surface {
  min-width: 0;
  border-radius: 14px;
  padding: 12px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
}
.plan-surface.draft { border: 2px dashed var(--blue); background: #f8fbff; }
.plan-surface.draft.rejected { border-color: var(--red); background: #fff9f8; }
.plan-surface.saved { border: 2px solid var(--green); background: #f7fdf9; }
.plan-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.plan-title { font-size: 15px; font-weight: 800; color: var(--navy); }
.plan-subtitle { font-size: 12px; color: var(--muted); margin-top: 2px; overflow-wrap: anywhere; }
.saved-stamp {
  padding: 4px 8px;
  border-radius: 8px;
  background: var(--green-soft);
  border: 1px solid #a7e3bd;
  color: var(--green);
  font-size: 12px;
  font-weight: 700;
}
.week-grid { display: flex; flex-direction: column; gap: 8px; }
.week-day {
  display: grid;
  grid-template-columns: 86px minmax(0, 1fr);
  gap: 10px;
  padding: 9px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #fff;
}
.day-label { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.day-label strong { color: var(--navy); font-size: 13px; }
.day-label span { color: var(--muted); font-size: 12px; }
.day-label em { color: var(--teal); font-size: 11px; font-style: normal; font-weight: 700; }
.day-track { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.timeline-chip, .available-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  width: fit-content;
  max-width: 100%;
  padding: 4px 8px;
  border-radius: 8px;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.timeline-chip.busy { background: #eef1f4; border: 1px dashed #aebbc7; color: #50606e; }
.available-chip { background: var(--teal-soft); border: 1px solid #b4e0db; color: var(--teal); }
.block-card {
  padding: 8px 10px;
  border: 1px solid #cfe0f6;
  border-left: 4px solid var(--teal);
  border-radius: 10px;
  background: #f8fbff;
  min-width: 0;
}
.block-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.block-head strong { color: var(--navy); font-size: 13px; }
.block-head span { color: var(--muted); font-size: 12px; }
.reason-list { margin-top: 4px; padding-left: 16px; color: var(--muted); font-size: 11.5px; }
.reason-list li { margin: 1px 0; overflow-wrap: anywhere; }
.empty-state { padding: 18px 10px; text-align: center; color: var(--muted); }

.options-list { display: flex; flex-direction: column; gap: 10px; }
.option-card {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 8px;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #fff;
  min-width: 0;
  cursor: pointer;
}
.option-card.selected { border-color: var(--teal); box-shadow: 0 0 0 2px rgba(15, 118, 110, 0.12); }
.option-card input { margin-top: 4px; accent-color: var(--teal); }
.option-body { min-width: 0; }
.option-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
.option-head strong { color: var(--navy); font-size: 13px; }
.option-rationale { color: var(--muted); font-size: 12px; margin: 4px 0; overflow-wrap: anywhere; }
.option-stats { color: var(--teal); font-size: 11.5px; font-weight: 700; }
.option-blocks { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.option-block-chip {
  padding: 2px 6px;
  border-radius: 6px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--muted);
  font-size: 11px;
}
.gap-card {
  padding: 12px;
  border: 1px solid #efc987;
  border-radius: 12px;
  background: var(--amber-soft);
  color: var(--amber);
}
.gap-card strong { display: block; font-size: 14px; margin-bottom: 4px; }
.gap-card p { margin-top: 4px; overflow-wrap: anywhere; }
.option-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 12px; }
.plan-card {
  padding: 10px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  overflow-wrap: anywhere;
}
.plan-card.saved { border: 2px solid var(--green); background: var(--green-soft); }
.plan-card.empty { color: var(--muted); font-size: 12px; }
.saved-title { color: var(--green); font-weight: 800; font-size: 13px; }
.saved-meta { color: var(--muted); font-size: 12px; margin-top: 3px; }
.saved-plan-line { color: var(--ink); font-size: 12px; margin-top: 5px; }
.record-list { display: flex; flex-direction: column; gap: 6px; }
.record-item {
  padding: 8px 9px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: #fff;
  font-size: 12px;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.record-item strong { color: var(--ink); }

.view-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 8px 20px;
  background: var(--surface);
  border-bottom: 1px solid var(--line);
}
.view-tab {
  min-width: 0;
  padding: 8px 14px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface-soft);
  color: var(--muted);
  font-weight: 700;
}
.view-tab.active { background: var(--teal-soft); border-color: #a9ddd7; color: var(--teal); }
.view-tab:focus-visible, .mode-btn:focus-visible, .btn:focus-visible, .link-btn:focus-visible {
  outline: 3px solid rgba(15, 118, 110, 0.35);
  outline-offset: 2px;
}
.product-view { max-width: 1680px; margin: 0 auto; padding: 16px 20px 28px; min-width: 0; }
.view-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.view-head h2 { font-size: 18px; color: var(--navy); }
.view-body { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr)); gap: 14px; align-items: start; }
.view-card { min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow); padding: 14px; }
.view-card h3 { font-size: 14px; color: var(--navy); margin-bottom: 8px; }
.stage-card, .coach-card { min-width: 0; }
.stage-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.stage-meta { color: var(--muted); font-size: 12px; margin: 4px 0 8px; overflow-wrap: anywhere; }
.stage-progress { font-weight: 700; color: var(--navy); margin-bottom: 6px; overflow-wrap: anywhere; }
.stage-milestones { margin: 0 0 8px; }
.week-card { min-width: 0; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-soft); padding: 10px; margin-top: 8px; }
.week-card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.week-day-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr)); gap: 6px; margin-top: 8px; }
.week-day-cell { min-width: 0; border: 1px solid var(--line); border-radius: 10px; padding: 8px; background: var(--surface); overflow-wrap: anywhere; }
.mode-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface-soft);
}
.mode-btn {
  min-width: 0;
  padding: 5px 12px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  color: var(--muted);
  font-weight: 700;
  font-size: 12px;
}
.mode-btn.active { background: var(--teal-soft); border-color: #a9ddd7; color: var(--teal); }
.day-list { display: grid; gap: 10px; }
.day-card { min-width: 0; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-soft); padding: 10px; }
.day-card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.day-card-body { display: grid; gap: 6px; margin-top: 6px; }
.week-summary-grid { display: grid; gap: 10px; }
.week-summary-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.block-chip-row { display: flex; flex-wrap: wrap; gap: 6px; }
.block-flags { display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.status-note { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
.coach-grid { display: grid; gap: 14px; }
.coach-list { display: grid; gap: 8px; }
.coach-item { min-width: 0; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft); padding: 8px 10px; overflow-wrap: anywhere; }
.coach-item-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.plan-meta-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 140px), 1fr)); gap: 6px; margin: 6px 0; }
.unified-stack { display: grid; gap: 14px; margin-top: 14px; }
.unified-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr)); gap: 8px; }
.unified-metric { border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft); padding: 8px 10px; min-width: 0; }
.unified-metric span { display: block; color: var(--muted); font-size: 12px; }
.unified-metric strong { display: block; color: var(--navy); font-size: 16px; overflow-wrap: anywhere; }
.unified-task-row { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(84px, 0.5fr) minmax(180px, 1fr); gap: 6px; margin-bottom: 6px; }
.unified-task-row .task-id-label { grid-column: 1 / -1; }
.unified-task-row input { padding: 7px 8px; border: 1px solid #c7d2dc; border-radius: 8px; min-width: 0; width: 100%; }
.unified-block { border: 1px solid var(--line); border-radius: 9px; background: #fff; padding: 7px 9px; font-size: 12px; overflow-wrap: anywhere; }
.unified-layer { display: grid; gap: 6px; margin-top: 8px; }
.mode-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 20px;
  background: var(--surface);
  border-bottom: 1px solid var(--line);
}
.mode-strip-label { font-size: 12px; font-weight: 800; color: var(--navy); }
.mode-pill {
  display: inline-flex;
  align-items: center;
  min-width: 0;
  max-width: 100%;
  padding: 4px 9px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 12px;
  font-weight: 700;
  overflow-wrap: anywhere;
}
.mode-pill.mode-actual { border-color: #a9ddd7; background: var(--teal-soft); color: var(--teal); }
.mode-pill.mode-warn { border-color: #f0c77e; background: var(--amber-soft); color: var(--amber); }
.unified-demo-card { margin-top: 14px; }
.unified-demo-steps { list-style: none; display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; margin: 10px 0 0; padding: 0; }
.unified-demo-step {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-soft);
  padding: 10px;
  overflow-wrap: anywhere;
}
.unified-demo-step.active { border-color: var(--teal); background: var(--teal-soft); box-shadow: 0 0 0 2px rgba(15, 118, 110, 0.12); }
.unified-demo-step.done { border-color: #a7e3bd; }
.unified-demo-step p { margin-top: 4px; font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
.unified-demo-step p strong { color: var(--ink); }
.unified-demo-status { margin-top: 8px; padding: 8px 10px; border: 1px dashed var(--line); border-radius: 10px; color: var(--muted); overflow-wrap: anywhere; }
.unified-compare-card { grid-column: 1 / -1; margin-top: 0; overflow: hidden; }
.unified-compare-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; align-items: start; }
.unified-compare-col { min-width: 0; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-soft); padding: 10px; overflow-wrap: anywhere; }
.unified-compare-col h4 { margin: 0 0 6px; font-size: 13px; color: var(--navy); }
.unified-compare-row { margin-top: 5px; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.unified-compare-row strong { color: var(--ink); }
.unified-changes { margin-top: 12px; }
.unified-change {
  min-width: 0;
  border: 1px solid #f0c77e;
  border-left: 4px solid var(--amber);
  border-radius: 10px;
  background: #fffaf0;
  padding: 9px;
  margin-top: 8px;
  overflow-wrap: anywhere;
}
.unified-change strong { color: var(--navy); }
.basis-details { margin-top: 7px; border-top: 1px dashed var(--line); padding-top: 6px; max-width: 100%; }
.basis-details summary { cursor: pointer; color: var(--teal); font-weight: 750; font-size: 12px; overflow-wrap: anywhere; }
.basis-row { margin-top: 4px; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.unified-next-step { margin-top: 8px; padding: 9px; border: 1px solid #a9ddd7; border-radius: 10px; background: var(--teal-soft); color: var(--teal); font-weight: 700; overflow-wrap: anywhere; }
.unified-evidence { margin-top: 14px; }
.unified-evidence > summary { cursor: pointer; font-weight: 800; color: var(--navy); overflow-wrap: anywhere; }
.unified-evidence-body { display: grid; gap: 8px; margin-top: 10px; }
summary:focus-visible, [tabindex]:focus-visible, .view-tab:focus-visible, .mode-btn:focus-visible, .btn:focus-visible, .link-btn:focus-visible {
  outline: 3px solid rgba(15, 118, 110, 0.42);
  outline-offset: 2px;
}

.mobile-nav { display: none; }

@media (max-width: 1100px) and (min-width: 821px) {
  .workspace { grid-template-columns: minmax(230px, 280px) minmax(0, 1fr); }
  .panel-options { grid-column: 1 / -1; }
}

@media (max-width: 820px) {
  .topbar { padding: 12px; align-items: flex-start; }
  .brand-mark { width: 34px; height: 34px; flex-basis: 34px; }
  .brand h1 { font-size: 16px; }
  .top-actions { gap: 6px; }
  .badge-local { display: none; }
  .capacity-bar { padding: 8px 12px; gap: 6px; }
  .capacity-title { width: 100%; font-size: 12px; }
  .capacity-state { margin-left: 0; width: 100%; }
  .view-nav { padding: 8px 12px; }
  .mode-strip { padding: 8px 12px; }
  .product-view { padding: 12px 12px 88px; }
  .workspace { display: block; padding: 12px 12px 88px; }
  .panel { display: none; margin-bottom: 12px; padding: 14px; }
  .panel.is-mobile-active { display: block; }
  .panel-options { grid-column: auto; }
  .mobile-nav {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
    position: fixed;
    z-index: 50;
    left: 0;
    right: 0;
    bottom: 0;
    padding: 8px 10px calc(8px + env(safe-area-inset-bottom, 0px));
    background: rgba(255, 255, 255, 0.98);
    border-top: 1px solid var(--line);
    box-shadow: 0 -6px 20px rgba(18, 56, 74, 0.1);
  }
  .mobile-nav button {
    min-width: 0;
    padding: 10px 6px;
    border: 1px solid transparent;
    border-radius: 10px;
    background: transparent;
    color: var(--muted);
    font-weight: 750;
  }
  .mobile-nav button.active { background: var(--teal-soft); border-color: #a9ddd7; color: var(--teal); }
  .option-actions { grid-template-columns: 1fr; }
  .unified-compare-grid { grid-template-columns: minmax(0, 1fr); }
}

@media (max-width: 440px) {
  .week-day { grid-template-columns: 1fr; gap: 6px; }
  .day-label { flex-direction: row; align-items: baseline; gap: 6px; flex-wrap: wrap; }
  .field-row { grid-template-columns: 1fr; }
  .busy-row { grid-template-columns: 1fr; }
  .busy-row .busy-label { grid-column: auto; }
  .busy-row .remove-busy { justify-self: start; }
  .option-actions { grid-template-columns: 1fr; }
  .form-actions .btn { width: 100%; }
  .lock-row { align-items: flex-start; }
  .view-head { flex-direction: column; align-items: stretch; }
  .view-tab { flex: 1 1 auto; text-align: center; }
  .unified-task-row { grid-template-columns: 1fr; }
  .unified-compare-grid { grid-template-columns: minmax(0, 1fr); }
  .unified-demo-steps { grid-template-columns: minmax(0, 1fr); }
  .mode-pill { width: 100%; }
  .unified-compare-col { padding: 9px; }
}
</style>
</head>
<body>
<header class="topbar">
  <div class="brand">
    <div class="brand-mark" aria-hidden="true">GP</div>
    <div>
      <h1>GoalPilot Local</h1>
      <p>本地工作区 · 最短完整流程</p>
    </div>
  </div>
  <div class="top-actions">
    <span class="badge badge-local">仅 127.0.0.1 · 不联网</span>
  </div>
</header>

<nav class="view-nav" role="tablist" aria-label="产品视图">
  <button type="button" class="view-tab active" role="tab" id="viewTabPlan" data-view="plan" aria-controls="view-plan" aria-selected="true" tabindex="0">规划页</button>
  <button type="button" class="view-tab" role="tab" id="viewTabGoals" data-view="goals" aria-controls="view-goals" aria-selected="false" tabindex="-1">长期目标页</button>
  <button type="button" class="view-tab" role="tab" id="viewTabCoach" data-view="coach" aria-controls="view-coach" aria-selected="false" tabindex="-1">教练页</button>
  <button type="button" class="view-tab" role="tab" id="viewTabUnified" data-view="unified" aria-controls="view-unified" aria-selected="false" tabindex="-1">统一四周页</button>
</nav>

<section class="mode-strip" id="globalModeStrip" aria-label="当前运行模式" role="status" aria-live="polite">
  <span class="mode-strip-label">当前模式</span>
  <span class="mode-pill mode-actual" id="modeDataBadge" data-mode-label="data">离线合成数据</span>
  <span class="mode-pill" id="modeExecutionBadge" data-mode-label="execution">重排待加载</span>
  <span class="mode-pill" id="modeModelBadge" data-mode-label="model">模型调用 0 次（非真实模型）</span>
  <span class="mode-pill" id="modeMemoryBadge" data-mode-label="memory">记忆待加载</span>
</section>

<section class="capacity-bar" id="capacityBar" aria-live="polite">
  <div class="capacity-title">容量状态</div>
  <div class="capacity-metrics">
    <span class="metric">需求 <strong id="metricDemand">--</strong> 分钟</span>
    <span class="metric">可用 <strong id="metricCapacity">--</strong> 分钟</span>
    <span class="metric gap" id="metricGapWrap">缺口 <strong id="metricGap">--</strong> 分钟</span>
  </div>
  <div class="capacity-state" id="capacityState">等待加载</div>
</section>

<main class="workspace" id="view-plan" data-view-panel="plan" role="tabpanel" aria-labelledby="viewTabPlan">
  <section class="panel panel-input is-mobile-active" data-panel="input" id="panel-input" aria-labelledby="input-title">
    <div class="panel-head">
      <h2 id="input-title">本地工作区</h2>
      <span class="badge">手动启停</span>
    </div>
    <form id="planForm" novalidate>
      <div class="field">
        <label for="goalInput">目标</label>
        <input id="goalInput" name="goal" type="text" maxlength="120" autocomplete="off" placeholder="例如：完成本周面试准备与毕设推进">
      </div>
      <div class="field-row">
        <div class="field">
          <label for="minutesInput">总时长（分钟）</label>
          <input id="minutesInput" name="total_minutes" type="number" min="1" step="1" inputmode="numeric" placeholder="300">
        </div>
        <div class="field">
          <label for="deadlineInput">截止时间</label>
          <input id="deadlineInput" name="deadline" type="datetime-local">
        </div>
      </div>
      <div class="field">
        <div class="field-head">
          <label>忙碌时段</label>
          <button type="button" id="addBusyBtn" class="link-btn">+ 添加忙碌时段</button>
        </div>
        <div id="busyList" class="busy-list"></div>
      </div>
      <div class="form-actions">
        <button type="submit" class="btn primary">生成草案</button>
        <button type="button" id="newLocalBtn" class="btn">新建本地草案</button>
        <button type="button" id="loadSampleBtn" class="btn">可行示例</button>
        <button type="button" id="loadGapSampleBtn" class="btn warn">600/420/180 缺口示例</button>
      </div>
      <p id="formSourceHint" class="small-note" aria-live="polite"></p>
    </form>
    <div id="formError" class="notice error" hidden></div>
    <p class="boundary-note">仅在本机运行，不联网、不上传、不接真实日历、不读取个人数据。已保存状态写入仓库外本地文件；示例只读。</p>
  </section>

  <section class="panel panel-week" data-panel="week" id="panel-week" aria-labelledby="week-title">
    <div class="panel-head">
      <h2 id="week-title">计划时间轴</h2>
      <div class="mode-toggle" role="group" aria-label="计划视图切换">
        <button type="button" class="mode-btn" id="planModeDay" data-plan-mode="day" aria-pressed="false">日视图</button>
        <button type="button" class="mode-btn active" id="planModeWeek" data-plan-mode="week" aria-pressed="true">周视图</button>
      </div>
      <span id="viewModeBadge" class="badge">等待加载</span>
    </div>
    <div id="planSurface" class="plan-surface">
      <div class="plan-head">
        <div>
          <div id="planTitle" class="plan-title">等待生成</div>
          <div id="planSubtitle" class="plan-subtitle">输入目标、时长、截止时间与忙碌时段后生成草案。</div>
        </div>
        <div id="savedStamp" class="saved-stamp" hidden></div>
      </div>
      <div id="planNotice" class="notice" hidden></div>
      <div id="weekGrid" class="week-grid"></div>
    </div>
  </section>

  <section class="panel panel-options" data-panel="options" id="panel-options" aria-labelledby="options-title">
    <div class="panel-head">
      <h2 id="options-title">方案对比</h2>
      <span id="optionCountBadge" class="badge">0 个方案</span>
    </div>
    <div id="optionsList" class="options-list"></div>
    <div id="optionActions" class="option-actions">
      <button type="button" id="confirmBtn" class="btn primary" hidden disabled>确认并保存</button>
      <button type="button" id="copyExampleBtn" class="btn primary" hidden disabled>复制为本地草案</button>
      <button type="button" id="rejectBtn" class="btn" disabled>拒绝提案</button>
    </div>
    <div id="draftHint" class="small-note"></div>

    <div class="section-head">
      <h3>已保存计划</h3>
      <span>
        <button type="button" id="viewDraftBtn" class="link-btn" hidden>查看当前草案</button>
        <button type="button" id="viewSavedBtn" class="link-btn" hidden>在周览查看</button>
      </span>
    </div>
    <div id="savedCard" class="plan-card empty">尚无已保存计划</div>

    <div class="section-head">
      <h3>方案记录</h3>
    </div>
    <div id="recordList" class="record-list"></div>

    <div class="section-head">
      <h3>冲突重排与提案</h3>
    </div>
    <div class="plan-card">
      <p class="small-note">在“已保存计划”中勾选要锁定的块，再添加新的忙碌时段生成重排提案。</p>
      <div class="field-row">
        <div class="field">
          <label for="conflictStart">新增忙碌开始</label>
          <input id="conflictStart" type="datetime-local">
        </div>
        <div class="field">
          <label for="conflictEnd">新增忙碌结束</label>
          <input id="conflictEnd" type="datetime-local">
        </div>
      </div>
      <div class="field">
        <label for="conflictLabel">新增忙碌标签</label>
        <input id="conflictLabel" type="text" maxlength="80" placeholder="例如：临时面试">
      </div>
      <div class="form-actions">
        <button type="button" id="replanBtn" class="btn primary">生成重排提案</button>
      </div>
      <div id="replanResult" class="small-note" aria-live="polite"></div>
    </div>

    <div class="section-head">
      <h3>记忆视图（合成）</h3>
    </div>
    <div id="memoryView" class="record-list"></div>
  </section>
</main>

<section class="product-view" id="view-goals" data-view-panel="goals" role="tabpanel" aria-labelledby="viewTabGoals" hidden>
  <div class="view-head">
    <div>
      <h2>长期目标 · 阶段与周汇总</h2>
      <p id="goalsSourceNote" class="small-note">等待加载本地目标数据。</p>
    </div>
    <span id="goalsSourceBadge" class="badge">等待加载</span>
  </div>
  <div id="goalsBody" class="view-body"></div>
</section>

<section class="product-view" id="view-coach" data-view-panel="coach" role="tabpanel" aria-labelledby="viewTabCoach" hidden>
  <div class="view-head">
    <div>
      <h2>教练视图 · 只读汇总</h2>
      <p class="small-note">只读汇总，不提供写入入口；任何写入请前往规划页确认流程。</p>
    </div>
    <span class="badge">只读</span>
  </div>
  <div id="coachBody" class="view-body"></div>
</section>

<section class="product-view" id="view-unified" data-view-panel="unified" role="tabpanel" aria-labelledby="viewTabUnified" hidden>
  <div class="view-head">
    <div>
      <h2>统一四周工作台 · 目标、记忆与协商</h2>
      <p id="unifiedSourceNote" class="small-note">等待加载四周统一状态。</p>
    </div>
    <span id="unifiedSourceBadge" class="badge">等待加载</span>
  </div>
  <section class="view-card unified-demo-card" id="unifiedDemoPanel" aria-labelledby="unifiedDemoTitle">
    <div class="stage-head">
      <h3 id="unifiedDemoTitle">三分钟演示（离线合成，可重置）</h3>
      <span class="badge">180 秒 · 4 步</span>
    </div>
    <p class="small-note">每步列出预期画面、操作与失败恢复路径；重置回到同一合成草案初始态，任务 ID 不漂移。全程离线脚本模式，不冒充真实模型。</p>
    <div class="form-actions">
      <button type="button" id="unifiedDemoResetBtn" class="btn" aria-controls="unifiedDemoStatus unifiedDemoSteps">重置演示</button>
      <button type="button" id="unifiedDemoNextBtn" class="btn primary" aria-controls="unifiedDemoStatus">下一步</button>
    </div>
    <div id="unifiedDemoStatus" class="unified-demo-status" role="status" aria-live="polite" tabindex="0">第 0/4 步：尚未开始。点击“下一步”执行 0–30 秒步骤；随时可重置。</div>
    <ol id="unifiedDemoSteps" class="unified-demo-steps" aria-label="三分钟演示四段步骤">
      <li class="unified-demo-step" data-demo-step="1" tabindex="0">
        <div class="coach-item-head"><strong>0–30 秒 · 四周拆解与锁定面试</strong><span class="badge">第 1 步</span></div>
        <p><strong>预期画面：</strong>统一四周页显示 4 周、4 个里程碑、12 个任务；w2-interview 的排程块标为已锁定，目标与排程对照可见。</p>
        <p><strong>操作：</strong>点击“重置演示”后点击“下一步”：加载可编辑合成草案并锁定模拟面试块。</p>
        <p><strong>失败恢复：</strong>若接口失败，点击“刷新四周状态”；若版本冲突，先重置演示再重试。锁定失败时确认 w2-interview 仍有未锁定排程块。</p>
      </li>
      <li class="unified-demo-step" data-demo-step="2" tabindex="0">
        <div class="coach-item-head"><strong>30–90 秒 · 减少 120 分钟并显式取舍</strong><span class="badge">第 2 步</span></div>
        <p><strong>预期画面：</strong>需求从 1260 降至 1140 分钟；锁定块保持不动，三角色离线协商给出移动差异与折叠依据。</p>
        <p><strong>操作：</strong>点击“下一步”：把 w4-thesis-draft 从 180 分钟改为 60 分钟，并以三角色离线协商生成取舍提案（3 次离线脚本调用）。</p>
        <p><strong>失败恢复：</strong>若重排阻断，按提示调整需求、截止或预算，或解锁后重新生成；不要静默压缩缺口。</p>
      </li>
      <li class="unified-demo-step" data-demo-step="3" tabindex="0">
        <div class="coach-item-head"><strong>90–140 秒 · 拒绝后主动重算</strong><span class="badge">第 3 步</span></div>
        <p><strong>预期画面：</strong>拒绝后计划不变；随后显式重新生成新提案，旧提案留在历史，不自动写入。</p>
        <p><strong>操作：</strong>点击“下一步”：拒绝当前提案，再主动重新生成；确认草案仍为 1140 分钟且未确认。</p>
        <p><strong>失败恢复：</strong>若提案已失效或版本不匹配，刷新状态并重新生成；若拒绝失败，先核对提案状态仍为待确认。</p>
      </li>
      <li class="unified-demo-step" data-demo-step="4" tabindex="0">
        <div class="coach-item-head"><strong>140–180 秒 · 校验确认与只读证据</strong><span class="badge">第 4 步</span></div>
        <p><strong>预期画面：</strong>显式确认后显示已确认计划；只读证据面板展开，列出模式、来源 ID、层级、校验结果与未验证项。</p>
        <p><strong>操作：</strong>点击“下一步”：确认当前提案并展开只读证据；完成状态仍标为未知，不冒充真实完成。</p>
        <p><strong>失败恢复：</strong>若确认冲突，重新生成提案后确认；若证据缺失，刷新状态并检查本地合成记录。</p>
      </li>
    </ol>
  </section>
  <div class="form-actions">
    <button type="button" id="unifiedLoadExampleBtn" class="btn primary">加载四周可行示例</button>
    <button type="button" id="unifiedLoadGapBtn" class="btn warn">加载缺口反例</button>
    <button type="button" id="unifiedCopyBtn" class="btn">复制为可编辑草案</button>
    <button type="button" id="unifiedRefreshBtn" class="btn">刷新四周状态</button>
  </div>
  <div id="unifiedNotice" class="notice" hidden></div>
  <div id="unifiedBody" class="view-body"></div>
  <div class="unified-stack">
    <section class="view-card" id="unifiedDraftEditor">
      <h3>可编辑四周草案</h3>
      <p class="small-note">改动保留相同任务 ID；示例预览只读，复制后才能编辑。刷新后由本地文件复核。</p>
      <form id="unifiedDraftForm" novalidate>
        <div class="field">
          <label for="unifiedGoalTitle">目标标题</label>
          <input id="unifiedGoalTitle" type="text" maxlength="120" autocomplete="off">
        </div>
        <div class="field">
          <label for="unifiedGoalDeadline">目标截止时间</label>
          <input id="unifiedGoalDeadline" type="datetime-local">
        </div>
        <div id="unifiedTaskFields"></div>
        <div class="form-actions">
          <button type="submit" id="unifiedSaveDraftBtn" class="btn primary">保存草案改动</button>
        </div>
      </form>
    </section>

    <section class="view-card" id="unifiedMemoryCard">
      <h3>分层记忆（合成）</h3>
      <div class="field">
        <label for="unifiedOwnerId">合成 owner ID（跨用户隔离）</label>
        <input id="unifiedOwnerId" type="text" maxlength="64" autocomplete="off" placeholder="synthetic-local-user">
      </div>
      <label class="small-note"><input id="unifiedMemoryEnabled" type="checkbox"> 启用 L0/L1/L2 分层记忆（关闭时不读取历史）</label>
      <div class="form-actions">
        <button type="button" id="unifiedApplyMemoryBtn" class="btn primary">应用记忆设置</button>
        <button type="button" id="unifiedSeedMemoryBtn" class="btn">初始化合成记忆</button>
      </div>
      <div id="unifiedMemoryBody" class="coach-list"></div>
    </section>

    <section class="view-card" id="unifiedNegotiationCard">
      <h3>重排与三角色协商</h3>
      <p class="small-note">常规重排显示规则路径且不调用模型；需要取舍才运行离线 planner / negotiator / validator。提案只有显式确认才写入计划。</p>
      <div class="field">
        <label for="unifiedBudgetTokens">本次协商 token 预算（设为 0 可复现超预算阻断）</label>
        <input id="unifiedBudgetTokens" type="number" min="0" step="1" value="12000">
      </div>
      <div class="form-actions">
        <button type="button" id="unifiedRoutineBtn" class="btn">常规重排（规则路径）</button>
        <button type="button" id="unifiedTradeoffBtn" class="btn primary">需要取舍（三角色）</button>
        <button type="button" id="unifiedRejectBtn" class="btn danger">拒绝提案</button>
        <button type="button" id="unifiedConfirmBtn" class="btn primary">显式确认提案</button>
      </div>
      <div id="unifiedProposalBody" class="coach-list"></div>
    </section>
  </div>
  <details class="view-card unified-evidence" id="unifiedEvidence" data-unified-evidence="read-only">
    <summary id="unifiedEvidenceSummary">只读证据与未验证项</summary>
    <div id="unifiedEvidenceBody" class="unified-evidence-body" aria-live="polite" tabindex="0">
      <div class="status-note">数据来源：离线合成四周作品集（非真实日历或个人数据）。</div>
      <div class="status-note">模型口径：仅离线确定性脚本；不联网、不读取凭据、不冒充真实模型。</div>
      <div class="status-note">只读边界：本面板不写计划；完成状态缺少执行证据时保持“未知”。</div>
    </div>
  </details>
  <p id="unifiedBoundary" class="small-note"></p>
</section>

<nav class="mobile-nav" aria-label="窄屏切换">
  <button type="button" data-tab="input" class="active">输入</button>
  <button type="button" data-tab="week">周览</button>
  <button type="button" data-tab="options">方案记录</button>
</nav>

<script>
(function () {
  "use strict";

  const DAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
  const state = {
    app: null,
    sample_input: null,
    gap_sample_input: null,
    draft: null,
    draft_source: null,
    form_source: "local",
    draft_rejected: false,
    saved: null,
    proposal: null,
    replan: null,
    revision: null,
    locked_block_ids: [],
    memory: null,
    memory_records: [],
    unified: null,
    last_error: null,
    state_file: null,
    state_warning: null,
    selectedOptionId: null,
    viewMode: "auto",
    mobileTab: "input",
    view: "plan",
    planMode: "week",
    demoStep: 0
  };
  let stateLoadSeq = 0;
  let stateMutationEpoch = 0;
  let lockRequestChain = Promise.resolve();
  let lockQueue = [];
  let lockQueueActive = false;
  let lockChainId = 0;
  let lockChainRevision = null;
  let lockChainPlanKey = null;

  const elements = {
    form: document.getElementById("planForm"),
    goal: document.getElementById("goalInput"),
    minutes: document.getElementById("minutesInput"),
    deadline: document.getElementById("deadlineInput"),
    busyList: document.getElementById("busyList"),
    addBusy: document.getElementById("addBusyBtn"),
    newLocal: document.getElementById("newLocalBtn"),
    loadSample: document.getElementById("loadSampleBtn"),
    loadGapSample: document.getElementById("loadGapSampleBtn"),
    formError: document.getElementById("formError"),
    formSourceHint: document.getElementById("formSourceHint"),
    capacityBar: document.getElementById("capacityBar"),
    copyExample: document.getElementById("copyExampleBtn"),
    metricDemand: document.getElementById("metricDemand"),
    metricCapacity: document.getElementById("metricCapacity"),
    metricGap: document.getElementById("metricGap"),
    metricGapWrap: document.getElementById("metricGapWrap"),
    capacityState: document.getElementById("capacityState"),
    viewModeBadge: document.getElementById("viewModeBadge"),
    planSurface: document.getElementById("planSurface"),
    planTitle: document.getElementById("planTitle"),
    planSubtitle: document.getElementById("planSubtitle"),
    savedStamp: document.getElementById("savedStamp"),
    planNotice: document.getElementById("planNotice"),
    weekGrid: document.getElementById("weekGrid"),
    optionCountBadge: document.getElementById("optionCountBadge"),
    optionsList: document.getElementById("optionsList"),
    confirmBtn: document.getElementById("confirmBtn"),
    rejectBtn: document.getElementById("rejectBtn"),
    draftHint: document.getElementById("draftHint"),
    savedCard: document.getElementById("savedCard"),
    viewDraftBtn: document.getElementById("viewDraftBtn"),
    viewSavedBtn: document.getElementById("viewSavedBtn"),
    recordList: document.getElementById("recordList"),
    conflictStart: document.getElementById("conflictStart"),
    conflictEnd: document.getElementById("conflictEnd"),
    conflictLabel: document.getElementById("conflictLabel"),
    replanBtn: document.getElementById("replanBtn"),
    replanResult: document.getElementById("replanResult"),
    memoryView: document.getElementById("memoryView"),
    planModeDay: document.getElementById("planModeDay"),
    planModeWeek: document.getElementById("planModeWeek"),
    goalsSourceBadge: document.getElementById("goalsSourceBadge"),
    goalsSourceNote: document.getElementById("goalsSourceNote"),
    goalsBody: document.getElementById("goalsBody"),
    coachBody: document.getElementById("coachBody"),
    unifiedSourceNote: document.getElementById("unifiedSourceNote"),
    unifiedSourceBadge: document.getElementById("unifiedSourceBadge"),
    modeDataBadge: document.getElementById("modeDataBadge"),
    modeExecutionBadge: document.getElementById("modeExecutionBadge"),
    modeModelBadge: document.getElementById("modeModelBadge"),
    modeMemoryBadge: document.getElementById("modeMemoryBadge"),
    unifiedDemoReset: document.getElementById("unifiedDemoResetBtn"),
    unifiedDemoNext: document.getElementById("unifiedDemoNextBtn"),
    unifiedDemoStatus: document.getElementById("unifiedDemoStatus"),
    unifiedDemoSteps: document.getElementById("unifiedDemoSteps"),
    unifiedLoadExample: document.getElementById("unifiedLoadExampleBtn"),
    unifiedLoadGap: document.getElementById("unifiedLoadGapBtn"),
    unifiedCopy: document.getElementById("unifiedCopyBtn"),
    unifiedRefresh: document.getElementById("unifiedRefreshBtn"),
    unifiedNotice: document.getElementById("unifiedNotice"),
    unifiedBody: document.getElementById("unifiedBody"),
    unifiedDraftForm: document.getElementById("unifiedDraftForm"),
    unifiedGoalTitle: document.getElementById("unifiedGoalTitle"),
    unifiedGoalDeadline: document.getElementById("unifiedGoalDeadline"),
    unifiedTaskFields: document.getElementById("unifiedTaskFields"),
    unifiedSaveDraft: document.getElementById("unifiedSaveDraftBtn"),
    unifiedOwnerId: document.getElementById("unifiedOwnerId"),
    unifiedMemoryEnabled: document.getElementById("unifiedMemoryEnabled"),
    unifiedApplyMemory: document.getElementById("unifiedApplyMemoryBtn"),
    unifiedSeedMemory: document.getElementById("unifiedSeedMemoryBtn"),
    unifiedMemoryBody: document.getElementById("unifiedMemoryBody"),
    unifiedRoutine: document.getElementById("unifiedRoutineBtn"),
    unifiedTradeoff: document.getElementById("unifiedTradeoffBtn"),
    unifiedBudgetTokens: document.getElementById("unifiedBudgetTokens"),
    unifiedReject: document.getElementById("unifiedRejectBtn"),
    unifiedConfirm: document.getElementById("unifiedConfirmBtn"),
    unifiedProposalBody: document.getElementById("unifiedProposalBody"),
    unifiedEvidence: document.getElementById("unifiedEvidence"),
    unifiedEvidenceBody: document.getElementById("unifiedEvidenceBody"),
    unifiedBoundary: document.getElementById("unifiedBoundary")
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function formatTimestamp(value) {
    if (!value) return "未知";
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return String(value);
    try {
      return new Intl.DateTimeFormat("zh-CN", {
        dateStyle: "medium",
        timeStyle: "medium",
        hour12: false
      }).format(parsed);
    } catch (error) {
      return parsed.toLocaleString();
    }
  }

  function dateFromWeekStart(weekStart, offset) {
    const parsed = new Date(String(weekStart) + "T00:00:00Z");
    parsed.setUTCDate(parsed.getUTCDate() + offset);
    return parsed;
  }

  function shortDate(parsed) {
    const month = String(parsed.getUTCMonth() + 1).padStart(2, "0");
    const day = String(parsed.getUTCDate()).padStart(2, "0");
    return month + "-" + day;
  }

  function isoDate(parsed) {
    const year = parsed.getUTCFullYear();
    const month = String(parsed.getUTCMonth() + 1).padStart(2, "0");
    const day = String(parsed.getUTCDate()).padStart(2, "0");
    return year + "-" + month + "-" + day;
  }

  function shortTime(iso) {
    return String(iso).slice(11, 16);
  }

  function blockId(block) {
    if (block && typeof block.block_id === "string" && block.block_id) return block.block_id;
    if (!block) return "";
    return String(block.task_id || "") + "@" + String(block.slot_id || "") + "@" + String(block.start || "");
  }

  function localInputValue(iso) {
    if (!iso) return "";
    return String(iso).slice(0, 16);
  }

  function addBusyRow(period) {
    const row = el("div", "busy-row");
    const start = el("input");
    start.type = "datetime-local";
    start.setAttribute("aria-label", "忙碌开始时间");
    start.value = localInputValue(period && period.start);
    const end = el("input");
    end.type = "datetime-local";
    end.setAttribute("aria-label", "忙碌结束时间");
    end.value = localInputValue(period && period.end);
    const label = el("input", "busy-label");
    label.type = "text";
    label.maxLength = 80;
    label.placeholder = "标签（如：面试）";
    label.setAttribute("aria-label", "忙碌标签");
    label.value = period && period.label ? period.label : "";
    const remove = el("button", "remove-busy", "删除");
    remove.type = "button";
    remove.addEventListener("click", function () {
      row.remove();
    });
    row.appendChild(start);
    row.appendChild(end);
    row.appendChild(remove);
    row.appendChild(label);
    elements.busyList.appendChild(row);
  }

  function fillForm(input, source) {
    const value = input || {};
    state.form_source = source === "example" ? "example" : "local";
    elements.goal.value = value.goal || "";
    elements.minutes.value = value.total_minutes === undefined || value.total_minutes === null
      ? ""
      : String(value.total_minutes);
    elements.deadline.value = localInputValue(value.deadline);
    clear(elements.busyList);
    const periods = Array.isArray(value.busy) ? value.busy : [];
    periods.forEach(addBusyRow);
    if (periods.length === 0) addBusyRow(null);
  }

  function collectInput() {
    const minutesRaw = elements.minutes.value.trim();
    const busy = [];
    elements.busyList.querySelectorAll(".busy-row").forEach(function (row) {
      const inputs = row.querySelectorAll("input");
      const start = inputs[0] ? inputs[0].value : "";
      const end = inputs[1] ? inputs[1].value : "";
      const label = inputs[2] ? inputs[2].value.trim() : "";
      if (!start && !end && !label) return;
      busy.push({ start: start, end: end, label: label || "忙碌" });
    });
    return {
      goal: elements.goal.value,
      total_minutes: minutesRaw === "" ? null : Number(minutesRaw),
      deadline: elements.deadline.value,
      busy: busy
    };
  }

  function showFormErrors(payload) {
    clear(elements.formError);
    if (!payload) {
      elements.formError.hidden = true;
      return;
    }
    const title = el("strong", "", payload.message || "请求未完成");
    elements.formError.appendChild(title);
    const errors = Array.isArray(payload.errors) ? payload.errors : [];
    if (errors.length) {
      const list = el("ul");
      errors.forEach(function (issue) {
        const item = el("li");
        item.textContent = String(issue.field || "input") + "：" + String(issue.message || "输入无效")
          + (issue.next_step ? "（" + String(issue.next_step) + "）" : "");
        list.appendChild(item);
      });
      elements.formError.appendChild(list);
    } else if (payload.next_step) {
      elements.formError.appendChild(el("div", "", payload.next_step));
    }
    elements.formError.hidden = false;
  }

  function displayPlan() {
    if (state.viewMode === "saved" && state.saved) return state.saved.plan;
    if (state.draft) return state.draft;
    if (state.saved) return state.saved.plan;
    return null;
  }

  function displayKind() {
    if (state.viewMode === "saved" && state.saved) return "saved";
    if (state.draft) return "draft";
    if (state.saved) return "saved";
    return "none";
  }

  function selectedOption(plan) {
    if (!plan || !Array.isArray(plan.options) || plan.options.length === 0) return null;
    const found = plan.options.find(function (option) {
      return option.option_id === state.selectedOptionId;
    });
    return found || plan.options[0];
  }

  function renderCapacity(plan, kind) {
    if (!plan || plan.demand_minutes === undefined || plan.demand_minutes === null) {
      elements.metricDemand.textContent = "--";
      elements.metricCapacity.textContent = "--";
      elements.metricGap.textContent = "--";
      elements.metricGapWrap.classList.remove("has-gap");
      elements.capacityState.textContent = "等待加载";
      return;
    }
    const demand = Number(plan.demand_minutes);
    const capacity = Number(plan.capacity_minutes);
    const gap = Number(plan.gap_minutes || 0);
    elements.metricDemand.textContent = String(demand);
    elements.metricCapacity.textContent = String(capacity);
    elements.metricGap.textContent = String(gap);
    elements.metricGapWrap.classList.toggle("has-gap", gap > 0);
    if (plan.status === "infeasible") {
      elements.capacityState.textContent = "不可行 · 缺口 " + gap + " 分钟";
    } else if (kind === "saved") {
      elements.capacityState.textContent = "已保存计划";
    } else if (kind === "draft") {
      elements.capacityState.textContent = state.draft_source === "example"
        ? (state.draft_rejected ? "已拒绝示例（只读）" : "示例预览（只读）")
        : (state.draft_rejected ? "已拒绝草案（未保存）" : "草案（未保存）");
    } else {
      elements.capacityState.textContent = "当前计划";
    }
  }

  function renderPlanSurface(plan, kind) {
    elements.planSurface.classList.remove("draft", "saved", "rejected");
    elements.planSurface.classList.add(kind === "saved" ? "saved" : kind === "draft" ? "draft" : "neutral");
    if (kind === "draft" && state.draft_rejected) {
      elements.planSurface.classList.add("rejected");
    }

    elements.viewModeBadge.className = "badge";
    if (kind === "draft") {
      const isExample = state.draft_source === "example";
      if (isExample) {
        elements.viewModeBadge.textContent = state.draft_rejected ? "已拒绝示例" : "示例预览（只读）";
        elements.viewModeBadge.classList.add(state.draft_rejected ? "badge-rejected" : "badge-gap");
        elements.planTitle.textContent = state.draft_rejected ? "已拒绝的示例预览（只读）" : "示例预览（只读）";
      } else {
        elements.viewModeBadge.textContent = state.draft_rejected ? "已拒绝草案" : "草案（未保存）";
        elements.viewModeBadge.classList.add(state.draft_rejected ? "badge-rejected" : "badge-draft");
        elements.planTitle.textContent = state.draft_rejected ? "已拒绝的草案（未保存）" : "草案（未保存）";
      }
    } else if (kind === "saved") {
      elements.viewModeBadge.textContent = "已保存";
      elements.viewModeBadge.classList.add("badge-saved");
      elements.planTitle.textContent = "已保存计划";
    } else {
      elements.viewModeBadge.textContent = "等待生成";
      elements.planTitle.textContent = "等待生成";
    }

    if (kind === "saved" && state.saved) {
      elements.savedStamp.hidden = false;
      elements.savedStamp.textContent = "已保存 · " + formatTimestamp(state.saved.saved_at);
    } else {
      elements.savedStamp.hidden = true;
      elements.savedStamp.textContent = "";
    }

    elements.planNotice.hidden = true;
    elements.planNotice.className = "notice";
    clear(elements.planNotice);
    clear(elements.weekGrid);

    if (!plan) {
      elements.planSubtitle.textContent = "输入目标、时长、截止时间与忙碌时段后生成草案。";
      elements.weekGrid.appendChild(el("div", "empty-state", "尚未生成计划。请先在左侧输入并点击“生成草案”。"));
      return;
    }

    elements.planSubtitle.textContent = String(plan.goal || "") + " · 截止 " + formatTimestamp(plan.deadline);
    if (state.draft_rejected && kind === "draft") {
      elements.planNotice.hidden = false;
      elements.planNotice.classList.add("warn");
      elements.planNotice.appendChild(el(
        "strong",
        "",
        state.draft_source === "example" ? "已拒绝示例预览（只读）" : "已拒绝本次提案"
      ));
      elements.planNotice.appendChild(el("div", "", "请修改输入后重新生成；拒绝不会覆盖已保存计划。"));
    } else if (plan.status === "infeasible") {
      elements.planNotice.hidden = false;
      elements.planNotice.classList.add("warn");
      elements.planNotice.appendChild(el("strong", "", "当前不可行"));
      elements.planNotice.appendChild(el("div", "", String(plan.message || "")));
      elements.planNotice.appendChild(el("div", "", "下一步：" + String(plan.next_step || "")));
      if (state.draft_source === "example") {
        elements.planNotice.appendChild(el("div", "", "示例预览只读；复制为本地草案后可修改输入再生成。"));
      }
    } else if (plan.status === "error") {
      elements.planNotice.hidden = false;
      elements.planNotice.classList.add("error");
      elements.planNotice.appendChild(el("strong", "", "排程失败"));
      elements.planNotice.appendChild(el("div", "", String(plan.message || "")));
      elements.planNotice.appendChild(el("div", "", "下一步：" + String(plan.next_step || "")));
    } else if (kind === "draft" && state.draft_source === "example") {
      elements.planNotice.hidden = false;
      elements.planNotice.classList.add("warn");
      elements.planNotice.appendChild(el("strong", "", "示例预览（只读）"));
      elements.planNotice.appendChild(el("div", "", "示例不会写入已保存计划；请点击“复制为本地草案”后再确认。"));
    }

    const option = selectedOption(plan);
    const blocks = option && Array.isArray(option.blocks) ? option.blocks : [];
    const annotations = scheduleAnnotations(plan, blocks);
    const days = buildScheduleDays(plan, annotations);
    if (state.planMode === "day") {
      renderPlanDayView(plan, annotations, days);
    } else {
      renderPlanWeekView(plan, annotations, days);
    }
  }

  function parseIsoMillis(value) {
    if (!value) return null;
    const time = Date.parse(String(value));
    return Number.isNaN(time) ? null : time;
  }

  function overlapsPeriod(block, period) {
    const blockStart = parseIsoMillis(block.start);
    const blockEnd = parseIsoMillis(block.end);
    const periodStart = parseIsoMillis(period.start);
    const periodEnd = parseIsoMillis(period.end);
    if (blockStart === null || blockEnd === null || periodStart === null || periodEnd === null) return false;
    return blockStart < periodEnd && periodStart < blockEnd;
  }

  function scheduleAnnotations(plan, blocks) {
    const busy = (Array.isArray(plan.busy) ? plan.busy : []).filter(function (period) {
      return period && period.affects_plan;
    });
    const lockedIds = [];
    const conflictIds = [];
    const decorated = blocks.map(function (block) {
      const identifier = blockId(block);
      const locked = Boolean(block.locked) || state.locked_block_ids.indexOf(identifier) >= 0;
      const conflicts = busy.filter(function (period) { return overlapsPeriod(block, period); })
        .map(function (period) { return String(period.label || "忙碌"); });
      if (locked) lockedIds.push(identifier);
      if (conflicts.length) conflictIds.push(identifier);
      return Object.assign({}, block, {
        _id: identifier,
        _locked: locked,
        _conflicts: conflicts
      });
    });
    const gapMinutes = Number(plan.gap_minutes || 0);
    return {
      blocks: decorated,
      lockedIds: lockedIds.sort(),
      conflictIds: conflictIds.sort(),
      gapMinutes: gapMinutes,
      hasGap: gapMinutes > 0,
      gapLabel: gapMinutes > 0 ? ("缺口 " + gapMinutes + " 分钟") : "无缺口"
    };
  }

  function buildScheduleDays(plan, annotations) {
    const windows = Array.isArray(plan.available_windows) ? plan.available_windows : [];
    const busy = (Array.isArray(plan.busy) ? plan.busy : []).filter(function (period) {
      return period && period.affects_plan;
    });
    const weekStart = plan.week_start || "";
    const days = [];
    for (let dayIndex = 0; dayIndex < 7; dayIndex += 1) {
      const parsed = dateFromWeekStart(weekStart, dayIndex);
      const dayDate = isoDate(parsed);
      const dayWindows = windows.filter(function (window) { return window.day_index === dayIndex; });
      const dayBlocks = annotations.blocks.filter(function (block) {
        return String(block.start).slice(0, 10) === dayDate;
      });
      const dayBusy = busy.filter(function (period) {
        return String(period.start).slice(0, 10) === dayDate;
      });
      const availableMinutes = dayWindows.reduce(function (total, window) {
        return total + Number(window.minutes || 0);
      }, 0);
      days.push({
        dayIndex: dayIndex,
        parsed: parsed,
        date: dayDate,
        windows: dayWindows,
        blocks: dayBlocks,
        busy: dayBusy,
        availableMinutes: availableMinutes,
        scheduledMinutes: dayBlocks.reduce(function (total, block) {
          return total + Number(block.minutes || 0);
        }, 0),
        lockedCount: dayBlocks.filter(function (block) { return block._locked; }).length,
        conflictCount: dayBlocks.filter(function (block) { return block._conflicts.length > 0; }).length
      });
    }
    return days;
  }

  function blockFlags(block) {
    const flags = el("span", "block-flags");
    if (block._locked) flags.appendChild(el("span", "badge badge-saved", "已锁定"));
    if (block._conflicts.length > 0) {
      flags.appendChild(el("span", "badge badge-gap", "冲突：" + block._conflicts.join("、")));
    }
    return flags;
  }

  function renderBlockCard(block) {
    const card = el("article", "block-card");
    const head = el("div", "block-head");
    head.appendChild(el("strong", "", shortTime(block.start) + "–" + shortTime(block.end)));
    head.appendChild(el("span", "", String(block.label || block.task_id) + " · " + String(block.minutes) + " 分钟"));
    card.appendChild(head);
    const flags = blockFlags(block);
    if (flags.firstChild) card.appendChild(flags);
    const reasons = el("ul", "reason-list");
    const reasonItems = Array.isArray(block.reasons) ? block.reasons : [];
    reasonItems.forEach(function (reason) {
      reasons.appendChild(el("li", "", String(reason.text || reason)));
    });
    if (reasonItems.length) card.appendChild(reasons);
    return card;
  }

  function renderPlanDayView(plan, annotations, days) {
    const list = el("div", "day-list");
    const summary = el("div", "plan-card");
    summary.appendChild(el("div", "saved-title", "日视图 · 同一计划逐日展开"));
    summary.appendChild(el(
      "div",
      "saved-plan-line",
      "已排程 " + annotations.blocks.reduce(function (total, block) {
        return total + Number(block.minutes || 0);
      }, 0) + " 分钟 · " + annotations.gapLabel
        + " · 已锁定 " + annotations.lockedIds.length
        + " · 冲突 " + annotations.conflictIds.length
    ));
    list.appendChild(summary);
    days.forEach(function (day) {
      const card = el("div", "day-card");
      const head = el("div", "day-card-head");
      head.appendChild(el("strong", "", DAY_NAMES[day.dayIndex] + " " + shortDate(day.parsed)));
      head.appendChild(el("span", "status-note", "可用 " + day.availableMinutes + " 分钟 · 已排程 " + day.scheduledMinutes + " 分钟"));
      card.appendChild(head);
      const flags = el("div", "block-flags");
      if (day.lockedCount > 0) flags.appendChild(el("span", "badge badge-saved", "已锁定 " + day.lockedCount));
      if (day.conflictCount > 0) flags.appendChild(el("span", "badge badge-gap", "冲突 " + day.conflictCount));
      if (annotations.hasGap) flags.appendChild(el("span", "badge badge-gap", annotations.gapLabel));
      if (flags.firstChild) card.appendChild(flags);
      const body = el("div", "day-card-body");
      day.busy.forEach(function (period) {
        body.appendChild(el(
          "div",
          "timeline-chip busy",
          "忙碌 " + shortTime(period.start) + "–" + shortTime(period.end) + " · " + String(period.label || "忙碌")
        ));
      });
      day.blocks.forEach(function (block) { body.appendChild(renderBlockCard(block)); });
      if (day.blocks.length === 0) {
        day.windows.forEach(function (window) {
          body.appendChild(el(
            "div",
            "available-chip",
            "可用 " + shortTime(window.start) + "–" + shortTime(window.end) + " · " + String(window.minutes) + " 分钟"
          ));
        });
      }
      if (!body.firstChild) body.appendChild(el("div", "small-note", "无可用窗口"));
      card.appendChild(body);
      list.appendChild(card);
    });
    elements.weekGrid.appendChild(list);
  }

  function renderPlanWeekView(plan, annotations, days) {
    const wrapper = el("div", "week-summary-grid");
    const scheduled = annotations.blocks.reduce(function (total, block) {
      return total + Number(block.minutes || 0);
    }, 0);
    const summary = el("div", "week-card");
    const head = el("div", "week-summary-head");
    head.appendChild(el("strong", "", "周视图 · " + String(plan.week_start || "")));
    const flags = el("span", "block-flags");
    flags.appendChild(el("span", "badge " + (annotations.hasGap ? "badge-gap" : "badge-ok"), annotations.gapLabel));
    flags.appendChild(el("span", "badge badge-saved", "已锁定 " + annotations.lockedIds.length));
    flags.appendChild(el("span", "badge " + (annotations.conflictIds.length ? "badge-gap" : "badge-ok"), "冲突 " + annotations.conflictIds.length));
    head.appendChild(flags);
    summary.appendChild(head);
    summary.appendChild(el(
      "div",
      "status-note",
      "已排程 " + scheduled + " / 需求 " + String(plan.demand_minutes || 0)
        + " 分钟 · 可用 " + String(plan.capacity_minutes || 0) + " 分钟"
    ));
    const cells = el("div", "week-day-list");
    days.forEach(function (day) {
      const cell = el("div", "week-day-cell");
      cell.appendChild(el("strong", "", DAY_NAMES[day.dayIndex] + " " + shortDate(day.parsed)));
      cell.appendChild(el("div", "status-note", "已排程 " + day.scheduledMinutes + " / 可用 " + day.availableMinutes + " 分钟"));
      if (day.lockedCount > 0) cell.appendChild(el("span", "badge badge-saved", "已锁定 " + day.lockedCount));
      if (day.conflictCount > 0) cell.appendChild(el("span", "badge badge-gap", "冲突 " + day.conflictCount));
      cells.appendChild(cell);
    });
    summary.appendChild(cells);
    wrapper.appendChild(summary);

    days.forEach(function (day) {
      if (day.busy.length === 0 && day.blocks.length === 0) return;
      const card = el("div", "week-card");
      const dayHead = el("div", "week-card-head");
      dayHead.appendChild(el("strong", "", DAY_NAMES[day.dayIndex] + " " + shortDate(day.parsed) + " · 已排程 " + day.scheduledMinutes + " 分钟"));
      if (day.lockedCount > 0) dayHead.appendChild(el("span", "badge badge-saved", "已锁定 " + day.lockedCount));
      if (day.conflictCount > 0) dayHead.appendChild(el("span", "badge badge-gap", "冲突 " + day.conflictCount));
      card.appendChild(dayHead);
      const body = el("div", "day-card-body");
      day.busy.forEach(function (period) {
        body.appendChild(el(
          "div",
          "timeline-chip busy",
          "忙碌 " + shortTime(period.start) + "–" + shortTime(period.end) + " · " + String(period.label || "忙碌")
        ));
      });
      day.blocks.forEach(function (block) { body.appendChild(renderBlockCard(block)); });
      if (body.firstChild) card.appendChild(body);
      wrapper.appendChild(card);
    });

    if (annotations.hasGap) {
      const gapCard = el("div", "gap-card");
      gapCard.appendChild(el("strong", "", "周缺口 " + annotations.gapMinutes + " 分钟"));
      gapCard.appendChild(el("div", "", String(plan.message || "当前计划存在容量缺口，未编造补足方案。")));
      wrapper.appendChild(gapCard);
    }
    elements.weekGrid.appendChild(wrapper);
  }

  function renderOptions(plan, kind) {
    clear(elements.optionsList);
    const options = plan && Array.isArray(plan.options) ? plan.options : [];
    elements.optionCountBadge.textContent = options.length + " 个方案";
    elements.optionCountBadge.className = "badge" + (options.length ? " badge-ok" : "");

    if (!plan) {
      elements.optionsList.appendChild(el("div", "empty-state", "生成草案后将在此显示可行方案。"));
      return;
    }
    if (plan.status === "infeasible") {
      const card = el("div", "gap-card");
      card.appendChild(el("strong", "", "无可行方案 · 缺口 " + String(plan.gap_minutes || 0) + " 分钟"));
      card.appendChild(el("p", "", String(plan.message || "")));
      card.appendChild(el("p", "", "下一步：" + String(plan.next_step || "")));
      elements.optionsList.appendChild(card);
      return;
    }
    if (plan.status !== "feasible" || options.length === 0) {
      elements.optionsList.appendChild(el("div", "empty-state", String(plan.message || "当前没有可行方案。")));
      return;
    }

    options.forEach(function (option) {
      const isSelected = selectedOption(plan) && selectedOption(plan).option_id === option.option_id;
      const card = el("label", "option-card" + (isSelected ? " selected" : ""));
      const radio = el("input");
      radio.type = "radio";
      radio.name = "option";
      radio.value = option.option_id;
      radio.checked = isSelected;
      radio.disabled = kind === "saved";
      radio.addEventListener("change", function () {
        state.selectedOptionId = option.option_id;
        renderAll();
      });
      card.appendChild(radio);

      const body = el("div", "option-body");
      const head = el("div", "option-head");
      head.appendChild(el("strong", "", String(option.title || option.option_id)));
      head.appendChild(el("span", "badge badge-ok", "可行"));
      body.appendChild(head);
      body.appendChild(el("p", "option-rationale", String(option.rationale || "")));
      const validation = option.validation || {};
      body.appendChild(el(
        "div",
        "option-stats",
        "共 " + String(option.scheduled_minutes || 0) + " 分钟 · "
          + String((option.blocks || []).length) + " 段 · 独立校验 "
          + String(validation.violations || 0) + " 项违规"
      ));
      const chips = el("div", "option-blocks");
      (option.blocks || []).forEach(function (block) {
        chips.appendChild(el(
          "span",
          "option-block-chip",
          shortTime(block.start) + "–" + shortTime(block.end) + " " + String(block.minutes) + "m"
        ));
      });
      body.appendChild(chips);
      card.appendChild(body);
      elements.optionsList.appendChild(card);
    });

    if (options.length === 1 && plan.single_option_reason) {
      elements.optionsList.appendChild(el("div", "notice", "只有一个可行方案：" + String(plan.single_option_reason)));
    }
  }

  function renderSaved() {
    clear(elements.savedCard);
    if (!state.saved) {
      elements.savedCard.className = "plan-card empty";
      elements.savedCard.textContent = "尚无已保存计划。确认草案后会写入本地状态文件，服务重启后恢复。";
      elements.viewDraftBtn.hidden = true;
      elements.viewSavedBtn.hidden = true;
      return;
    }
    const saved = state.saved;
    const plan = saved.plan || {};
    const option = (plan.options || []).find(function (item) {
      return item.option_id === saved.selected_option_id;
    }) || (plan.options || [])[0];
    elements.savedCard.className = "plan-card saved";
    elements.savedCard.appendChild(el("div", "saved-title", "已保存 · 保存时间：" + formatTimestamp(saved.saved_at)));
    elements.savedCard.appendChild(el("div", "saved-meta", "状态文件：" + String(state.state_file || "本地状态文件")));
    elements.savedCard.appendChild(el("div", "saved-plan-line", String(plan.goal || "")));
    elements.savedCard.appendChild(el(
      "div",
      "saved-plan-line",
      (option ? String(option.title) : String(saved.selected_option_id))
        + " · 需求 " + String(plan.demand_minutes || 0) + " / 可用 "
        + String(plan.capacity_minutes || 0) + " 分钟 · 缺口 " + String(plan.gap_minutes || 0) + " 分钟"
    ));
    const blocks = option && Array.isArray(option.blocks) ? option.blocks : [];
    blocks.forEach(function (block) {
      const identifier = blockId(block);
      const row = el("label", "record-item lock-row");
      const checkbox = el("input");
      checkbox.type = "checkbox";
      checkbox.value = identifier;
      checkbox.checked = state.locked_block_ids.indexOf(identifier) >= 0;
      checkbox.addEventListener("change", function () {
        const checked = [];
        elements.savedCard.querySelectorAll('input[type="checkbox"]').forEach(function (input) {
          if (input.checked) checked.push(input.value);
        });
        updateLocks(checked);
      });
      row.appendChild(checkbox);
      row.appendChild(el(
        "span",
        "",
        "锁定 " + shortDate(new Date(String(block.start).slice(0, 10) + "T00:00:00Z"))
          + " " + shortTime(block.start) + "–" + shortTime(block.end)
          + " · " + String(block.label || block.task_id || "块")
      ));
      elements.savedCard.appendChild(row);
    });
    elements.viewDraftBtn.hidden = !state.draft;
    elements.viewSavedBtn.hidden = false;
  }

  function renderReplan() {
    clear(elements.replanResult);
    const replan = state.replan;
    if (!state.saved) {
      elements.replanResult.textContent = "尚无已保存计划；先确认保存计划后才能锁定并重排。";
      return;
    }
    if (!replan) {
      elements.replanResult.textContent = "尚未生成重排结果。添加新的忙碌时段后可生成提案。";
      return;
    }
    const labels = {
      feasible: "可行（已生成提案）",
      conflict: "锁定硬冲突（未解锁）",
      infeasible: "不可行（容量或窗口不足）",
      invalid: "输入无效"
    };
    elements.replanResult.appendChild(el(
      "strong",
      "",
      "重排结果：" + String(labels[replan.status] || replan.status)
    ));
    const diff = replan.diff || {};
    elements.replanResult.appendChild(el(
      "div",
      "",
      "差异：移动 " + String((diff.moved || []).length)
        + " · 新增 " + String((diff.added || []).length)
        + " · 移除 " + String((diff.removed || []).length)
        + " · 锁定未动 " + String((diff.unchanged_locked || []).length)
    ));
    (replan.reasons || []).forEach(function (reason) {
      elements.replanResult.appendChild(el("div", "", String(reason)));
    });
    (replan.conflicts || []).forEach(function (conflict) {
      elements.replanResult.appendChild(el(
        "div",
        "",
        "冲突块 " + String(conflict.block_id) + " 与 " + String(conflict.busy_label || "忙碌")
          + "（" + String(conflict.busy_start) + "–" + String(conflict.busy_end) + "）"
      ));
    });
  }

  function renderMemory() {
    clear(elements.memoryView);
    const memory = state.memory;
    if (!memory || !Array.isArray(memory.items) || memory.items.length === 0) {
      elements.memoryView.appendChild(el("div", "record-item", "尚无合成记忆记录。"));
      return;
    }
    memory.items.forEach(function (item) {
      const card = el("div", "record-item");
      const head = el("div", "option-head");
      head.appendChild(el("strong", "", String(item.preference || "无证据记录")));
      head.appendChild(el(
        "span",
        "badge " + (item.status === "revoked" ? "badge-rejected" : "badge-ok"),
        item.status === "revoked" ? "已撤回" : "有效"
      ));
      card.appendChild(head);
      card.appendChild(el("div", "", "来源：" + String(item.source || "无证据记录")));
      card.appendChild(el("div", "", "理由：" + String(item.applies_because || "无证据记录")));
      card.appendChild(el("div", "", String(item.revoke_impact || "")));
      if (item.status !== "revoked") {
        const button = el("button", "btn", "撤回来源");
        button.type = "button";
        button.addEventListener("click", function () {
          revokeMemory(item.source_id);
        });
        card.appendChild(button);
      }
      elements.memoryView.appendChild(card);
    });
    const suggestions = Array.isArray(memory.suggestions) ? memory.suggestions : [];
    const summary = el("div", "record-item");
    summary.appendChild(el("strong", "", "当前建议"));
    if (suggestions.length === 0) {
      summary.appendChild(el("div", "", "无证据记录，不生成建议。"));
    } else {
      suggestions.forEach(function (suggestion) {
        summary.appendChild(el(
          "div",
          "",
          String(suggestion.text) + "（依据：" + (suggestion.based_on || []).join("、") + "）"
        ));
      });
    }
    elements.memoryView.appendChild(summary);
  }

  function renderRecords(plan, kind) {
    clear(elements.recordList);
    if (state.last_error) {
      const item = el("div", "record-item");
      item.appendChild(el("strong", "", "输入有误（未更新草案）"));
      item.appendChild(el("div", "", String(state.last_error.message || "请检查输入。")));
      elements.recordList.appendChild(item);
    }
    if (state.draft) {
      const item = el("div", "record-item");
      const isExample = state.draft_source === "example";
      const label = state.draft_rejected
        ? (isExample ? "已拒绝示例（只读）" : "已拒绝草案（未保存）")
        : isExample
          ? (state.draft.status === "feasible" ? "示例预览（只读，未保存）" : "示例提示（只读，未保存）")
          : state.draft.status === "feasible"
            ? "草案（未保存）"
            : state.draft.status === "infeasible"
              ? "不可行提示（未保存）"
              : "排程提示（未保存）";
      item.appendChild(el("strong", "", label));
      item.appendChild(el("div", "", String(state.draft.message || "")));
      elements.recordList.appendChild(item);
    }
    if (state.saved) {
      const item = el("div", "record-item");
      item.appendChild(el("strong", "", "已保存计划"));
      item.appendChild(el("div", "", formatTimestamp(state.saved.saved_at) + " · " + String(state.saved.selected_option_id)));
      elements.recordList.appendChild(item);
    }
    if (!elements.recordList.firstChild) {
      elements.recordList.appendChild(el("div", "record-item", "尚无记录。生成草案后会显示在这里。"));
    }
  }

  function updateActions(plan, kind) {
    const draft = state.draft;
    const isExample = state.draft_source === "example";
    const isLocalDraft = state.draft_source === "local";
    const canConfirm = Boolean(
      kind === "draft" && isLocalDraft && draft && draft.status === "feasible" && !state.draft_rejected
      && state.selectedOptionId
      && (draft.options || []).some(function (option) { return option.option_id === state.selectedOptionId; })
    );
    elements.confirmBtn.hidden = !(kind === "draft" && isLocalDraft);
    elements.confirmBtn.disabled = !canConfirm;
    elements.copyExample.hidden = !(kind === "draft" && isExample);
    elements.copyExample.disabled = !(kind === "draft" && isExample && draft && (draft.status === "feasible" || draft.status === "infeasible"));
    elements.rejectBtn.disabled = !(kind === "draft" && draft && draft.status === "feasible" && !state.draft_rejected);
    if (state.proposal && state.proposal.status === "draft" && kind === "draft") {
      elements.draftHint.textContent = "当前为重排提案（未确认）；确认后写回已保存计划，拒绝则保留原计划。";
    } else if (kind === "saved" && draft) {
      elements.draftHint.textContent = "当前查看已保存计划；点击“查看当前草案”可返回未保存草案。";
    } else if (kind === "draft" && isExample) {
      if (state.draft_rejected) {
        elements.draftHint.textContent = "已拒绝示例预览；不会覆盖已保存计划，可重新加载或复制为本地草案。";
      } else if (draft && draft.status === "infeasible") {
        elements.draftHint.textContent = "当前示例不可行，不能确认；可复制为本地草案后修改输入再生成。";
      } else {
        elements.draftHint.textContent = "示例仅作预览，不写入已保存计划；请点击“复制为本地草案”后再确认。";
      }
    } else if (state.draft_rejected) {
      elements.draftHint.textContent = "已拒绝本次提案；修改输入后重新生成，可再次确认。";
    } else if (draft && draft.status === "infeasible") {
      elements.draftHint.textContent = "当前不可行，不能确认；请按缺口提示修改输入。";
    } else if (draft && draft.status === "feasible") {
      elements.draftHint.textContent = "当前为草案（未保存）；确认后写入仓库外本地状态文件。";
    } else if (kind === "saved") {
      elements.draftHint.textContent = "当前显示已保存计划；修改输入并生成后会显示新草案。";
    } else {
      elements.draftHint.textContent = "请先生成草案。";
    }
  }

  function renderFormSource() {
    if (state.form_source === "example") {
      elements.formSourceHint.textContent = "当前表单由示例自动填入；未复制为本地草案前，“生成草案”/回车仍只生成只读示例预览。";
    } else {
      elements.formSourceHint.textContent = "当前为本地输入；可直接生成草案并确认。";
    }
  }

  const VIEW_HASH = { plan: "#/plan", goals: "#/goals", coach: "#/coach" };
  VIEW_HASH.unified = "#/unified";

  function safeStorageGet(key) {
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        return window.localStorage.getItem(key);
      }
    } catch (error) {
      return null;
    }
    return null;
  }

  function safeStorageSet(key, value) {
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        window.localStorage.setItem(key, value);
      }
    } catch (error) {
      /* storage unavailable; hash routing still restores the view */
    }
  }

  function viewFromLocation() {
    try {
      if (typeof window !== "undefined" && window.location && window.location.hash) {
        const hash = String(window.location.hash);
        if (hash === "#/goals") return "goals";
        if (hash === "#/coach") return "coach";
        if (hash === "#/unified") return "unified";
        if (hash === "#/plan") return "plan";
      }
    } catch (error) {
      return null;
    }
    return null;
  }

  function setView(view) {
    const next = (view === "goals" || view === "coach" || view === "unified") ? view : "plan";
    state.view = next;
    document.querySelectorAll("[data-view-panel]").forEach(function (panel) {
      panel.hidden = panel.getAttribute("data-view-panel") !== next;
    });
    if (elements.capacityBar) elements.capacityBar.hidden = next === "unified";
    document.querySelectorAll(".view-tab").forEach(function (tab) {
      const active = tab.getAttribute("data-view") === next;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.setAttribute("tabindex", active ? "0" : "-1");
    });
    safeStorageSet("goalpilot.view", next);
    try {
      if (typeof window !== "undefined" && window.history && typeof window.history.replaceState === "function") {
        window.history.replaceState(null, "", VIEW_HASH[next]);
      }
    } catch (error) {
      /* ignore history update failures */
    }
    renderProductViews();
  }

  function setPlanMode(mode) {
    state.planMode = mode === "day" ? "day" : "week";
    safeStorageSet("goalpilot.planMode", state.planMode);
    renderAll();
  }

  function syncPlanModeButtons() {
    document.querySelectorAll("[data-plan-mode]").forEach(function (button) {
      const active = button.getAttribute("data-plan-mode") === state.planMode;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function renderGoals() {
    clear(elements.goalsBody);
    const views = state.views || {};
    const goals = views.goals;
    if (!goals) {
      elements.goalsSourceBadge.textContent = "等待加载";
      elements.goalsSourceBadge.className = "badge";
      elements.goalsSourceNote.textContent = "等待加载本地目标数据。";
      elements.goalsBody.appendChild(el("div", "view-card empty-state", "等待加载本地目标数据。"));
      return;
    }
    elements.goalsSourceBadge.textContent = String(goals.source_label || "无数据");
    elements.goalsSourceBadge.className = "badge " + (
      goals.has_data ? (goals.data_source === "saved" ? "badge-saved" : "badge-draft") : ""
    );
    elements.goalsSourceNote.textContent = String(goals.progress_note || "");
    if (!goals.has_data) {
      elements.goalsBody.appendChild(el("div", "view-card empty-state", String(goals.empty_message || "尚无本地计划数据。")));
      return;
    }
    const stages = Array.isArray(goals.stages) ? goals.stages : [];
    stages.forEach(function (stage) {
      const card = el("div", "view-card stage-card");
      const head = el("div", "stage-head");
      head.appendChild(el("strong", "", String(stage.name || "")));
      const progress = stage.progress || {};
      head.appendChild(el(
        "span",
        "badge " + (progress.known ? "badge-ok" : ""),
        progress.known ? "有排程数据" : "无数据"
      ));
      card.appendChild(head);
      card.appendChild(el("div", "stage-meta", "起止：" + String(stage.start || "未知") + " ~ " + String(stage.end || "未知")));
      card.appendChild(el("div", "stage-progress", "进度：" + String(progress.label || "无数据")));
      const milestones = el("ul", "stage-milestones");
      (Array.isArray(stage.milestones) ? stage.milestones : []).forEach(function (milestone) {
        milestones.appendChild(el("li", "", String(milestone.title || milestone) + " · " + String(milestone.status || "无数据")));
      });
      card.appendChild(milestones);
      const weeks = Array.isArray(stage.weeks) ? stage.weeks : [];
      if (weeks.length === 0) {
        card.appendChild(el("div", "status-note", "该阶段暂无本地周计划数据。"));
      }
      weeks.forEach(function (week) {
        const weekCard = el("div", "week-card");
        const weekHead = el("div", "week-card-head");
        weekHead.appendChild(el("strong", "", "周 " + String(week.week_start || "") + " ~ " + String(week.week_end || "")));
        weekHead.appendChild(el("span", "badge " + (Number(week.gap_minutes || 0) > 0 ? "badge-gap" : "badge-ok"), String(week.gap_label || "无缺口")));
        weekCard.appendChild(weekHead);
        weekCard.appendChild(el("div", "status-note", "周目标：" + String(week.week_goal || "无")));
        weekCard.appendChild(el("div", "status-note", String(week.completion_label || "")));
        weekCard.appendChild(el(
          "div",
          "status-note",
          "锁定 " + String(week.locked_count || 0) + " · 冲突 " + String(week.conflict_count || 0)
            + " · 块 " + String(week.block_count || 0)
        ));
        card.appendChild(weekCard);
      });
      elements.goalsBody.appendChild(card);
    });
  }

  function renderCoach() {
    clear(elements.coachBody);
    const views = state.views || {};
    const coach = views.coach;
    if (!coach) {
      elements.coachBody.appendChild(el("div", "view-card empty-state", "等待加载教练汇总。"));
      return;
    }
    const overview = coach.week_overview || {};
    const overviewCard = el("div", "view-card coach-card");
    overviewCard.appendChild(el("h3", "", "本周执行概览"));
    if (!overview.has_data) {
      overviewCard.appendChild(el("div", "empty-state", String(overview.empty_message || "尚无本地计划数据。")));
    } else {
      const overviewHead = el("div", "coach-item-head");
      overviewHead.appendChild(el("strong", "", String(overview.goal || "")));
      overviewHead.appendChild(el(
        "span",
        "badge " + (overview.source === "saved" ? "badge-saved" : "badge-draft"),
        String(overview.source_label || "")
      ));
      overviewCard.appendChild(overviewHead);
      overviewCard.appendChild(el(
        "div",
        "status-note",
        "已排程 " + String(overview.scheduled_minutes || 0) + " / 需求 " + String(overview.demand_minutes || 0)
          + " 分钟 · 可用 " + String(overview.capacity_minutes || 0) + " 分钟 · " + String(overview.gap_label || "")
      ));
      overviewCard.appendChild(el(
        "div",
        "status-note",
        "方案 " + String(overview.option_count || 0) + " 个 · 锁定 " + String(overview.locked_count || 0)
          + " · 冲突 " + String(overview.conflict_count || 0) + " · 状态 " + String(overview.status || "")
      ));
      overviewCard.appendChild(el("div", "status-note", "口径：仅排程数据，不代表真实完成（未验证）。"));
    }
    elements.coachBody.appendChild(overviewCard);

    const memoryCard = el("div", "view-card coach-card");
    memoryCard.appendChild(el("h3", "", "记忆偏好与来源"));
    const memoryItems = Array.isArray(coach.memory_preferences) ? coach.memory_preferences : [];
    if (memoryItems.length === 0) {
      memoryCard.appendChild(el("div", "empty-state", String(coach.memory_empty_message || "尚无合成记忆记录。")));
    } else {
      const memoryList = el("div", "coach-list");
      memoryItems.forEach(function (item) {
        const row = el("div", "coach-item");
        const rowHead = el("div", "coach-item-head");
        rowHead.appendChild(el("strong", "", String(item.preference || "无证据记录")));
        rowHead.appendChild(el(
          "span",
          "badge " + (item.status === "revoked" ? "badge-rejected" : "badge-ok"),
          String(item.status_label || "")
        ));
        row.appendChild(rowHead);
        row.appendChild(el("div", "status-note", "来源：" + String(item.source || "无证据记录")));
        row.appendChild(el("div", "status-note", "理由：" + String(item.applies_because || "无证据记录")));
        memoryList.appendChild(row);
      });
      memoryCard.appendChild(memoryList);
    }
    const suggestions = Array.isArray(coach.memory_suggestions) ? coach.memory_suggestions : [];
    suggestions.forEach(function (suggestion) {
      memoryCard.appendChild(el(
        "div",
        "status-note",
        String(suggestion.text || "") + "（依据：" + (suggestion.based_on || []).join("、") + "）"
      ));
    });
    memoryCard.appendChild(el("div", "status-note", "只读展示；撤回来源请在规划页“记忆视图（合成）”操作。"));
    elements.coachBody.appendChild(memoryCard);

    const recordsCard = el("div", "view-card coach-card");
    recordsCard.appendChild(el("h3", "", "拒答 / 转人工记录"));
    const records = Array.isArray(coach.refusal_handoff_records) ? coach.refusal_handoff_records : [];
    if (records.length === 0) {
      recordsCard.appendChild(el("div", "empty-state", String(coach.refusal_handoff_empty_message || "暂无拒答或转人工记录。")));
    } else {
      const recordList = el("div", "coach-list");
      records.forEach(function (record) {
        const row = el("div", "coach-item");
        const rowHead = el("div", "coach-item-head");
        rowHead.appendChild(el("strong", "", String(record.label || "")));
        rowHead.appendChild(el("span", "badge badge-gap", String(record.kind || "记录")));
        row.appendChild(rowHead);
        row.appendChild(el("div", "status-note", String(record.detail || "")));
        if (record.next_step) row.appendChild(el("div", "status-note", "下一步：" + String(record.next_step)));
        recordList.appendChild(row);
      });
      recordsCard.appendChild(recordList);
    }
    elements.coachBody.appendChild(recordsCard);

    const evidenceCard = el("div", "view-card coach-card");
    evidenceCard.appendChild(el("h3", "", "证据与未验证项"));
    const evidence = Array.isArray(coach.evidence_items) ? coach.evidence_items : [];
    const evidenceList = el("div", "coach-list");
    evidence.forEach(function (item) {
      const row = el("div", "coach-item");
      const rowHead = el("div", "coach-item-head");
      rowHead.appendChild(el("strong", "", String(item.label || "")));
      rowHead.appendChild(el(
        "span",
        "badge " + (item.kind === "evidence" ? "badge-ok" : "badge-gap"),
        item.kind === "evidence" ? "证据" : "未验证"
      ));
      row.appendChild(rowHead);
      row.appendChild(el("div", "status-note", String(item.detail || "")));
      evidenceList.appendChild(row);
    });
    evidenceCard.appendChild(evidenceList);
    evidenceCard.appendChild(el("div", "status-note", String(coach.write_note || "")));
    elements.coachBody.appendChild(evidenceCard);
  }

  function renderProductViews() {
    renderGoals();
    renderCoach();
    renderUnified();
  }

  function unifiedInterval(interval) {
    if (!interval || !interval.start || !interval.end) return "未排";
    return String(interval.start).slice(0, 10) + " " + shortTime(interval.start) + "-" + shortTime(interval.end);
  }

  function unifiedLayerItems(layerName, items, memory) {
    const wrap = el("div", "unified-layer");
    wrap.appendChild(el("strong", "", layerName + " · " + String(items.length) + " 条"));
    if (!items.length) {
      wrap.appendChild(el("div", "status-note", "该层级当前无有效记录。"));
      return wrap;
    }
    items.forEach(function (item) {
      const row = el("div", "coach-item");
      const head = el("div", "coach-item-head");
      head.appendChild(el("strong", "", String(item.claim_key || item.fact_id || item.preference_id || "记录") + " = " + String(item.value || "")));
      head.appendChild(el("span", "badge " + (item.status === "retracted" ? "badge-rejected" : "badge-ok"), String(item.status_label || item.status || "有效")));
      row.appendChild(head);
      const sources = [];
      if (item.source_id) sources.push(String(item.source_id));
      if (Array.isArray(item.source_ids)) {
        item.source_ids.forEach(function (sourceId) { if (sources.indexOf(String(sourceId)) < 0) sources.push(String(sourceId)); });
      }
      row.appendChild(el("div", "status-note", "来源 ID：" + (sources.length ? sources.join("、") : "无来源 ID")));
      if (item.reason) row.appendChild(el("div", "status-note", "生效依据：" + String(item.reason)));
      if (item.classification) row.appendChild(el("div", "status-note", "分类：" + String(item.classification) + (item.forced ? " · 强制选择" : "")));
      if (item.scope) row.appendChild(el("div", "status-note", "范围：" + String(item.scope)));
      if (layerName === "L1") {
        sources.forEach(function (sourceId) {
          if (item.status === "retracted" || (memory.revoked_source_ids || []).indexOf(sourceId) >= 0) return;
          const revoke = el("button", "link-btn", "撤回来源 " + sourceId);
          revoke.type = "button";
          revoke.setAttribute("data-unified-revoke", sourceId);
          row.appendChild(revoke);
        });
      }
      wrap.appendChild(row);
    });
    return wrap;
  }

  function setModePill(node, text, modifier) {
    if (!node) return;
    node.textContent = String(text || "");
    node.className = "mode-pill" + (modifier ? " " + modifier : "");
  }

  function renderModeStrip(unified) {
    const mode = (unified && unified.mode) || {};
    setModePill(elements.modeDataBadge, mode.data_label || "离线合成数据", "mode-actual");
    const executionModifier = mode.execution === "rule_path" || mode.execution === "offline_negotiation" ? "mode-actual" : "";
    setModePill(elements.modeExecutionBadge, mode.execution_label || "重排待加载", executionModifier);
    setModePill(elements.modeModelBadge, mode.model_label || "模型调用 0 次（非真实模型）", mode.real_model ? "mode-warn" : "");
    setModePill(
      elements.modeMemoryBadge,
      mode.memory_label || "记忆待加载",
      mode.memory_enabled ? "mode-actual" : "mode-warn"
    );
  }

  function unifiedNextStep(unified) {
    if (!unified || !unified.has_draft) {
      return "下一步：加载四周可行示例并复制为可编辑草案。";
    }
    const lastReplan = unified.last_replan;
    if (lastReplan && lastReplan.status && lastReplan.status !== "ready" && lastReplan.status !== "rule_path") {
      const recovery = Array.isArray(lastReplan.recovery) && lastReplan.recovery.length ? lastReplan.recovery[0] : null;
      return "下一步（阻断恢复）：" + String((recovery && recovery.next_step) || "按阻断原因调整草案或预算后重新生成。");
    }
    const proposal = unified.proposal;
    if (proposal) {
      if (proposal.status === "draft") {
        return "下一步：展开变动项依据，选择“显式确认提案”或“拒绝提案”；不会自动写入计划。";
      }
      if (proposal.status === "rejected") {
        return "下一步：提案已拒绝且计划未改；点击“需要取舍（三角色）”主动重新生成。";
      }
      if (proposal.status === "invalidated") {
        return "下一步：提案已失效；刷新后由用户主动重新生成，旧版本不会自动恢复。";
      }
      if (proposal.status === "confirmed") {
        return "下一步：查看只读证据；执行完成仍需外部证据，排程不等于真实完成。";
      }
    }
    if (unified.confirmed) {
      return "下一步：查看只读证据；执行完成仍需外部证据，排程不等于真实完成。";
    }
    return "下一步：先运行规则重排或三角色协商，再比较目标与排程差异。";
  }

  function unifiedBasisDetails(taskId, negotiation, memory) {
    const details = document.createElement("details");
    details.className = "basis-details";
    details.setAttribute("data-unified-basis", String(taskId || "current"));
    const summary = document.createElement("summary");
    summary.textContent = "展开依据（来源 ID / 层级 / 校验结果）";
    details.appendChild(summary);
    const sourceIds = [];
    const references = negotiation && Array.isArray(negotiation.references) ? negotiation.references : [];
    references.forEach(function (item) {
      const value = String(item || "");
      if (value && sourceIds.indexOf(value) < 0) sourceIds.push(value);
    });
    const effectiveSources = memory && Array.isArray(memory.effective_source_ids) ? memory.effective_source_ids : [];
    effectiveSources.forEach(function (item) {
      const value = String(item || "");
      if (value && sourceIds.indexOf(value) < 0) sourceIds.push(value);
    });
    details.appendChild(el("div", "basis-row", "来源 ID：" + (sourceIds.length ? sourceIds.join("、") : "无")));
    const counts = (memory && memory.layer_counts) || {};
    details.appendChild(el(
      "div",
      "basis-row",
      "记忆层级：L0 " + String(counts.L0 || 0) + " · L1 " + String(counts.L1 || 0) + " · L2 " + String(counts.L2 || 0)
        + (memory && memory.enabled === false ? "（记忆已关闭，未读历史）" : "")
    ));
    const validation = (negotiation && negotiation.validation) || {};
    const passed = validation.passed === false ? "未通过" : "通过";
    const violations = Array.isArray(validation.violations) && validation.violations.length ? "；违规：" + validation.violations.join("、") : "";
    details.appendChild(el("div", "basis-row", "校验结果：" + passed + " · " + String(validation.detail || "已校验") + violations));
    details.appendChild(el(
      "div",
      "basis-row",
      "运行模式：" + String((negotiation && negotiation.mode) || "idle") + " · 模型调用 " + String((negotiation && negotiation.model_calls) || 0) + " 次（离线脚本，非真实模型）"
    ));
    return details;
  }

  function renderUnifiedComparison(unified, schedule, summary, goal) {
    const card = el("section", "view-card unified-compare-card");
    card.id = "unifiedCompare";
    card.tabIndex = 0;
    card.setAttribute("data-unified-compare", "goal-vs-schedule");
    card.appendChild(el("h3", "", "目标与排程对照"));
    const grid = el("div", "unified-compare-grid");

    const targetCol = el("div", "unified-compare-col");
    targetCol.appendChild(el("h4", "", "目标与需求"));
    targetCol.appendChild(el("div", "unified-compare-row", "目标：" + String(goal.title || "未命名目标")));
    targetCol.appendChild(el("div", "unified-compare-row", "截止：" + String(goal.deadline || "未设置")));
    targetCol.appendChild(el("div", "unified-compare-row", "需求：" + String(summary.demand_minutes || 0) + " 分钟"));
    targetCol.appendChild(el("div", "unified-compare-row", "锁定：" + String((unified.locked_block_ids || []).length) + " 块（锁定块不可移动）"));
    if (Array.isArray(unified.locked_blocks) && unified.locked_blocks.length) {
      unified.locked_blocks.forEach(function (block) {
        targetCol.appendChild(el(
          "div",
          "unified-compare-row",
          "锁定块：" + String(block.task_id || "") + " · " + String(block.block_id || "") + " · " + String(block.date || "") + " " + shortTime(block.start) + "-" + shortTime(block.end)
        ));
      });
    }
    grid.appendChild(targetCol);

    const scheduleCol = el("div", "unified-compare-col");
    scheduleCol.appendChild(el("h4", "", "当前排程"));
    scheduleCol.appendChild(el("div", "unified-compare-row", "状态：" + String(schedule.status_label || schedule.status || "未知")));
    scheduleCol.appendChild(el("div", "unified-compare-row", "已排：" + String(summary.scheduled_minutes || 0) + " 分钟 · 可用：" + String(summary.capacity_minutes || 0) + " 分钟"));
    scheduleCol.appendChild(el("div", "unified-compare-row", "缺口：" + String(summary.gap_minutes || 0) + " 分钟 · 排程块：" + String(summary.block_count || 0)));
    scheduleCol.appendChild(el("div", "unified-compare-row", "确认：" + (unified.confirmed ? "已确认" : "未确认") + " · 完成：未知（缺执行证据）"));
    const nextStep = el("div", "unified-next-step", unifiedNextStep(unified));
    nextStep.setAttribute("data-unified-next-step", "");
    scheduleCol.appendChild(nextStep);
    grid.appendChild(scheduleCol);
    card.appendChild(grid);

    const changes = el("div", "unified-changes");
    changes.appendChild(el("h4", "", "变动项与折叠依据"));
    const proposal = unified.proposal;
    const diff = proposal && proposal.diff ? proposal.diff : null;
    const moved = diff && Array.isArray(diff.moved) ? diff.moved : [];
    if (moved.length) {
      moved.forEach(function (item) {
        const change = el("div", "unified-change");
        change.setAttribute("data-unified-change", String(item.task_id || ""));
        change.appendChild(el("strong", "", "变动任务 " + String(item.task_id || "")));
        change.appendChild(el(
          "div",
          "unified-compare-row",
          "排程前：" + ((item.before || []).map(unifiedInterval).join(" / ") || "未排")
            + " → 排程后：" + ((item.after || []).map(unifiedInterval).join(" / ") || "未排")
        ));
        change.appendChild(unifiedBasisDetails(
          String(item.task_id || "changed"),
          (proposal && proposal.negotiation) || {},
          unified.memory || {}
        ));
        changes.appendChild(change);
      });
    } else {
      changes.appendChild(el(
        "div",
        "empty-state",
        proposal ? "当前提案无排程移动项；仍可展开当前排程依据核对来源与校验。" : "尚无提案变动；先运行规则重排或三角色协商。"
      ));
      changes.appendChild(unifiedBasisDetails(
        "current",
        (proposal && proposal.negotiation) || unified.last_replan || {},
        unified.memory || {}
      ));
    }
    card.appendChild(changes);
    elements.unifiedBody.appendChild(card);
  }

  function renderUnifiedEvidence(unified) {
    if (!elements.unifiedEvidenceBody) return;
    clear(elements.unifiedEvidenceBody);
    const value = unified || {};
    const mode = value.mode || {};
    const memory = value.memory || {};
    const proposal = value.proposal || null;
    const negotiation = (proposal && proposal.negotiation) || value.last_replan || {};
    const validation = negotiation.validation || {};
    const layerCounts = memory.layer_counts || {};
    const sources = Array.isArray(memory.effective_source_ids) && memory.effective_source_ids.length ? memory.effective_source_ids.join("、") : "无";
    elements.unifiedEvidenceBody.appendChild(el("div", "status-note", "数据来源：离线合成四周作品集（" + String((value.draft && value.draft.sample_id) || value.source || "未加载") + "）；非真实日历或个人数据。"));
    elements.unifiedEvidenceBody.appendChild(el("div", "status-note", "模式：" + String(mode.label || "离线合成 · 尚未重排 · 非真实模型")));
    elements.unifiedEvidenceBody.appendChild(el("div", "status-note", "校验：" + (validation.passed === false ? "未通过" : "通过") + " · " + String(validation.detail || "尚未运行重排校验")));
    elements.unifiedEvidenceBody.appendChild(el("div", "status-note", "记忆层级：L0 " + String(layerCounts.L0 || 0) + " · L1 " + String(layerCounts.L1 || 0) + " · L2 " + String(layerCounts.L2 || 0) + " · 有效来源：" + sources));
    elements.unifiedEvidenceBody.appendChild(el("div", "status-note", "只读边界：" + String(value.synthetic_note || "离线合成数据，不代表真实完成。")));
    elements.unifiedEvidenceBody.appendChild(el("div", "status-note", "未验证项：真实模型/联网、真实日历/个人数据、真实执行完成度、真机与跨浏览器渲染；排程完成状态保持“未知”。"));
    elements.unifiedEvidenceBody.appendChild(el("div", "status-note", "本面板只读，不写入计划，也不发起外部网络请求。"));
  }

  function renderDemoSteps() {
    document.querySelectorAll("[data-demo-step]").forEach(function (item) {
      const step = Number(item.getAttribute("data-demo-step") || 0);
      item.classList.toggle("active", step === state.demoStep);
      item.classList.toggle("done", step < state.demoStep);
      if (step === state.demoStep) item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
    });
  }

  function setDemoStep(step, message, isError) {
    const next = Math.max(0, Math.min(4, Number(step) || 0));
    state.demoStep = next;
    renderDemoSteps();
    if (elements.unifiedDemoStatus) {
      elements.unifiedDemoStatus.className = "unified-demo-status" + (isError ? " error" : "");
      elements.unifiedDemoStatus.textContent = String(message || ("第 " + String(next) + "/4 步"));
    }
  }

  function renderUnified() {
    clear(elements.unifiedBody);
    clear(elements.unifiedMemoryBody);
    clear(elements.unifiedProposalBody);
    clear(elements.unifiedTaskFields);
    const unified = state.unified || (state.views && state.views.unified);
    renderModeStrip(unified);
    if (!unified) {
      elements.unifiedSourceBadge.textContent = "等待加载";
      elements.unifiedSourceBadge.className = "badge";
      elements.unifiedSourceNote.textContent = "等待加载四周统一状态。";
      elements.unifiedBody.appendChild(el("div", "view-card empty-state", "等待加载四周统一状态。"));
      elements.unifiedBoundary.textContent = "";
      renderUnifiedEvidence(null);
      renderDemoSteps();
      return;
    }
    elements.unifiedSourceBadge.textContent = String(unified.source_label || "空状态");
    elements.unifiedSourceBadge.className = "badge " + (
      unified.source === "saved" ? "badge-saved" : unified.source === "local_draft" ? "badge-draft" : unified.source === "example_preview" ? "badge-gap" : ""
    );
    elements.unifiedSourceNote.textContent = String(unified.synthetic_note || unified.empty_message || "仅本地合成数据，不代表真实完成。");
    const boundaries = unified.boundaries || {};
    elements.unifiedBoundary.textContent = ["synthetic_example", "rule_path", "negotiation", "legacy_replay"]
      .map(function (key) { return boundaries[key] || ""; }).filter(Boolean).join(" ");
    elements.unifiedCopy.disabled = unified.source !== "example_preview";
    elements.unifiedSaveDraft.disabled = !unified.has_draft || Boolean(unified.read_only);
    elements.unifiedSeedMemory.disabled = !unified.has_draft || !(unified.memory && unified.memory.enabled);
    elements.unifiedRoutine.disabled = !unified.has_draft || Boolean(unified.read_only);
    elements.unifiedTradeoff.disabled = !unified.has_draft || Boolean(unified.read_only);
    elements.unifiedReject.disabled = !(unified.proposal && unified.proposal.status === "draft");
    elements.unifiedConfirm.disabled = !(unified.proposal && unified.proposal.status === "draft");

    if (!unified.has_draft || !unified.schedule) {
      const emptyCard = el("div", "view-card empty-state");
      emptyCard.appendChild(el("h3", "", "尚未加载四周草案"));
      emptyCard.appendChild(el("div", "", String(unified.empty_message || "加载四周合成示例后开始。")));
      elements.unifiedBody.appendChild(emptyCard);
      elements.unifiedMemoryBody.appendChild(el("div", "empty-state", String((unified.memory && unified.memory.note) || "尚无记忆上下文。")));
      elements.unifiedProposalBody.appendChild(el("div", "empty-state", "尚无重排提案。"));
      renderUnifiedEvidence(unified);
      renderDemoSteps();
      return;
    }

    const schedule = unified.schedule;
    const summary = schedule.summary || {};
    const goal = unified.draft.goal || {};
    elements.unifiedGoalTitle.value = String(goal.title || "");
    elements.unifiedGoalDeadline.value = String(goal.deadline || "").slice(0, 16);
    elements.unifiedGoalTitle.disabled = Boolean(unified.read_only);
    elements.unifiedGoalDeadline.disabled = Boolean(unified.read_only);
    (unified.draft.weeks || []).forEach(function (week) {
      (week.tasks || []).forEach(function (task) {
        const row = el("div", "unified-task-row");
        row.setAttribute("data-unified-task-id", String(task.task_id || ""));
        row.appendChild(el("div", "status-note task-id-label", "任务 ID：" + String(task.task_id || "")));
        const titleInput = document.createElement("input");
        titleInput.type = "text";
        titleInput.maxLength = 120;
        titleInput.value = String(task.title || "");
        titleInput.disabled = Boolean(unified.read_only);
        titleInput.setAttribute("data-unified-task-title", "");
        row.appendChild(titleInput);
        const minutesInput = document.createElement("input");
        minutesInput.type = "number";
        minutesInput.min = "1";
        minutesInput.step = "1";
        minutesInput.value = String(task.minutes || 1);
        minutesInput.disabled = Boolean(unified.read_only);
        minutesInput.setAttribute("data-unified-task-minutes", "");
        row.appendChild(minutesInput);
        const dueInput = document.createElement("input");
        dueInput.type = "datetime-local";
        dueInput.value = String(task.due_date || "").slice(0, 16);
        dueInput.disabled = Boolean(unified.read_only);
        dueInput.setAttribute("data-unified-task-due", "");
        row.appendChild(dueInput);
        elements.unifiedTaskFields.appendChild(row);
      });
    });

    renderUnifiedComparison(unified, schedule, summary, goal);

    const summaryCard = el("div", "view-card");
    const summaryHead = el("div", "stage-head");
    summaryHead.appendChild(el("h3", "", String(goal.title || "四周目标")));
    summaryHead.appendChild(el("span", "badge " + (schedule.status === "feasible" ? "badge-ok" : "badge-gap"), String(schedule.status_label || schedule.status || "")));
    summaryCard.appendChild(summaryHead);
    summaryCard.appendChild(el("div", "status-note", "目标：" + String(goal.goal_id || "") + " · 起止 " + String(goal.start_date || "") + " ~ " + String(goal.deadline || "")));
    const metrics = el("div", "unified-metrics");
    [
      ["总分钟", summary.demand_minutes],
      ["可用分钟", summary.capacity_minutes],
      ["已排分钟", summary.scheduled_minutes],
      ["未排缺口", summary.gap_minutes],
      ["未排分钟", summary.unscheduled_minutes],
      ["锁定块", (unified.locked_block_ids || []).length],
      ["排程块", summary.block_count],
      ["确认状态", unified.confirmed ? "已确认" : "未确认"]
    ].forEach(function (pair) {
      const box = el("div", "unified-metric");
      box.appendChild(el("span", "", pair[0]));
      box.appendChild(el("strong", "", pair[1]));
      metrics.appendChild(box);
    });
    summaryCard.appendChild(metrics);
    if (Array.isArray(unified.locked_blocks) && unified.locked_blocks.length) {
      unified.locked_blocks.forEach(function (block) {
        summaryCard.appendChild(el(
          "div",
          "status-note",
          "锁定不可动：" + String(block.block_id || "") + " · " + String(block.date || "") + " " + shortTime(block.start) + "-" + shortTime(block.end)
        ));
      });
    }
    summaryCard.appendChild(el("div", "status-note", String(schedule.completion_note || "排程不等于真实完成，缺执行证据标为未知。")));
    elements.unifiedBody.appendChild(summaryCard);

    const milestoneCard = el("div", "view-card");
    milestoneCard.appendChild(el("h3", "", "目标 → 里程碑 → 任务追溯"));
    (schedule.milestones || []).forEach(function (milestone) {
      const row = el("div", "coach-item");
      const head = el("div", "coach-item-head");
      head.appendChild(el("strong", "", String(milestone.title || "")));
      head.appendChild(el("span", "badge badge-ok", String(milestone.due_date || "无日期")));
      row.appendChild(head);
      row.appendChild(el("div", "status-note", "里程碑 ID：" + String(milestone.milestone_id || "") + " · 周：" + String(milestone.week_id || "")));
      row.appendChild(el("div", "status-note", "关联任务 ID：" + (milestone.task_ids || []).join("、")));
      milestoneCard.appendChild(row);
    });
    elements.unifiedBody.appendChild(milestoneCard);

    const weeksCard = el("div", "view-card");
    weeksCard.appendChild(el("h3", "", "四周拆解与周任务"));
    (schedule.weeks || []).forEach(function (week) {
      const card = el("div", "coach-item");
      const head = el("div", "coach-item-head");
      head.appendChild(el("strong", "", String(week.week_id || "") + " · " + String(week.week_start || "") + " ~ " + String(week.week_end || "")));
      head.appendChild(el("span", "badge " + (week.gap_minutes > 0 ? "badge-gap" : "badge-ok"), String(week.gap_label || "无缺口")));
      card.appendChild(head);
      card.appendChild(el("div", "status-note", "需求 " + String(week.demand_minutes) + " · 可用 " + String(week.capacity_minutes) + " · 已排 " + String(week.scheduled_minutes) + " · 缺口 " + String(week.gap_minutes) + " · 锁定 " + String(week.locked_count) + " · 状态 " + String(week.status_label || week.status)));
      (week.tasks || []).forEach(function (task) {
        card.appendChild(el(
          "div",
          "status-note",
          "任务 " + String(task.task_id) + " · " + String(task.title) + " · " + String(task.schedule_state_label || task.schedule_state) + " · 已排 " + String(task.scheduled_minutes) + "/" + String(task.minutes) + " 分钟 · " + (task.is_confirmed ? "已确认计划" : "未确认计划") + " · 完成：" + String(task.completion_label || "未知（缺执行证据）")
        ));
      });
      (week.blocks || []).forEach(function (block) {
        card.appendChild(el(
          "div",
          "unified-block",
          String(block.date || "") + " " + shortTime(block.start) + "-" + shortTime(block.end) + " · " + String(block.task_id) + " · " + String(block.block_id) + (block.locked ? " · 已锁定" : "")
        ));
      });
      weeksCard.appendChild(card);
    });
    elements.unifiedBody.appendChild(weeksCard);

    const daysCard = el("div", "view-card");
    daysCard.appendChild(el("h3", "", "日排程视图"));
    (schedule.daily || []).forEach(function (day) {
      if (!day.blocks || !day.blocks.length) return;
      const row = el("div", "coach-item");
      const head = el("div", "coach-item-head");
      head.appendChild(el("strong", "", String(day.date || "") + " · " + String(day.day_name || "")));
      head.appendChild(el("span", "badge", "已排 " + String(day.scheduled_minutes) + " 分钟"));
      row.appendChild(head);
      (day.blocks || []).forEach(function (block) {
        row.appendChild(el("div", "status-note", shortTime(block.start) + "-" + shortTime(block.end) + " · " + String(block.task_id) + " · " + String(block.block_id) + (block.locked ? " · 已锁定" : "")));
      });
      daysCard.appendChild(row);
    });
    elements.unifiedBody.appendChild(daysCard);

    const memory = unified.memory || {};
    elements.unifiedOwnerId.value = String(memory.owner_id || "");
    elements.unifiedMemoryEnabled.checked = Boolean(memory.enabled);
    if (!memory.enabled) {
      elements.unifiedMemoryBody.appendChild(el("div", "empty-state", String(memory.note || "记忆已关闭，未读取历史。")));
    } else {
      elements.unifiedMemoryBody.appendChild(el("div", "status-note", "来源：" + String(memory.source || "LayeredMemoryStore") + " · 版本 " + String(memory.memory_version || 0) + " · 有效来源：" + ((memory.effective_source_ids || []).join("、") || "无")));
      if (memory.note) elements.unifiedMemoryBody.appendChild(el("div", "status-note", String(memory.note)));
      const layers = memory.layers || {};
      elements.unifiedMemoryBody.appendChild(unifiedLayerItems("L0", layers.L0 || [], memory));
      elements.unifiedMemoryBody.appendChild(unifiedLayerItems("L1", layers.L1 || [], memory));
      elements.unifiedMemoryBody.appendChild(unifiedLayerItems("L2", layers.L2 || [], memory));
    }

    const proposal = unified.proposal;
    const lastReplan = unified.last_replan;
    if (proposal) {
      const card = el("div", "coach-item");
      const head = el("div", "coach-item-head");
      const statusLabel = proposal.status === "draft" ? "待确认提案" : proposal.status === "confirmed" ? "已确认提案" : proposal.status === "rejected" ? "已拒绝提案" : proposal.status === "invalidated" ? "已失效提案" : String(proposal.status || "提案");
      head.appendChild(el("strong", "", String(proposal.proposal_id || "提案") + " · " + statusLabel));
      head.appendChild(el("span", "badge " + (proposal.status === "draft" ? "badge-draft" : proposal.status === "confirmed" ? "badge-saved" : "badge-rejected"), statusLabel));
      card.appendChild(head);
      const negotiation = proposal.negotiation || {};
      const diff = proposal.diff || {};
      card.appendChild(el("div", "status-note", "模式：" + String(negotiation.mode || "unknown") + " · 模型调用 " + String(negotiation.model_calls || 0) + " · 角色序列 " + ((negotiation.role_sequence || []).join(" → ") || "无") + " · 内部推理不展示"));
      card.appendChild(el("div", "status-note", "差异：新增 " + String((diff.added || []).length) + " · 移除 " + String((diff.removed || []).length) + " · 移动 " + String((diff.moved || []).length) + " · 未动锁定 " + String((diff.unchanged_locked || []).length)));
      const validation = negotiation.validation || {};
      card.appendChild(el("div", "status-note", "校验：" + (validation.passed === false ? "未通过" : "通过") + " · " + String(validation.detail || "已校验")));
      if (Array.isArray(negotiation.references) && negotiation.references.length) {
        card.appendChild(el("div", "status-note", "引用依据：" + negotiation.references.join("、")));
      }
      if (proposal.invalidated_reason) {
        card.appendChild(el("div", "status-note", "失效原因：" + String(proposal.invalidated_reason)));
      }
      (diff.moved || []).forEach(function (item) {
        card.appendChild(el("div", "unified-block", "修改 " + String(item.task_id) + "：前 " + (item.before || []).map(unifiedInterval).join(" / ") + " → 后 " + (item.after || []).map(unifiedInterval).join(" / ")));
      });
      (negotiation.recovery || []).forEach(function (action) {
        card.appendChild(el("div", "status-note", "恢复路径：" + String(action.label || action.code || "") + " · " + String(action.next_step || "")));
      });
      elements.unifiedProposalBody.appendChild(card);
    }
    if (lastReplan && lastReplan.status !== "ready" && lastReplan.status !== "rule_path") {
      const blockedCard = el("div", "coach-item");
      blockedCard.appendChild(el("strong", "", "最近阻断：" + String(lastReplan.stop_reason || lastReplan.status || "blocked")));
      blockedCard.appendChild(el("div", "status-note", "原因：" + ((lastReplan.reasons || []).join("；") || "未提供")));
      (lastReplan.recovery || []).forEach(function (action) {
        blockedCard.appendChild(el("div", "status-note", "恢复路径：" + String(action.label || action.code || "") + " · " + String(action.next_step || "")));
      });
      elements.unifiedProposalBody.appendChild(blockedCard);
    }
    if (!elements.unifiedProposalBody.firstChild) {
      elements.unifiedProposalBody.appendChild(el("div", "empty-state", "尚无提案或阻断记录。"));
    }
    renderUnifiedEvidence(unified);
    renderDemoSteps();
  }

  function showUnifiedNotice(message, nextStep, isError) {
    elements.unifiedNotice.hidden = false;
    elements.unifiedNotice.className = "notice " + (isError ? "error" : "ok");
    elements.unifiedNotice.textContent = String(message || "") + (nextStep ? " " + String(nextStep) : "");
  }

  function applyUnifiedResult(result, successMessage) {
    const body = result.body || {};
    if (body.unified) {
      state.unified = body.unified;
      renderUnified();
    }
    if (!result.response.ok || body.ok === false) {
      const error = body.error || {};
      const recovery = Array.isArray(body.recovery) && body.recovery.length ? body.recovery[0].next_step : "";
      const blockedReason = body.result && body.result.stop_reason ? "四周重排已阻断：" + String(body.result.stop_reason) : "四周操作未完成。";
      showUnifiedNotice(error.message || blockedReason, error.next_step || recovery || (body.reasons || []).join("；"), true);
      return false;
    }
    showUnifiedNotice(successMessage || "四周状态已更新。", "", false);
    return true;
  }

  async function unifiedAction(path, payload, successMessage) {
    try {
      const result = await api(path, {
        method: "POST",
        body: JSON.stringify(payload || {})
      });
      return applyUnifiedResult(result, successMessage);
    } catch (error) {
      showUnifiedNotice("无法连接本地服务。", "请确认服务仍在运行后重试。", true);
      return false;
    }
  }

  async function loadUnifiedState() {
    try {
      const result = await api("/api/unified", { method: "GET" });
      const body = result.body || {};
      if (!result.response.ok || !body.unified) {
        showUnifiedNotice("无法加载四周状态。", body.error && body.error.next_step, true);
        return;
      }
      state.unified = body.unified;
      renderUnified();
    } catch (error) {
      showUnifiedNotice("无法连接本地服务。", "请确认服务仍在运行后重试。", true);
    }
  }

  async function saveUnifiedDraft() {
    const unified = state.unified;
    if (!unified || !unified.has_draft || unified.read_only) return;
    const tasks = [];
    document.querySelectorAll("[data-unified-task-id]").forEach(function (row) {
      const taskId = row.getAttribute("data-unified-task-id");
      const titleInput = row.querySelector("[data-unified-task-title]");
      const minutesInput = row.querySelector("[data-unified-task-minutes]");
      const dueInput = row.querySelector("[data-unified-task-due]");
      tasks.push({
        task_id: taskId,
        title: titleInput ? titleInput.value : "",
        minutes: minutesInput ? Number(minutesInput.value) : 1,
        due_date: dueInput ? dueInput.value : ""
      });
    });
    const patch = {
      goal: {
        title: elements.unifiedGoalTitle.value,
        deadline: elements.unifiedGoalDeadline.value
      },
      tasks: tasks
    };
    await unifiedAction("/api/unified/draft", { patch: patch, base_revision: unified.revision }, "草案改动已保存；旧提案已按版本失效。");
  }

  async function confirmUnifiedProposal() {
    const unified = state.unified || {};
    const proposal = unified.proposal;
    if (!proposal || proposal.status !== "draft") return;
    await unifiedAction("/api/unified/confirm", {
      proposal_id: proposal.proposal_id,
      request_id: "uconfirm-" + proposal.proposal_id + "-" + String(unified.revision || ""),
      current_revision: unified.revision
    }, "提案已显式确认并写入四周计划。");
  }

  async function rejectUnifiedProposal() {
    const unified = state.unified || {};
    const proposal = unified.proposal;
    if (!proposal || proposal.status !== "draft") return;
    await unifiedAction("/api/unified/reject", {
      proposal_id: proposal.proposal_id,
      request_id: "ureject-" + proposal.proposal_id
    }, "提案已拒绝，未修改计划。");
  }

  async function replanUnified(mode) {
    const unified = state.unified || {};
    const maxTokens = elements.unifiedBudgetTokens ? Number(elements.unifiedBudgetTokens.value) : 12000;
    await unifiedAction("/api/unified/replan", {
      mode: mode,
      base_revision: unified.revision,
      memory_version: unified.memory ? unified.memory.memory_version : 0,
      budget: { max_tokens: Number.isFinite(maxTokens) ? maxTokens : 12000 }
    }, mode === "routine" ? "规则路径重排已完成，等待显式确认。" : "三角色协商提案已生成，等待显式确认。");
  }

  function demoStepFailed(step, message) {
    const recovery = step === 1
      ? "点击“刷新四周状态”后重置演示再试；若锁定失败，确认 w2-interview 仍有未锁定排程块。"
      : step === 2
        ? "按阻断提示调整需求、截止或预算，或解锁后重新生成；不要静默压缩缺口。"
        : step === 3
          ? "刷新状态后核对提案状态，再主动重新生成；不会自动写入。"
          : "重新生成提案后再确认；若证据缺失，刷新四周状态。";
    setDemoStep(Math.max(0, step - 1), "第 " + String(step) + " 步未完成：" + String(message || "请求失败") + " 恢复：" + recovery, true);
  }

  async function resetUnifiedDemo(silent) {
    const ok = await unifiedAction(
      "/api/unified/reset-demo",
      {},
      silent ? "" : "演示已重置：回到同一可编辑合成草案初始态，任务 ID 保持不变。"
    );
    if (!ok) {
      demoStepFailed(0, "重置接口失败");
      return false;
    }
    state.demoStep = 0;
    if (elements.unifiedEvidence) elements.unifiedEvidence.open = false;
    renderDemoSteps();
    setDemoStep(0, "第 0/4 步：已重置。点击“下一步”执行 0–30 秒步骤；任务 ID 不漂移。");
    return true;
  }

  async function runUnifiedDemoStep(step) {
    if (step === 1) {
      if (!(await resetUnifiedDemo(true))) return;
      const unified = state.unified || {};
      const blocks = (unified.schedule && unified.schedule.blocks) || [];
      const interviewBlock = blocks.find(function (block) {
        return block.task_id === "w2-interview" && !block.locked;
      });
      if (!interviewBlock) {
        demoStepFailed(1, "未找到 w2-interview 的未锁定排程块");
        return;
      }
      const ok = await unifiedAction("/api/unified/locks", {
        block_ids: [interviewBlock.block_id],
        base_revision: unified.revision
      }, "第 1 步完成：w2-interview 已锁定，锁定块不可移动。");
      if (!ok) {
        demoStepFailed(1, "锁定 w2-interview 失败");
        return;
      }
      setDemoStep(1, "第 1/4 步完成：4 周、4 个里程碑、12 个任务；w2-interview 已锁定。");
      return;
    }
    if (step === 2) {
      let unified = state.unified || {};
      if (!unified.has_draft || unified.read_only) {
        demoStepFailed(2, "当前没有可编辑草案，请先重置演示");
        return;
      }
      let ok = await unifiedAction("/api/unified/draft", {
        patch: { tasks: [{ task_id: "w4-thesis-draft", minutes: 60 }] },
        base_revision: unified.revision
      }, "第 2 步：w4-thesis-draft 已从 180 分钟改为 60 分钟，需求减少 120 分钟。");
      if (!ok) {
        demoStepFailed(2, "减少 120 分钟失败");
        return;
      }
      unified = state.unified || {};
      ok = await unifiedAction("/api/unified/replan", {
        mode: "tradeoff",
        base_revision: unified.revision,
        memory_version: unified.memory ? unified.memory.memory_version : 0,
        budget: { max_tokens: 12000 }
      }, "第 2 步完成：三角色离线协商已生成取舍提案，等待显式确认。");
      if (!ok) {
        demoStepFailed(2, "三角色协商未生成提案");
        return;
      }
      setDemoStep(2, "第 2/4 步完成：需求 1140 分钟；锁定面试不动，提案列出移动项与折叠依据。");
      return;
    }
    if (step === 3) {
      let unified = state.unified || {};
      const proposal = unified.proposal;
      if (!proposal || proposal.status !== "draft") {
        demoStepFailed(3, "当前没有待确认提案");
        return;
      }
      let ok = await unifiedAction("/api/unified/reject", {
        proposal_id: proposal.proposal_id,
        request_id: "demo-reject-" + String(proposal.proposal_id)
      }, "第 3 步：提案已拒绝，计划未修改。");
      if (!ok) {
        demoStepFailed(3, "拒绝提案失败");
        return;
      }
      unified = state.unified || {};
      ok = await unifiedAction("/api/unified/regenerate", {
        base_revision: unified.revision,
        memory_version: unified.memory ? unified.memory.memory_version : 0,
        budget: { max_tokens: 12000 }
      }, "第 3 步完成：已主动重新生成新提案；旧提案留在历史，不自动写入。");
      if (!ok) {
        demoStepFailed(3, "主动重新生成失败");
        return;
      }
      setDemoStep(3, "第 3/4 步完成：拒绝后计划未改；新提案已由用户主动重新生成。");
      return;
    }
    if (step === 4) {
      const unified = state.unified || {};
      const proposal = unified.proposal;
      if (!proposal || proposal.status !== "draft") {
        demoStepFailed(4, "当前没有可确认的待确认提案");
        return;
      }
      const ok = await unifiedAction("/api/unified/confirm", {
        proposal_id: proposal.proposal_id,
        request_id: "demo-confirm-" + String(proposal.proposal_id) + "-" + String(unified.revision || ""),
        current_revision: unified.revision
      }, "第 4 步完成：提案已显式确认并写入四周计划。");
      if (!ok) {
        demoStepFailed(4, "确认提案失败");
        return;
      }
      if (elements.unifiedEvidence) elements.unifiedEvidence.open = true;
      setDemoStep(4, "第 4/4 步完成：已确认；只读证据已展开，完成状态仍为未知。");
    }
  }

  async function runNextUnifiedDemoStep() {
    if (state.demoStep >= 4) {
      setDemoStep(4, "演示已完成（4/4）。点击“重置演示”回到同一合成草案初始态。");
      return;
    }
    await runUnifiedDemoStep(state.demoStep + 1);
  }

  function renderAll() {
    const plan = displayPlan();
    const kind = displayKind();
    renderCapacity(plan, kind);
    renderPlanSurface(plan, kind);
    renderOptions(plan, kind);
    renderSaved();
    renderRecords(plan, kind);
    renderReplan();
    renderMemory();
    updateActions(plan, kind);
    renderFormSource();
    renderProductViews();
    syncPlanModeButtons();
    if (state.state_warning) {
      showFormErrors({
        message: "本地状态文件读取失败，已以空状态启动。",
        next_step: String(state.state_warning)
      });
    }
  }

  function setMobileTab(tab) {
    state.mobileTab = tab;
    document.querySelectorAll(".panel").forEach(function (panel) {
      panel.classList.toggle("is-mobile-active", panel.getAttribute("data-panel") === tab);
    });
    document.querySelectorAll(".mobile-nav button").forEach(function (button) {
      button.classList.toggle("active", button.getAttribute("data-tab") === tab);
    });
  }

  function isNarrow() {
    return window.matchMedia && window.matchMedia("(max-width: 820px)").matches;
  }

  async function api(path, options) {
    const requestOptions = Object.assign({ headers: { "Content-Type": "application/json" } }, options || {});
    const response = await fetch(path, requestOptions);
    let body = null;
    try {
      body = await response.json();
    } catch (error) {
      body = null;
    }
    return { response: response, body: body };
  }

  function showRequestFailure(errorPayload) {
    showFormErrors({
      message: errorPayload && errorPayload.message ? errorPayload.message : "请求未完成",
      next_step: errorPayload && errorPayload.next_step ? errorPayload.next_step : "请确认本地服务仍在运行后重试。"
    });
  }

  async function submitPlan(input, source) {
    invalidateLockQueue();
    showFormErrors(null);
    const draftSource = source === "example" ? "example" : "local";
    const payload = draftSource === "example" ? { source: "example", input: input } : input;
    try {
      const result = await api("/api/plan", {
        method: "POST",
        body: JSON.stringify(payload)
      });
      const body = result.body || {};
      if (result.response.status === 422 || body.status === "invalid") {
        state.last_error = body;
        showFormErrors(body);
        renderAll();
        if (isNarrow()) setMobileTab("input");
        return;
      }
      if (!result.response.ok) {
        showRequestFailure(body.error || body);
        return;
      }
      state.draft_source = body.draft_source || draftSource;
      state.draft = Object.assign({}, body);
      delete state.draft.draft_source;
      state.proposal = null;
      state.replan = null;
      state.draft_rejected = false;
      state.last_error = null;
      state.viewMode = "auto";
      state.selectedOptionId = (body.options && body.options[0] && body.options[0].option_id) || null;
      renderAll();
      if (isNarrow()) setMobileTab("week");
    } catch (error) {
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行，然后刷新页面。" });
    }
  }

  async function confirmSelected() {
    if (!state.selectedOptionId) return;
    invalidateLockQueue();
    const payload = { option_id: state.selectedOptionId };
    if (state.proposal && state.proposal.status === "draft") {
      payload.proposal_id = state.proposal.proposal_id;
      payload.request_id = "confirm-" + state.proposal.proposal_id + "-" + state.selectedOptionId;
      payload.current_revision = state.revision;
    }
    const epoch = ++stateMutationEpoch;
    try {
      const result = await api("/api/confirm", {
        method: "POST",
        body: JSON.stringify(payload)
      });
      const body = result.body || {};
      if (epoch !== stateMutationEpoch) return;
      if (result.response.status === 409 || body.status === "conflict") {
        await loadState();
        showRequestFailure(body.error || body);
        return;
      }
      if (!result.response.ok) {
        showRequestFailure(body.error || body);
        return;
      }
      state.saved = body.saved || state.saved;
      state.proposal = body.proposal || state.proposal;
      state.replan = (body.proposal && body.proposal.replan) || state.replan;
      state.revision = body.revision || state.revision;
      if (Array.isArray(body.locked_block_ids)) {
        state.locked_block_ids = body.locked_block_ids.slice();
      } else if (state.saved && Array.isArray(state.saved.locked_block_ids)) {
        state.locked_block_ids = state.saved.locked_block_ids.slice();
      }
      state.draft = null;
      state.draft_source = null;
      state.draft_rejected = false;
      state.last_error = null;
      state.state_warning = null;
      state.viewMode = "saved";
      showFormErrors(null);
      renderAll();
      if (isNarrow()) setMobileTab("options");
    } catch (error) {
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行后重试。" });
    }
  }

  async function copyExampleDraft() {
    invalidateLockQueue();
    try {
      const result = await api("/api/copy-example", {
        method: "POST",
        body: JSON.stringify({})
      });
      const body = result.body || {};
      if (!result.response.ok) {
        showRequestFailure(body.error || body);
        return;
      }
      state.draft = body.draft || state.draft;
      state.proposal = null;
      state.draft_source = body.draft_source || "local";
      state.form_source = "local";
      state.draft_rejected = false;
      state.last_error = null;
      state.viewMode = "auto";
      state.selectedOptionId = (state.draft && state.draft.options && state.draft.options[0] && state.draft.options[0].option_id) || null;
      showFormErrors(null);
      renderAll();
    } catch (error) {
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行后重试。" });
    }
  }

  async function rejectDraft() {
    invalidateLockQueue();
    const payload = {};
    if (state.proposal && state.proposal.status === "draft") {
      payload.proposal_id = state.proposal.proposal_id;
      payload.request_id = "reject-" + state.proposal.proposal_id;
    }
    const epoch = ++stateMutationEpoch;
    try {
      const result = await api("/api/reject", {
        method: "POST",
        body: JSON.stringify(payload)
      });
      const body = result.body || {};
      if (epoch !== stateMutationEpoch) return;
      if (result.response.status === 409 || body.status === "conflict") {
        await loadState();
        showRequestFailure(body.error || body);
        return;
      }
      if (!result.response.ok) {
        showRequestFailure(body.error || body);
        return;
      }
      state.proposal = body.proposal || state.proposal;
      state.saved = body.saved || state.saved;
      if (body.revision) state.revision = body.revision;
      if (Array.isArray(body.locked_block_ids)) {
        state.locked_block_ids = body.locked_block_ids.slice();
      }
      state.draft_rejected = true;
      state.viewMode = "auto";
      renderAll();
      if (isNarrow()) setMobileTab("input");
    } catch (error) {
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行后重试。" });
    }
  }

  function lockPlanKey() {
    const saved = state.saved;
    if (!saved) return null;
    return String(saved.saved_at || "") + "|" + String(saved.selected_option_id || "");
  }

  function invalidateLockQueue() {
    lockChainId += 1;
    lockChainRevision = null;
    lockChainPlanKey = null;
    const pending = lockQueue.splice(0);
    pending.forEach(function (entry) {
      if (entry && typeof entry.resolve === "function") {
        entry.resolve({ ok: false, status: "invalidated" });
      }
    });
  }

  function updateLocks(blockIds) {
    const requested = Array.isArray(blockIds) ? blockIds.slice() : [];
    const planKey = lockPlanKey();
    if (lockQueueActive && lockChainRevision === null) {
      return Promise.resolve({ ok: false, status: "invalidated" });
    }
    const startsChain = !lockQueueActive && lockQueue.length === 0;
    if (startsChain) {
      lockChainId += 1;
      lockChainRevision = state.revision;
      lockChainPlanKey = planKey;
    } else if (planKey !== lockChainPlanKey) {
      invalidateLockQueue();
      lockChainId += 1;
      lockChainRevision = state.revision;
      lockChainPlanKey = planKey;
    }
    let resolveEntry;
    const done = new Promise(function (resolve) { resolveEntry = resolve; });
    const entry = {
      blockIds: requested,
      intentBaseRevision: state.revision,
      chainId: lockChainId,
      planKey: planKey,
      isFirst: startsChain,
      resolve: resolveEntry
    };
    lockQueue.push(entry);
    if (!lockQueueActive) {
      lockQueueActive = true;
      lockRequestChain = drainLockQueue().catch(function () {});
    }
    return done;
  }

  async function drainLockQueue() {
    while (lockQueue.length > 0) {
      const entry = lockQueue.shift();
      if (entry.chainId !== lockChainId || entry.planKey !== lockPlanKey()) {
        entry.resolve({ ok: false, status: "invalidated" });
        continue;
      }
      let baseRevision = entry.intentBaseRevision;
      if (!entry.isFirst) {
        if (lockChainRevision === null) {
          entry.resolve({ ok: false, status: "invalidated" });
          continue;
        }
        baseRevision = lockChainRevision;
      }
      const result = await sendLockUpdate(entry, baseRevision);
      entry.resolve(result);
      if (!result || !result.ok) {
        invalidateLockQueue();
      }
    }
    lockQueueActive = false;
  }

  async function sendLockUpdate(entry, baseRevision) {
    const epoch = ++stateMutationEpoch;
    try {
      const result = await api("/api/locks", {
        method: "POST",
        body: JSON.stringify({ block_ids: entry.blockIds, base_revision: baseRevision })
      });
      const body = result.body || {};
      if (entry.chainId !== lockChainId) {
        if (result.response && result.response.ok) await loadState();
        return { ok: false, status: "invalidated" };
      }
      if (epoch !== stateMutationEpoch) return { ok: false, status: "invalidated" };
      if (result.response.status === 409 || body.status === "conflict") {
        invalidateLockQueue();
        await loadState();
        showRequestFailure(body.error || {
          message: "锁定版本已过期，已刷新当前状态。",
          next_step: "请确认最新锁与版本后再操作。"
        });
        return { ok: false, status: "conflict" };
      }
      if (!result.response.ok) {
        invalidateLockQueue();
        await loadState();
        showRequestFailure(body.error || body);
        return { ok: false, status: "http_error" };
      }
      if (!body.revision) {
        invalidateLockQueue();
        await loadState();
        showRequestFailure({
          message: "锁定响应缺少版本，已刷新当前状态。",
          next_step: "请确认最新锁与版本后再操作。"
        });
        return { ok: false, status: "missing_revision" };
      }
      state.locked_block_ids = Array.isArray(body.locked_block_ids)
        ? body.locked_block_ids.slice()
        : [];
      state.revision = body.revision;
      lockChainRevision = body.revision;
      const previousProposal = state.proposal;
      state.saved = body.saved || state.saved;
      let proposalInvalidated = false;
      if (state.saved && state.saved.proposal) {
        state.proposal = state.saved.proposal;
        if (state.proposal.replan) state.replan = state.proposal.replan;
        if (
          previousProposal
          && previousProposal.status === "draft"
          && state.proposal.proposal_id === previousProposal.proposal_id
          && state.proposal.status !== "draft"
        ) {
          proposalInvalidated = true;
          state.draft = null;
          state.draft_source = null;
          state.draft_rejected = false;
          state.selectedOptionId = (state.saved && state.saved.selected_option_id) || state.selectedOptionId;
          state.viewMode = "saved";
        }
      }
      if (proposalInvalidated) {
        showFormErrors({
          message: "锁已更新，旧重排提案已失效。",
          next_step: "请重新生成重排提案后再确认。"
        });
      } else {
        showFormErrors(null);
      }
      renderAll();
      return { ok: true };
    } catch (error) {
      if (entry.chainId !== lockChainId) return { ok: false, status: "invalidated" };
      invalidateLockQueue();
      await loadState();
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行后重试。" });
      return { ok: false, status: "network_error" };
    }
  }

  async function runReplan() {
    if (!state.saved) {
      showRequestFailure({ message: "尚无已保存计划", next_step: "请先确认保存一个可行计划。" });
      return;
    }
    invalidateLockQueue();
    const input = Object.assign({}, state.saved.input || {});
    const start = elements.conflictStart.value;
    const end = elements.conflictEnd.value;
    const label = elements.conflictLabel.value.trim();
    if (start || end || label) {
      const busy = Array.isArray(input.busy) ? input.busy.slice() : [];
      busy.push({ start: start, end: end, label: label || "忙碌" });
      input.busy = busy;
    }
    const epoch = ++stateMutationEpoch;
    try {
      const result = await api("/api/replan", {
        method: "POST",
        body: JSON.stringify({ input: input, locked_block_ids: state.locked_block_ids })
      });
      const body = result.body || {};
      if (epoch !== stateMutationEpoch) return;
      if (body.status === "conflict") {
        await loadState();
        showRequestFailure(body.error || body);
        return;
      }
      if (!result.response.ok) {
        showRequestFailure(body.error || {
          message: "重排输入无效",
          next_step: (body.reasons || []).join("；")
        });
        return;
      }
      state.replan = body.replan || state.replan;
      if (body.status === "feasible" && body.proposal && body.proposal.plan) {
        state.proposal = body.proposal;
        state.draft = body.proposal.plan;
        state.draft_source = "local";
        state.draft_rejected = false;
        state.revision = body.revision || state.revision;
        if (Array.isArray(body.locked_block_ids)) {
          state.locked_block_ids = body.locked_block_ids.slice();
        }
        state.selectedOptionId = body.proposal.selected_option_id;
        state.viewMode = "auto";
        showFormErrors(null);
        renderAll();
        if (isNarrow()) setMobileTab("options");
        return;
      }
      renderAll();
      showRequestFailure({
        message: "重排未生成提案：" + String(body.status || "unknown"),
        next_step: (body.reasons || []).join("；") || "请检查锁定块与忙碌时段。"
      });
    } catch (error) {
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行后重试。" });
    }
  }

  async function revokeMemory(sourceId) {
    try {
      const result = await api("/api/memory/revoke", {
        method: "POST",
        body: JSON.stringify({ source_id: sourceId })
      });
      const body = result.body || {};
      if (!result.response.ok) {
        showRequestFailure(body.error || body);
        return;
      }
      state.memory = body.memory || state.memory;
      renderAll();
    } catch (error) {
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行后重试。" });
    }
  }

  async function loadState() {
    invalidateLockQueue();
    const loadSeq = ++stateLoadSeq;
    const epochAtStart = stateMutationEpoch;
    try {
      const result = await api("/api/plan", { method: "GET" });
      if (loadSeq !== stateLoadSeq || epochAtStart !== stateMutationEpoch) return;
      if (!result.response.ok || !result.body) {
        showRequestFailure(result.body && result.body.error ? result.body.error : null);
        return;
      }
      Object.assign(state, result.body);
      state.draft_source = result.body.draft_source || (state.draft ? "local" : null);
      state.viewMode = "auto";
      state.last_error = result.body.last_error || null;
      if (state.proposal && state.proposal.status === "draft" && state.proposal.plan) {
        state.draft = state.proposal.plan;
        state.draft_source = "local";
        state.replan = state.proposal.replan || state.replan;
        state.selectedOptionId = state.proposal.selected_option_id;
        fillForm(state.proposal.input_snapshot || (state.saved && state.saved.input) || {}, "local");
      } else if (state.saved) {
        fillForm(state.saved.input, "local");
        state.selectedOptionId = state.saved.selected_option_id;
      } else {
        fillForm(state.sample_input, "example");
        state.selectedOptionId = (state.draft && state.draft.options && state.draft.options[0] && state.draft.options[0].option_id) || null;
      }
      renderAll();
      if (state.last_error) showFormErrors(state.last_error);
    } catch (error) {
      showRequestFailure({ message: "无法连接本地服务", next_step: "请确认服务仍在运行，然后刷新页面。" });
    }
  }

  elements.form.addEventListener("submit", function (event) {
    event.preventDefault();
    submitPlan(collectInput(), state.form_source);
  });
  elements.addBusy.addEventListener("click", function () {
    addBusyRow(null);
  });
  elements.newLocal.addEventListener("click", function () {
    invalidateLockQueue();
    fillForm({}, "local");
    state.last_error = null;
    state.viewMode = "auto";
    showFormErrors(null);
    renderAll();
    if (isNarrow()) setMobileTab("input");
    elements.goal.focus();
  });
  elements.loadSample.addEventListener("click", function () {
    fillForm(state.sample_input, "example");
    submitPlan(state.sample_input, "example");
  });
  elements.loadGapSample.addEventListener("click", function () {
    fillForm(state.gap_sample_input, "example");
    submitPlan(state.gap_sample_input, "example");
  });
  elements.copyExample.addEventListener("click", copyExampleDraft);
  elements.confirmBtn.addEventListener("click", confirmSelected);
  elements.rejectBtn.addEventListener("click", rejectDraft);
  elements.replanBtn.addEventListener("click", runReplan);
  elements.viewSavedBtn.addEventListener("click", function () {
    invalidateLockQueue();
    state.viewMode = "saved";
    renderAll();
    if (isNarrow()) setMobileTab("week");
  });
  elements.viewDraftBtn.addEventListener("click", function () {
    invalidateLockQueue();
    state.viewMode = "auto";
    renderAll();
    if (isNarrow()) setMobileTab("week");
  });
  elements.unifiedLoadExample.addEventListener("click", function () {
    unifiedAction("/api/unified/load-example", { variant: "feasible" }, "已加载四周可行示例。");
  });
  elements.unifiedLoadGap.addEventListener("click", function () {
    unifiedAction("/api/unified/load-gap-example", {}, "已加载四周缺口反例。");
  });
  elements.unifiedCopy.addEventListener("click", function () {
    unifiedAction("/api/unified/copy-example", {}, "已复制为可编辑草案，任务 ID 保持不变。");
  });
  elements.unifiedRefresh.addEventListener("click", function () {
    loadUnifiedState();
  });
  elements.unifiedDraftForm.addEventListener("submit", function (event) {
    event.preventDefault();
    saveUnifiedDraft();
  });
  elements.unifiedApplyMemory.addEventListener("click", function () {
    unifiedAction("/api/unified/memory", {
      enabled: elements.unifiedMemoryEnabled.checked,
      owner_id: elements.unifiedOwnerId.value.trim()
    }, elements.unifiedMemoryEnabled.checked ? "分层记忆设置已应用。" : "分层记忆已关闭，未读取历史。");
  });
  elements.unifiedSeedMemory.addEventListener("click", function () {
    unifiedAction("/api/unified/memory/seed", {}, "离线合成分层记忆已初始化。");
  });
  elements.unifiedMemoryBody.addEventListener("click", function (event) {
    const target = event.target;
    const button = target && typeof target.closest === "function" ? target.closest("[data-unified-revoke]") : null;
    if (!button) return;
    const sourceId = button.getAttribute("data-unified-revoke") || "";
    if (sourceId) unifiedAction("/api/unified/memory/revoke", { source_id: sourceId }, "已显式撤回来源，旧提案已失效。");
  });
  elements.unifiedRoutine.addEventListener("click", function () {
    replanUnified("routine");
  });
  elements.unifiedTradeoff.addEventListener("click", function () {
    replanUnified("tradeoff");
  });
  elements.unifiedConfirm.addEventListener("click", confirmUnifiedProposal);
  elements.unifiedReject.addEventListener("click", rejectUnifiedProposal);
  elements.unifiedDemoReset.addEventListener("click", function () {
    resetUnifiedDemo(false);
  });
  elements.unifiedDemoNext.addEventListener("click", runNextUnifiedDemoStep);
  document.querySelectorAll(".mobile-nav button").forEach(function (button) {
    button.addEventListener("click", function () {
      setMobileTab(button.getAttribute("data-tab") || "input");
    });
  });
  document.querySelectorAll(".view-tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      setView(tab.getAttribute("data-view") || "plan");
    });
    tab.addEventListener("keydown", function (event) {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight" && event.key !== "Home" && event.key !== "End") return;
      event.preventDefault();
      const order = ["plan", "goals", "coach", "unified"];
      const current = order.indexOf(tab.getAttribute("data-view") || "plan");
      const target = event.key === "Home"
        ? order[0]
        : event.key === "End"
          ? order[order.length - 1]
          : order[(current + (event.key === "ArrowRight" ? 1 : -1) + order.length) % order.length];
      setView(target);
      const targetId = target === "goals" ? "viewTabGoals" : target === "coach" ? "viewTabCoach" : target === "unified" ? "viewTabUnified" : "viewTabPlan";
      const nextTab = document.getElementById(targetId);
      if (nextTab && typeof nextTab.focus === "function") nextTab.focus();
    });
  });
  document.querySelectorAll("[data-plan-mode]").forEach(function (button) {
    button.addEventListener("click", function () {
      setPlanMode(button.getAttribute("data-plan-mode") || "week");
    });
  });
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("hashchange", function () {
      const hashView = viewFromLocation();
      if (hashView && hashView !== state.view) setView(hashView);
    });
  }
  state.planMode = safeStorageGet("goalpilot.planMode") === "day" ? "day" : "week";
  const initialView = viewFromLocation() || safeStorageGet("goalpilot.view") || "plan";
  setView(initialView);
  syncPlanModeButtons();

  loadState();
})();
</script>
</body>
</html>
'''


def render_local_page() -> str:
    """Return the complete local-app HTML document."""

    return LOCAL_PAGE_HTML


__all__ = ["LOCAL_PAGE_HTML", "render_local_page"]
