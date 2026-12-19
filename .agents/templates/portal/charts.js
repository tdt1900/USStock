/* USStock Pro Pure-Canvas Charting Engine (Zero CDN, Retina-DPI, Crosshair HUD) */
(function(){
  'use strict';

  function setupCanvas(container, heightPx) {
    container.innerHTML = '';
    var w = Math.max(260, container.clientWidth || 460);
    var h = heightPx || 270;
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    var cv = document.createElement('canvas');
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
    cv.style.width = w + 'px';
    cv.style.height = h + 'px';
    cv.style.display = 'block';
    container.appendChild(cv);
    var ctx = cv.getContext('2d');
    ctx.scale(dpr, dpr);
    return { cv: cv, ctx: ctx, w: w, h: h };
  }

  function renderCandleChart(container, payload, opts) {
    var bars = (payload && payload.candles) || [];
    if (!bars.length) {
      container.innerHTML = '<div class="empty-box" style="padding:18px;text-align:center;">暂无 K 线数据</div>';
      return;
    }
    var levels = (payload && payload.levels) || [];
    var h = (opts && opts.height) || 280;
    var pad = { top: 22, right: 56, bottom: 20, left: 6 };
    var volH = Math.round((h - pad.top - pad.bottom) * 0.22);
    var priceH = (h - pad.top - pad.bottom) - volH - 10;

    var minP = Infinity, maxP = -Infinity, maxV = 1;
    bars.forEach(function(b){
      if (b.l < minP) minP = b.l;
      if (b.h > maxP) maxP = b.h;
      if (b.v > maxV) maxV = b.v;
    });
    levels.forEach(function(lv){
      if (lv.price < minP) minP = lv.price;
      if (lv.price > maxP) maxP = lv.price;
    });
    var span = Math.max(0.01, maxP - minP);
    minP -= span * 0.05;
    maxP += span * 0.05;
    span = maxP - minP;

    var s = setupCanvas(container, h);
    var plotW = s.w - pad.left - pad.right;
    var stepX = plotW / bars.length;
    var bodyW = Math.max(2, Math.min(9, stepX * 0.66));

    function xOf(i) { return pad.left + stepX * i + stepX * 0.5; }
    function yOfP(p) { return pad.top + ((maxP - p) / span) * priceH; }
    function yOfV(v) { return pad.top + priceH + 10 + volH - (v / maxV) * volH; }

    function drawLine(key, color, width) {
      var ctx = s.ctx;
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = width || 1.25;
      ctx.beginPath();
      var started = false;
      bars.forEach(function(b, i){
        var val = b[key];
        if (val == null || !isFinite(val)) return;
        var x = xOf(i), y = yOfP(val);
        if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); }
      });
      ctx.stroke();
      ctx.restore();
    }

    function paint(hoverIdx) {
      var ctx = s.ctx;
      ctx.clearRect(0, 0, s.w, s.h);
      ctx.fillStyle = '#0d1320';
      ctx.fillRect(0, 0, s.w, s.h);

      // Horizontal price grid
      ctx.font = '10px -apple-system, ui-monospace, Menlo, monospace';
      ctx.textAlign = 'left';
      for (var g = 0; g <= 4; g++) {
        var gp = minP + (span * g) / 4;
        var gy = yOfP(gp);
        ctx.strokeStyle = 'rgba(255,255,255,0.06)';
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(pad.left, gy); ctx.lineTo(s.w - pad.right, gy); ctx.stroke();
        ctx.fillStyle = '#6b7280';
        ctx.fillText(gp.toFixed(gp >= 100 ? 0 : 1), s.w - pad.right + 5, gy + 3);
      }

      // Price overlay levels (Entry / Stop / +2R / AVWAP)
      levels.forEach(function(lv){
        var ly = yOfP(lv.price);
        ctx.save();
        ctx.setLineDash([4, 3]);
        ctx.strokeStyle = lv.color || '#38bdf8';
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(pad.left, ly); ctx.lineTo(s.w - pad.right, ly); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = lv.color || '#38bdf8';
        ctx.font = 'bold 9.5px -apple-system, sans-serif';
        ctx.fillText(lv.label + ' $' + lv.price.toFixed(1), pad.left + 4, Math.max(12, ly - 3));
        ctx.restore();
      });

      // Candles & Volume
      bars.forEach(function(b, i){
        var x = xOf(i);
        var up = b.c >= b.o;
        var col = up ? '#22c55e' : '#ef4444';
        ctx.strokeStyle = col;
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, yOfP(b.h)); ctx.lineTo(x, yOfP(b.l)); ctx.stroke();
        var topY = yOfP(Math.max(b.o, b.c));
        var botY = yOfP(Math.min(b.o, b.c));
        ctx.fillStyle = col;
        ctx.fillRect(x - bodyW / 2, topY, bodyW, Math.max(1.5, botY - topY));
        ctx.globalAlpha = 0.42;
        var vy = yOfV(b.v);
        ctx.fillRect(x - bodyW / 2, vy, bodyW, Math.max(1, (pad.top + priceH + 10 + volH) - vy));
        ctx.globalAlpha = 1;
      });

      drawLine('e10', '#38bdf8', 1.2);
      drawLine('e20', '#f59e0b', 1.25);
      drawLine('s50', '#a78bfa', 1.35);
      drawLine('vsma20', '#64748b', 0.9);

      // Legend / Hover HUD
      var idx = (hoverIdx != null && hoverIdx >= 0 && hoverIdx < bars.length) ? hoverIdx : (bars.length - 1);
      var hb = bars[idx];
      var chg = idx > 0 ? ((hb.c / bars[idx - 1].c - 1) * 100) : 0;
      ctx.font = '10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillStyle = '#e5e7eb';
      var hud = hb.t + '  O:' + hb.o.toFixed(2) + ' H:' + hb.h.toFixed(2) + ' L:' + hb.l.toFixed(2) + ' C:' + hb.c.toFixed(2) + ' (' + (chg >= 0 ? '+' : '') + chg.toFixed(2) + '%)';
      ctx.fillText(hud, pad.left + 4, 13);

      // Date ticks
      ctx.fillStyle = '#6b7280';
      ctx.font = '9.5px ui-monospace, Menlo, monospace';
      ctx.textAlign = 'left';
      ctx.fillText(bars[0].t.slice(5), pad.left + 2, h - 5);
      ctx.textAlign = 'center';
      ctx.fillText(bars[Math.floor(bars.length / 2)].t.slice(5), s.w / 2 - 20, h - 5);
      ctx.textAlign = 'right';
      ctx.fillText(bars[bars.length - 1].t.slice(5), s.w - pad.right, h - 5);

      if (hoverIdx != null && hoverIdx >= 0 && hoverIdx < bars.length) {
        var hx = xOf(hoverIdx);
        ctx.save();
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = 'rgba(229,231,235,0.45)';
        ctx.beginPath(); ctx.moveTo(hx, pad.top); ctx.lineTo(hx, h - pad.bottom); ctx.stroke();
        ctx.restore();
      }
    }

    paint(null);
    s.cv.addEventListener('mousemove', function(e){
      var rect = s.cv.getBoundingClientRect();
      var x = e.clientX - rect.left;
      var i = Math.floor((x - pad.left) / stepX);
      if (i >= 0 && i < bars.length) paint(i);
    });
    s.cv.addEventListener('mouseleave', function(){ paint(null); });
  }

  function renderEquityCurve(container, points) {
    if (!points || points.length < 2) {
      container.innerHTML = '<div class="empty-box" style="padding:18px;text-align:center;">记账满 1 笔交易后自动生成净值与回撤曲线</div>';
      return;
    }
    var h = 190, pad = { top: 18, right: 56, bottom: 20, left: 8 };
    var s = setupCanvas(container, h);
    var ctx = s.ctx;
    var vals = points.map(function(p){ return p.equity; });
    var minV = Math.min.apply(null, vals), maxV = Math.max.apply(null, vals);
    var span = Math.max(100, maxV - minV);
    minV -= span * 0.1; maxV += span * 0.1; span = maxV - minV;
    var plotW = s.w - pad.left - pad.right;
    var plotH = h - pad.top - pad.bottom;

    function xOf(i) { return pad.left + (plotW * i) / (points.length - 1); }
    function yOf(v) { return pad.top + ((maxV - v) / span) * plotH; }

    ctx.fillStyle = '#0d1320';
    ctx.fillRect(0, 0, s.w, s.h);
    ctx.strokeStyle = 'rgba(255,255,255,0.06)';
    for (var g = 0; g <= 3; g++) {
      var gv = minV + (span * g) / 3;
      var gy = yOf(gv);
      ctx.beginPath(); ctx.moveTo(pad.left, gy); ctx.lineTo(s.w - pad.right, gy); ctx.stroke();
      ctx.fillStyle = '#6b7280';
      ctx.font = '10px ui-monospace, Menlo, monospace';
      ctx.fillText('$' + Math.round(gv).toLocaleString(), s.w - pad.right + 4, gy + 3);
    }
    // Area fill
    ctx.beginPath();
    ctx.moveTo(xOf(0), pad.top + plotH);
    points.forEach(function(p, i){ ctx.lineTo(xOf(i), yOf(p.equity)); });
    ctx.lineTo(xOf(points.length - 1), pad.top + plotH);
    ctx.closePath();
    ctx.fillStyle = vals[vals.length - 1] >= vals[0] ? 'rgba(34,197,94,0.16)' : 'rgba(239,68,68,0.16)';
    ctx.fill();

    // Line
    ctx.beginPath();
    points.forEach(function(p, i){
      if (i === 0) ctx.moveTo(xOf(i), yOf(p.equity));
      else ctx.lineTo(xOf(i), yOf(p.equity));
    });
    ctx.strokeStyle = vals[vals.length - 1] >= vals[0] ? '#22c55e' : '#ef4444';
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = '#e5e7eb';
    ctx.font = 'bold 10.5px ui-monospace, Menlo, monospace';
    var maxDd = Math.min.apply(null, points.map(function(p){ return p.ddPct; }));
    ctx.fillText('净值: $' + Math.round(vals[vals.length - 1]).toLocaleString() + '  |  最大回撤: ' + maxDd.toFixed(2) + '%', pad.left + 4, 13);
  }

  function renderRHistogram(container, bins) {
    if (!bins || !bins.length) {
      container.innerHTML = '<div class="empty-box" style="padding:18px;text-align:center;">暂无 R 分布数据</div>';
      return;
    }
    var h = 190, pad = { top: 18, right: 12, bottom: 26, left: 12 };
    var s = setupCanvas(container, h);
    var ctx = s.ctx;
    var maxC = Math.max(1, Math.max.apply(null, bins.map(function(b){ return b.count; })));
    var plotW = s.w - pad.left - pad.right;
    var plotH = h - pad.top - pad.bottom;
    var bw = plotW / bins.length;
    ctx.fillStyle = '#0d1320';
    ctx.fillRect(0, 0, s.w, s.h);
    bins.forEach(function(b, i){
      var bh = (b.count / maxC) * (plotH - 14);
      var bx = pad.left + i * bw + bw * 0.16;
      var rw = bw * 0.68;
      var by = pad.top + plotH - bh;
      var isNeg = b.label.indexOf('-') !== -1 || b.label.indexOf('<') !== -1;
      ctx.fillStyle = isNeg ? 'rgba(239,68,68,0.75)' : (b.label.indexOf('2') !== -1 || b.label.indexOf('3') !== -1 ? 'rgba(34,197,94,0.82)' : 'rgba(56,189,248,0.75)');
      ctx.fillRect(bx, by, rw, Math.max(2, bh));
      ctx.fillStyle = '#e5e7eb';
      ctx.font = 'bold 10.5px ui-monospace, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(String(b.count), bx + rw / 2, by - 4);
      ctx.fillStyle = '#9ca3af';
      ctx.font = '10px -apple-system, sans-serif';
      ctx.fillText(b.label, bx + rw / 2, h - 8);
    });
  }

  window.USStockCharts = {
    renderCandleChart: renderCandleChart,
    renderEquityCurve: renderEquityCurve,
    renderRHistogram: renderRHistogram
  };
})();
