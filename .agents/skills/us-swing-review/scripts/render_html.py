"""Validate daily review JSON (SSOT v1.0/v1.1) and render offline dark HTML dashboard with ToS Order Copy & Free-Roll Tracker."""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import List

from common import DATA_DIR, REPORTS_DIR
from validate_review import validate_review_dict

DAILY_DIR = DATA_DIR / "daily"


def esc(val) -> str:
    return html.escape(str(val if val is not None else "—"))


def fmt_pct(val, plus: bool = True) -> str:
    if val is None:
        return "—"
    v = float(val)
    cls = "pos" if v > 0 else ("neg" if v < 0 else "neu")
    s = f"{v:+.2f}%" if plus else f"{v:.1f}%"
    return f'<span class="{cls}">{s}</span>'


def ticker_pill(sym: str) -> str:
    clean = sym.split("(")[0].split("（")[0].strip().upper()
    return f'<span class="ticker" data-sym="{esc(clean)}">{esc(sym)}</span>'


def moat_pill(moat_tier: str | None) -> str:
    if moat_tier == "CORE_MOAT":
        return '<span class="badge badge-blue">🏰 核心壁垒</span>'
    if moat_tier == "EMERGING_MOAT":
        return '<span class="badge badge-purple">🚀 成长新贵</span>'
    return ""


def copy_btn(cmd: str, label: str = "📋 复制 ToS 指令") -> str:
    if not cmd or cmd.startswith("#"):
        return ""
    return f'<button class="copy-btn" data-clip="{esc(cmd)}" type="button">{esc(label)}</button>'


def badge_participation(p: str) -> str:
    m = {
        "跟踪": "badge-green",
        "观察": "badge-amber",
        "降权": "badge-orange",
        "不宜新开": "badge-red",
    }
    return f'<span class="badge {m.get(p, "badge-gray")}">{esc(p)}</span>'


def badge_tier(t: str) -> str:
    m = {"T1": "badge-blue", "T2": "badge-purple", "伴生": "badge-gray", "脉冲": "badge-amber"}
    return f'<span class="badge {m.get(t, "badge-gray")}">{esc(t)}</span>'


def render_portfolio_section(data: dict) -> str:
    ps = data.get("portfolioSummary")
    actions = data.get("positionActions", [])
    if not ps:
        return ""

    heat = float(ps.get("openHeatPct", 0.0))
    max_heat = float(ps.get("maxOpenHeatPct", 3.0))
    pct_bar = min(100.0, (heat / max_heat * 100.0) if max_heat > 0 else 0.0)
    bar_cls = "bar-red" if heat >= max_heat else ("bar-amber" if heat >= max_heat * 0.7 else "bar-green")
    gate_cls = "pos" if ps.get("canOpenNew") else "warn"

    if actions:
        p_rows = []
        for p in actions:
            is_free = p.get("riskState") == "RISK_FREE"
            st_badge = (
                '<span class="badge badge-green">🟢 无风险底仓</span>'
                if is_free
                else '<span class="badge badge-red">🔴 有风险仓位</span>'
            )
            r_cls = "pos" if p["unrealizedR"] > 0 else ("neg" if p["unrealizedR"] < 0 else "neu")
            p_rows.append(
                f"""<tr>
                  <td>{ticker_pill(p['symbol'])}<div class="sub-line">{esc(' / '.join(p.get('themes', [])))}</div></td>
                  <td>{st_badge}<div class="sub-line">{p['shares']} 股 · 占 {p.get('weightPct', 0):.1f}%</div></td>
                  <td>成本 <b>${p['entryPrice']:.2f}</b><div class="sub-line">止损 <span class="neg">${p['stopPrice']:.2f}</span></div></td>
                  <td><b>${p['close']:.2f}</b> {fmt_pct(p['pct1d'])}<div class="sub-line">在险 {p['openRiskPct']:.2f}%</div></td>
                  <td><span class="{r_cls}"><b>{p['unrealizedR']:+.2f}R</b></span><div class="sub-line">{fmt_pct(p['unrealizedPct'])}</div></td>
                  <td class="wrap"><b>{esc(p['verdictLabel'])}</b><div class="sub-line">{esc(p['reason'])}</div></td>
                  <td class="wrap"><code class="tos-code">{esc(p['tosOrder'])}</code><div>{copy_btn(p['tosOrder'], '📋 复制改单/平仓')}</div></td>
                </tr>"""
            )
        pos_body = f"""<div class="tbl-wrap">
          <table>
            <thead><tr><th>持仓代码</th><th>风险状态</th><th>成本 / 止损</th><th>现价 / 在险</th><th>浮动 R</th><th>今日去留裁决</th><th>thinkorswim 指令</th></tr></thead>
            <tbody>{''.join(p_rows)}</tbody>
          </table>
        </div>"""
    else:
        pos_body = (
            '<div class="empty-pos">当前空仓（<code>data/positions.json</code> 无持仓记录，支持手改或运行 '
            '<code>sync_tos_csv.py</code> 导入 thinkorswim CSV）。账户 100% 现金无风险状态。</div>'
        )

    return f"""<section class="port-sec">
      <h2>0. 账户在险阀门 &amp; 手上持仓去留裁决（My Positions · Free-Roll Tracker）
        <span class="hint">净值 ${ps['accountEquity']:,.0f} · 总仓位 {ps['totalExposurePct']:.1f}% (🟢无风险 {ps['riskFreeCount']} / 🔴有风险 {ps['atRiskCount']})</span>
      </h2>
      <div class="heat-bar-box">
        <div class="heat-meta">
          <span>未推保本总在险敞口 (Open Heat): <b>{heat:.2f}%</b> / {max_heat:.1f}% 上限</span>
          <span class="{gate_cls}">{esc(ps.get('gateNote', ''))}</span>
        </div>
        <div class="heat-track"><div class="heat-fill {bar_cls}" style="width:{pct_bar:.1f}%"></div></div>
      </div>
      {pos_body}
    </section>"""


def render_dashboard_html(data: dict, all_dates: List[str], *, embedded_pages: dict | None = None) -> str:
    date = data["date"]
    r = data["regime"]
    r_status = r["status"]
    regime_cls = {"GREEN": "regime-green", "YELLOW": "regime-yellow", "RED": "regime-red"}.get(r_status, "regime-yellow")

    opts = []
    for d in sorted(all_dates, reverse=True):
        sel = " selected" if d == date else ""
        val = d if embedded_pages is not None else f"{d}-us-swing-review.html"
        opts.append(f'<option value="{val}"{sel}>{d}</option>')
    onchange_js = "switchEmbeddedDate(this.value)" if embedded_pages is not None else "if(this.value)location.href=this.value"
    date_select = (
        f'<select id="dateSwitcher" class="date-select" onchange="{onchange_js}">'
        + "".join(opts)
        + "</select>"
    )
    idx_link_html = "" if embedded_pages is not None else '<a class="idx-link" href="index.html">全部历史归档</a>'

    bench_cards = []
    for b in data.get("benchmarks", []):
        bench_cards.append(
            f"""<div class="stat-card">
              <div class="stat-top"><span class="stat-label">{esc(b['symbol'])}</span><span class="stat-sub">{esc(b['trend'])}</span></div>
              <div class="stat-val">{b['close']:.2f} <span class="stat-delta">{fmt_pct(b['pct1d'])}</span></div>
              <div class="stat-meta">5D {fmt_pct(b['pct5d'])} · 距20E {fmt_pct(b['vs20emaPct'])} · 距50S {fmt_pct(b['vs50smaPct'])} · 派发日 <b>{b['distDays']}</b></div>
            </div>"""
        )

    vix_cls = "neg" if r["vix"] >= 22 else ("pos" if r["vix"] < 18 else "warn")
    b20_cls = "pos" if r["breadthAbove20Pct"] >= 55 else ("neg" if r["breadthAbove20Pct"] < 35 else "warn")
    r5_cls = "pos" if r["ratio5d3Pct"] >= 1.1 else ("neg" if r["ratio5d3Pct"] < 0.8 else "warn")

    macro_card = f"""<div class="stat-card">
      <div class="stat-top"><span class="stat-label">宏观风险 (VIX / US10Y)</span><span class="stat-sub">5D 变动</span></div>
      <div class="stat-val"><span class="{vix_cls}">{r['vix']:.2f}</span> <span class="stat-sep">/</span> {r['tnx']:.2f}%</div>
      <div class="stat-meta">VIX 5D {fmt_pct(r.get('vixChg5dPct'))} · TNX 5D {fmt_pct(r.get('tnxChg5dPct'))}</div>
    </div>"""

    breadth_card = f"""<div class="stat-card">
      <div class="stat-top"><span class="stat-label">核心池内部宽度</span><span class="stat-sub">Stockbee 风格</span></div>
      <div class="stat-val"><span class="{b20_cls}">{r['breadthAbove20Pct']:.1f}%</span> <span class="stat-sub">&gt;20E</span> · {r['breadthAbove50Pct']:.1f}% <span class="stat-sub">&gt;50S</span></div>
      <div class="stat-meta">今日±3%: <span class="pos">+{r['up3Count']}</span> / <span class="neg">-{r['dn3Count']}</span> · 5D/10D比: <span class="{r5_cls}">{r['ratio5d3Pct']}</span> / {r['ratio10d3Pct']}</div>
    </div>"""

    feat_html = []
    for f in data.get("marketFeatures", []):
        c_cls = f"callout-{f['callout']}" if f.get("callout") else "callout-info"
        feat_html.append(
            f'<div class="callout {c_cls}"><div class="callout-title">{esc(f["label"])}</div><div class="callout-body">{esc(f["body"])}</div></div>'
        )

    ml_rows = []
    for m in data.get("mainlines", []):
        leaders_html = " ".join(ticker_pill(x) for x in m.get("leaders", []))
        ml_rows.append(
            f"""<tr>
              <td>{badge_tier(m['tier'])} <b>{esc(m['theme'])}</b><div class="sub-line">{esc(m['resonanceStatus'])}</div></td>
              <td><b>{esc(m['stage'])}</b><div class="sub-line">{esc(m['prevStatus'])} → {esc(m['currStatus'])}</div></td>
              <td>{esc(m['upTodayRatio'])}<div class="sub-line">&gt;20E: {m['above20Pct']:.0f}%</div></td>
              <td>5D {fmt_pct(m['avg5dPct'])}<div class="sub-line">20D {fmt_pct(m['avg20dPct'])}</div></td>
              <td>{leaders_html}</td>
              <td class="wrap">{esc(m['catalyst'])}</td>
              <td>{badge_participation(m['participation'])}</td>
              <td class="wrap"><b>验证:</b> {esc(m['keyValidation'])}<br><b>证伪:</b> {esc(m['falsification'])}</td>
            </tr>"""
        )

    fade_rows = []
    for f in data.get("fadingThemes", []):
        fade_rows.append(
            f"""<tr>
              <td><b>{esc(f['theme'])}</b></td>
              <td><span class="badge badge-red">{esc(f['subStage'])}</span></td>
              <td>{f['above20Pct']:.0f}%</td>
              <td>5D {fmt_pct(f['avg5dPct'])} / 20D {fmt_pct(f['avg20dPct'])}</td>
              <td>{esc(f['reason'])}</td>
              <td>{esc(f['capitalFlowTo'])}</td>
              <td class="wrap">{esc(f['riskHint'])}</td>
            </tr>"""
        )

    fl_rows = []
    for s in data.get("focusList", []):
        tags_html = " ".join(f'<span class="tag">{esc(t)}</span>' for t in s.get("setups", [])) or "—"
        themes_txt = " / ".join(s.get("themes", []))
        avwap_txt = fmt_pct(s.get("eventAvwapDiffPct")) if s.get("eventAvwapDiffPct") is not None else "—"
        atr_cls = "warn" if s["dist20emaAtr"] > 2.0 else "pos"
        warn_html = f'<div class="warn-line">⚠️ {esc(s["riskWarning"])}</div>' if s.get("riskWarning") else ""
        moat_html = moat_pill(s.get("moatTier"))
        tos_obj = s.get("tosOrder") or {}
        tos_html = ""
        if tos_obj.get("primaryClipboard"):
            p_clip = tos_obj["primaryClipboard"]
            s_leg = tos_obj.get("ocoStopLeg", "")
            l_leg = tos_obj.get("ocoLockLeg", "")
            if not p_clip.startswith("#"):
                oco_txt = f"{s_leg} | {l_leg}" if (s_leg and l_leg) else s_leg
                tos_html = (
                    f'<div class="tos-box"><code class="tos-code">{esc(p_clip)}</code>'
                    f'<div class="btn-row">{copy_btn(p_clip, "📋 复制主单")}{copy_btn(oco_txt, "📋 复制OCO止损/锁利腿")}</div>'
                    f'<div class="sub-line">{esc(tos_obj.get("freeRollNote", ""))}</div></div>'
                )
            else:
                tos_html = f'<div class="sub-line">{esc(tos_obj.get("freeRollNote", p_clip))}</div>'

        fl_rows.append(
            f"""<tr>
              <td>{ticker_pill(s['symbol'])} {moat_html}<div class="sub-line">{esc(themes_txt)}</div><div class="sub-line">{esc(s['themeResonance'])}</div></td>
              <td><b>${s['close']:.2f}</b><div class="sub-line">1D {fmt_pct(s['pct1d'])} · 5D {fmt_pct(s['pct5d'])}</div></td>
              <td>ADR <b>{s['adr20Pct']:.2f}%</b><div class="sub-line">RVOL {s['rvol']:.2f}x</div></td>
              <td><span class="{atr_cls}">{s['dist20emaAtr']:+.1f}x ATR</span><div class="sub-line">AVWAP {avwap_txt}</div></td>
              <td>{tags_html}</td>
              <td>{badge_participation(s['participation'])}</td>
              <td class="wrap"><b>计划:</b> {esc(s['entryPlan'])}<br><b>硬止损:</b> <span class="neg">${s['stopPrice']:.2f}</span> ({esc(s['stopVsAdr'])}){tos_html}</td>
              <td class="wrap">{esc(s['catalyst'])}{warn_html}</td>
            </tr>"""
        )

    avoid_html = []
    for a in data.get("avoidWarnings", []):
        avoid_html.append(
            f'<div class="avoid-card"><div>{ticker_pill(a["symbol"])} <span class="badge badge-red">{esc(a["reason"])}</span></div><div class="avoid-body">{esc(a["detail"])}</div></div>'
        )
    avoid_block = "".join(avoid_html) if avoid_html else '<div class="muted">今日无新增重大排雷预警。</div>'

    rvol_rows = []
    for x in data.get("highRvolWatch", []):
        rvol_rows.append(
            f"""<tr>
              <td>{ticker_pill(x['symbol'])}</td>
              <td>{esc(x['theme'])}</td>
              <td>${x['close']:.2f}</td>
              <td>{fmt_pct(x['pct1d'])}</td>
              <td>{fmt_pct(x['gapPct'])}</td>
              <td><b>{x['rvol']:.2f}x</b></td>
              <td class="wrap">{esc(x['note'])}</td>
            </tr>"""
        )

    etf_rows = []
    for e in data.get("sectorEtfs", []):
        etf_rows.append(
            f"""<tr>
              <td><b>{esc(e['symbol'])}</b> {esc(e['name'])}</td>
              <td>{fmt_pct(e['pct1d'])}</td>
              <td>{fmt_pct(e['pct5d'])}</td>
              <td>{fmt_pct(e['pct20d'])}</td>
              <td>{fmt_pct(e['rs20vsSpy'])}</td>
              <td>{'<span class="pos">是</span>' if e['above20ema'] else '<span class="neg">否</span>'}</td>
            </tr>"""
        )

    plan = data.get("nextDayPlan", {})
    open_items = "".join(f"<li>{ticker_pill(x)}</li>" for x in plan.get("openingOrder", []))
    trig_items = "".join(f"<li>{esc(x)}</li>" for x in plan.get("keyTriggers", []))
    conc = data.get("conclusion", {})
    portfolio_html = render_portfolio_section(data)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>美股护城河波段 ToS 复盘看板 · {esc(date)}</title>
<style>
  :root {{
    --bg: #0b0f17; --card: #111827; --card2: #161f30; --border: #1f2937;
    --text: #e5e7eb; --muted: #9ca3af; --green: #22c55e; --red: #ef4444;
    --amber: #f59e0b; --blue: #38bdf8; --purple: #a78bfa; --hl: rgba(56,189,248,0.28);
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
  .wrap-page {{ max-width: 1460px; margin: 0 auto; padding: 20px 24px 60px; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; padding-bottom: 16px; border-bottom: 1px solid var(--border); margin-bottom: 18px; }}
  h1 {{ margin: 0; font-size: 22px; letter-spacing: -0.3px; }}
  .subtitle {{ color: var(--muted); font-size: 13px; margin-top: 4px; }}
  .hdr-right {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .regime-pill {{ padding: 6px 14px; border-radius: 999px; font-weight: 700; font-size: 13px; }}
  .regime-green {{ background: rgba(34,197,94,0.16); color: var(--green); border: 1px solid rgba(34,197,94,0.4); }}
  .regime-yellow {{ background: rgba(245,158,11,0.16); color: var(--amber); border: 1px solid rgba(245,158,11,0.4); }}
  .regime-red {{ background: rgba(239,68,68,0.16); color: var(--red); border: 1px solid rgba(239,68,68,0.4); }}
  .date-select, .idx-link {{ background: var(--card2); color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 6px 10px; font-size: 13px; text-decoration: none; cursor: pointer; }}
  .stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; margin-bottom: 18px; }}
  .stat-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }}
  .stat-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }}
  .stat-label {{ font-size: 13px; font-weight: 600; color: var(--muted); }}
  .stat-sub {{ font-size: 12px; color: var(--muted); }}
  .stat-val {{ font-size: 21px; font-weight: 700; margin-bottom: 4px; }}
  .stat-delta {{ font-size: 14px; font-weight: 600; margin-left: 6px; }}
  .stat-meta {{ font-size: 12px; color: var(--muted); }}
  .stat-sep {{ color: var(--muted); margin: 0 4px; }}
  .callouts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; margin-bottom: 20px; }}
  .callout {{ background: var(--card); border-radius: 10px; padding: 12px 14px; border-left: 4px solid var(--blue); border-top: 1px solid var(--border); border-right: 1px solid var(--border); border-bottom: 1px solid var(--border); }}
  .callout-danger {{ border-left-color: var(--red); }}
  .callout-warning {{ border-left-color: var(--amber); }}
  .callout-success {{ border-left-color: var(--green); }}
  .callout-title {{ font-weight: 700; font-size: 13px; margin-bottom: 4px; }}
  .callout-body {{ font-size: 13px; color: #d1d5db; }}
  section {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; margin-bottom: 18px; }}
  .port-sec {{ border-color: rgba(56,189,248,0.4); }}
  .heat-bar-box {{ background: var(--card2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; margin-bottom: 12px; }}
  .heat-meta {{ display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; font-size: 12.5px; margin-bottom: 6px; }}
  .heat-track {{ width: 100%; height: 8px; background: #0b0f17; border-radius: 999px; overflow: hidden; }}
  .heat-fill {{ height: 100%; border-radius: 999px; transition: width 0.25s; }}
  .bar-green {{ background: var(--green); }}
  .bar-amber {{ background: var(--amber); }}
  .bar-red {{ background: var(--red); }}
  .empty-pos {{ font-size: 13px; color: var(--muted); padding: 6px 2px; }}
  .tos-box {{ margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--border); }}
  .tos-code {{ display: inline-block; background: #0b0f17; color: #7dd3fc; border: 1px solid var(--border); border-radius: 5px; padding: 2px 6px; font-size: 11.5px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-all; }}
  .btn-row {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }}
  .copy-btn {{ background: rgba(56,189,248,0.14); color: var(--blue); border: 1px solid rgba(56,189,248,0.35); border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 600; cursor: pointer; }}
  .copy-btn:hover {{ background: rgba(56,189,248,0.28); }}
  h2 {{ margin: 0 0 12px; font-size: 16px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }}
  .hint {{ font-size: 12px; color: var(--muted); font-weight: 400; }}
  .tbl-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 10px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ color: var(--muted); font-weight: 600; font-size: 12px; white-space: nowrap; background: var(--card2); }}
  td.wrap {{ min-width: 200px; max-width: 380px; }}
  .sub-line {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  .warn-line {{ font-size: 12px; color: var(--amber); margin-top: 4px; }}
  .pos {{ color: var(--green); font-weight: 600; }}
  .neg {{ color: var(--red); font-weight: 600; }}
  .warn {{ color: var(--amber); font-weight: 600; }}
  .neu, .muted {{ color: var(--muted); }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; white-space: nowrap; }}
  .badge-green {{ background: rgba(34,197,94,0.16); color: var(--green); }}
  .badge-red {{ background: rgba(239,68,68,0.16); color: var(--red); }}
  .badge-amber {{ background: rgba(245,158,11,0.16); color: var(--amber); }}
  .badge-orange {{ background: rgba(249,115,22,0.18); color: #fb923c; }}
  .badge-blue {{ background: rgba(56,189,248,0.16); color: var(--blue); }}
  .badge-purple {{ background: rgba(167,139,250,0.16); color: var(--purple); }}
  .badge-gray {{ background: rgba(156,163,175,0.15); color: #d1d5db; }}
  .tag {{ display: inline-block; background: var(--card2); border: 1px solid var(--border); padding: 2px 6px; border-radius: 5px; font-size: 11px; margin: 0 3px 3px 0; color: var(--blue); }}
  .ticker {{ display: inline-block; background: rgba(56,189,248,0.10); border: 1px solid rgba(56,189,248,0.28); color: #e0f2fe; padding: 2px 7px; border-radius: 6px; font-weight: 700; font-size: 12px; cursor: pointer; margin: 0 3px 3px 0; transition: all 0.15s; }}
  .ticker:hover {{ background: rgba(56,189,248,0.25); }}
  .ticker.active-hl {{ background: var(--blue); color: #0b0f17; box-shadow: 0 0 0 3px var(--hl); }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 16px; }}
  .avoid-card {{ background: rgba(239,68,68,0.08); border: 1px solid rgba(239,68,68,0.3); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }}
  .avoid-body {{ font-size: 13px; color: #fecaca; margin-top: 4px; }}
  .toast {{ position: fixed; bottom: 24px; right: 24px; background: #0284c7; color: #fff; padding: 8px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 600; opacity: 0; pointer-events: none; transition: opacity 0.2s; z-index: 999; }}
  .toast.show {{ opacity: 1; }}
  ol, ul {{ margin: 6px 0 0 18px; padding: 0; font-size: 13px; }}
  li {{ margin-bottom: 6px; }}
  footer {{ text-align: center; color: var(--muted); font-size: 12px; margin-top: 24px; }}
</style>
</head>
<body>
<div class="wrap-page">
  <header>
    <div>
      <h1>美股护城河高弹性波段 · ToS 日复盘工作台 · {esc(date)}</h1>
      <div class="subtitle">{esc(data['subtitle'])}</div>
    </div>
    <div class="hdr-right">
      <span class="regime-pill {regime_cls}">{esc(r['label'])}</span>
      {idx_link_html}
      {date_select}
    </div>
  </header>

  {portfolio_html}

  <div class="stats-grid">
    {''.join(bench_cards)}
    {macro_card}
    {breadth_card}
  </div>

  <div class="callouts">{''.join(feat_html)}</div>

  <section>
    <h2>1. 活跃题材 / 主线生命周期（T1/T2 跨日追踪）<span class="hint">点击任意股票代码可全页联动高亮（Esc 取消）</span></h2>
    <div class="tbl-wrap">
      <table>
        <thead><tr><th>线级 / 题材</th><th>阶段 / 跨日</th><th>今日上涨比</th><th>5D / 20D</th><th>题材龙头</th><th>催化消息</th><th>参与裁量</th><th>关键验证 &amp; 证伪</th></tr></thead>
        <tbody>{''.join(ml_rows) or '<tr><td colspan="8" class="muted">暂无活跃主线</td></tr>'}</tbody>
      </table>
    </div>
  </section>

  <section>
    <h2>2. 护城河高弹性聚焦池（Focus List · ADR≥2.2% · 含 ToS 条件单）<span class="hint">仓位上限：{esc(r['maxExposure'])}</span></h2>
    <div class="tbl-wrap">
      <table>
        <thead><tr><th>代码 / 壁垒 / 题材</th><th>现价 / 涨跌</th><th>ADR / RVOL</th><th>乖离 / AVWAP</th><th>形态信号</th><th>参与裁量</th><th>入场计划 · 硬止损 · ToS 订单</th><th>催化与风险</th></tr></thead>
        <tbody>{''.join(fl_rows) or '<tr><td colspan="8" class="muted">今日无符合高赔率标准的聚焦标的，建议管住手休息</td></tr>'}</tbody>
      </table>
    </div>
  </section>

  <div class="grid-2">
    <section>
      <h2>3. ⚠️ 避坑与排雷预警（Avoid Warnings）</h2>
      {avoid_block}
    </section>
    <section>
      <h2>4. 退潮 / 分歧老主线追踪（与主线互斥）</h2>
      <div class="tbl-wrap">
        <table>
          <thead><tr><th>题材</th><th>子阶段</th><th>&gt;20E</th><th>5D / 20D</th><th>退潮主因</th><th>资金去向</th><th>风控提示</th></tr></thead>
          <tbody>{''.join(fade_rows) or '<tr><td colspan="7" class="muted">无</td></tr>'}</tbody>
        </table>
      </div>
    </div>
  </div>

  <div class="grid-2">
    <section>
      <h2>5. 今日高 RVOL 异动追踪</h2>
      <div class="tbl-wrap">
        <table>
          <thead><tr><th>代码</th><th>题材</th><th>现价</th><th>1日</th><th>跳空</th><th>RVOL</th><th>异动解读</th></tr></thead>
          <tbody>{''.join(rvol_rows)}</tbody>
        </table>
      </div>
    </section>
    <section>
      <h2>6. 核心行业 ETF 动量前排</h2>
      <div class="tbl-wrap">
        <table>
          <thead><tr><th>ETF</th><th>1日</th><th>5日</th><th>20日</th><th>20D超额</th><th>&gt;20E</th></tr></thead>
          <tbody>{''.join(etf_rows)}</tbody>
        </table>
      </div>
    </section>
  </div>

  <section>
    <h2>7. 次日执行顺序 &amp; 复盘结论</h2>
    <div class="grid-2">
      <div>
        <div class="callout-title">次日执行与验证顺序（持仓优先）</div>
        <ol>{open_items}</ol>
        <div class="callout-title" style="margin-top:12px;">仓位与触发观察</div>
        <div class="callout-body">{esc(plan.get('exposureNote', ''))}</div>
        <ul>{trig_items}</ul>
      </div>
      <div>
        <div class="callout-title">核心总结</div>
        <div class="callout-body">{esc(conc.get('summary', ''))}</div>
        <div class="callout-title" style="margin-top:12px;">相对上一交易日变化</div>
        <div class="callout-body">{esc(conc.get('diffFromPrevDay', ''))}</div>
      </div>
    </div>
  </section>

  <footer>USStock Core Moat &amp; Free-Roll Swing Workbench · thinkorswim 适配 · 美股色彩语义：绿涨 / 红跌</footer>
</div>
<div id="copyToast" class="toast">已复制 ToS 订单指令到剪贴板！</div>
""" + (
        f'<script id="embeddedPages" type="application/json">{json.dumps(embedded_pages, ensure_ascii=False).replace("</", "<\\/")}</script>'
        if embedded_pages is not None
        else ""
    ) + """<script>
  let activeSym = null;
  function highlightSym(sym) {
    document.querySelectorAll('.ticker.active-hl').forEach(el => el.classList.remove('active-hl'));
    if (activeSym === sym) { activeSym = null; return; }
    activeSym = sym;
    document.querySelectorAll('.ticker[data-sym="' + sym + '"]').forEach(el => el.classList.add('active-hl'));
  }
  function showToast(msg) {
    const t = document.getElementById('copyToast');
    if (!t) return;
    t.textContent = msg;
    t.classList.add('show');
    setTimeout(() => t.classList.remove('show'), 1800);
  }
  document.addEventListener('click', e => {
    const cp = e.target.closest('.copy-btn');
    if (cp && cp.dataset.clip) {
      navigator.clipboard.writeText(cp.dataset.clip).then(() => showToast('已复制 ToS 指令: ' + cp.dataset.clip));
      return;
    }
    const t = e.target.closest('.ticker');
    if (t && t.dataset.sym) highlightSym(t.dataset.sym);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && activeSym) highlightSym(activeSym);
  });
  function switchEmbeddedDate(dt) {
    const el = document.getElementById('embeddedPages');
    if (!el) return;
    const pages = JSON.parse(el.textContent || '{}');
    if (pages[dt]) {
      document.open();
      document.write(pages[dt]);
      document.close();
    }
  }
</script>
</body>
</html>"""


def build_index_html(all_docs: List[dict]) -> str:
    rows = []
    for d in sorted(all_docs, key=lambda x: x["date"], reverse=True):
        date = d["date"]
        r = d["regime"]
        rc = {"GREEN": "badge-green", "YELLOW": "badge-amber", "RED": "badge-red"}.get(r["status"], "badge-gray")
        spy = next((b for b in d.get("benchmarks", []) if b["symbol"] == "SPY"), None)
        qqq = next((b for b in d.get("benchmarks", []) if b["symbol"] == "QQQ"), None)
        t1 = ", ".join(m["theme"] for m in d.get("mainlines", []) if m.get("tier") == "T1") or "—"
        rows.append(
            f"""<tr>
              <td><a class="link" href="{date}-us-swing-review.html">{date}</a></td>
              <td><span class="badge {rc}">{esc(r['status'])}</span></td>
              <td>{fmt_pct(spy['pct1d']) if spy else '—'}</td>
              <td>{fmt_pct(qqq['pct1d']) if qqq else '—'}</td>
              <td>{r['vix']:.2f}</td>
              <td>{r['breadthAbove20Pct']:.1f}%</td>
              <td>{esc(t1)}</td>
              <td class="wrap">{esc(d.get('conclusion', {}).get('summary', '')[:90])}</td>
            </tr>"""
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>USStock 每日波段复盘历史归档</title>
<style>
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; background: #0b0f17; color: #e5e7eb; padding: 28px; }}
  .box {{ max-width: 1200px; margin: 0 auto; }}
  h1 {{ margin: 0 0 8px; font-size: 22px; }}
  .sub {{ color: #9ca3af; font-size: 13px; margin-bottom: 20px; }}
  table {{ width: 100%; border-collapse: collapse; background: #111827; border: 1px solid #1f2937; border-radius: 10px; overflow: hidden; font-size: 13px; }}
  th, td {{ padding: 12px; border-bottom: 1px solid #1f2937; text-align: left; }}
  th {{ background: #161f30; color: #9ca3af; font-size: 12px; }}
  .link {{ color: #38bdf8; font-weight: 700; text-decoration: none; }}
  .link:hover {{ text-decoration: underline; }}
  .pos {{ color: #22c55e; font-weight: 600; }} .neg {{ color: #ef4444; font-weight: 600; }}
  .badge {{ padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; }}
  .badge-green {{ background: rgba(34,197,94,0.16); color: #22c55e; }}
  .badge-amber {{ background: rgba(245,158,11,0.16); color: #f59e0b; }}
  .badge-red {{ background: rgba(239,68,68,0.16); color: #ef4444; }}
</style>
</head>
<body>
<div class="box">
  <h1>USStock · 美股护城河波段复盘历史归档</h1>
  <div class="sub">SSOT 数据源: data/daily/YYYY-MM-DD.json · ToS 适配 · 美股语义（绿涨/红跌） · 共 {len(all_docs)} 份复盘</div>
  <table>
    <thead><tr><th>交易日</th><th>大盘环境</th><th>SPY 1D</th><th>QQQ 1D</th><th>VIX</th><th>&gt;20EMA宽度</th><th>T1 核心主线</th><th>结论摘要</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
</div>
</body>
</html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate daily JSON and render offline dark HTML dashboard.")
    parser.add_argument("json_path", nargs="?", help="Path to data/daily/YYYY-MM-DD.json")
    parser.add_argument("--all", action="store_true", help="Re-render all daily JSONs and rebuild index.html")
    parser.add_argument(
        "--artifact-out",
        default=None,
        help="Optional output path for Antigravity standalone preview HTML (embeds all history dates in-memory)",
    )
    args = parser.parse_args()

    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    all_files = sorted(DAILY_DIR.glob("*.json"))
    all_docs = []
    for p in all_files:
        doc = json.loads(p.read_text(encoding="utf-8"))
        errs = validate_review_dict(doc)
        if errs:
            print(f"[FAIL] {p.name} failed validation:", file=sys.stderr)
            for e in errs:
                print(f"  - {e}", file=sys.stderr)
            sys.exit(1)
        all_docs.append(doc)

    all_dates = [d["date"] for d in all_docs]

    targets = all_files if args.all else ([Path(args.json_path)] if args.json_path else all_files[-1:])
    if not targets:
        print("No daily JSON files found in data/daily/.")
        return

    last_doc = None
    for tp in targets:
        doc = json.loads(tp.read_text(encoding="utf-8"))
        errs = validate_review_dict(doc)
        if errs:
            print(f"[FAIL] {tp.name} failed validation:", file=sys.stderr)
            for e in errs:
                print(f"  - {e}", file=sys.stderr)
            sys.exit(1)
        last_doc = doc
        out_html = REPORTS_DIR / f"{doc['date']}-us-swing-review.html"
        out_html.write_text(render_dashboard_html(doc, all_dates), encoding="utf-8")
        print(f"[OK] Rendered dashboard -> {out_html}")

    if args.artifact_out and last_doc is not None:
        base_pages = (
            {d["date"]: render_dashboard_html(d, all_dates, embedded_pages={}) for d in all_docs}
            if len(all_docs) > 1
            else {}
        )
        artifact_html = render_dashboard_html(last_doc, all_dates, embedded_pages=base_pages)
        art_path = Path(args.artifact_out)
        art_path.parent.mkdir(parents=True, exist_ok=True)
        art_path.write_text(artifact_html, encoding="utf-8")
        print(f"[OK] Rendered Antigravity preview bundle -> {art_path}")

    idx_html = REPORTS_DIR / "index.html"
    idx_html.write_text(build_index_html(all_docs), encoding="utf-8")
    print(f"[OK] Rebuilt history index -> {idx_html} ({len(all_docs)} day(s))")


if __name__ == "__main__":
    main()
