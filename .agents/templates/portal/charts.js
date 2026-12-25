/* USStock Pure-Canvas Charting Engine (OKX/Binance Terminal Polish, Retina-DPI, Crosshair + Y-Axis Pill) */
(function(){
  'use strict';

  function tok(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function theme() {
    return {
      bg: tok('--bg-panel', '#111216'),
      page: tok('--bg-page', '#07080A'),
      grid: tok('--chart-grid', '#181A20'),
      axis: tok('--chart-axis', '#2B2F3A'),
      crosshair: tok('--chart-crosshair', '#8E929B'),
      text: tok('--chart-text', '#8E929B'),
      primary: tok('--text-primary', '#F5F6F8'),
      up: tok('--up', '#00B574'),
      upBg: tok('--up-bg', 'rgba(0, 181, 116, 0.12)'),
      down: tok('--down', '#F6465D'),
      downBg: tok('--down-bg', 'rgba(246, 70, 93, 0.12)'),
      volUp: tok('--vol-up', 'rgba(0, 181, 116, 0.36)'),
      volDown: tok('--vol-down', 'rgba(246, 70, 93, 0.36)'),
      accent: tok('--accent', '#2D7BFF'),
      warn: tok('--warning', '#F0B90B'),
      ma5: tok('--ma5', '#F0B90B'),
      ma10: tok('--ma10', '#2D7BFF'),
      ma20: tok('--ma20', '#A78BFA'),
      ma60: tok('--ma60', '#6B707B'),
      fontNum: tok('--font-num', 'ui-monospace, Menlo, monospace')
    };
  }

  function setupCanvas(container, heightPx) {
    container.innerHTML = '';
    var w = Math.max(260, container.clientWidth || 480);
    var h = heightPx || 360;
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

  function disconnectObserver(container) {
    if (container && container._ro) {
      container._ro.disconnect();
      container._ro = null;
    }
  }

  function observeResize(container, redrawFn) {
    if (typeof ResizeObserver === 'undefined' || !container) return;
    disconnectObserver(container);
    var lastW = container.clientWidth;
    container._ro = new ResizeObserver(function(){
      var nw = container.clientWidth;
      if (nw && Math.abs(nw - lastW) > 8) {
        lastW = nw;
        requestAnimationFrame(redrawFn);
      }
    });
    container._ro.observe(container);
  }

  function renderLoadingState(container, label) {
    disconnectObserver(container);
    container.innerHTML = '';
    var box = document.createElement('div');
    box.className = 'empty-box';
    box.style.textAlign = 'center';
    box.setAttribute('aria-busy', 'true');
    box.textContent = label || '正在加载 K 线数据...';
    container.appendChild(box);
  }

  function renderChartError(container, message, onRetry) {
    disconnectObserver(container);
    container.innerHTML = '';
    var wrap = document.createElement('div');
    wrap.className = 'err-inline';
    var msg = document.createElement('span');
    msg.textContent = message || '图表数据加载失败';
    wrap.appendChild(msg);
    if (typeof onRetry === 'function') {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn btn-alt btn-xs';
      btn.textContent = '重试';
      btn.addEventListener('click', onRetry);
      wrap.appendChild(btn);
    }
    container.appendChild(wrap);
  }

  function renderCandleChart(container, payload, opts) {
    var bars = (payload && payload.candles) || [];
    if (!bars.length) {
      disconnectObserver(container);
      container.innerHTML = '<div class="empty-box" style="text-align:center;">暂无 K 线数据</div>';
      return;
    }
    var T = theme();
    var levels = (payload && payload.levels) || [];
    var h = (opts && opts.height) || 360;
    var pad = { top: 26, right: 62, bottom: 24, left: 8 };
    var volH = Math.round((h - pad.top - pad.bottom) * 0.20);
    var priceH = (h - pad.top - pad.bottom) - volH - 12;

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
    minP -= span * 0.06;
    maxP += span * 0.06;
    span = maxP - minP;

    var s = setupCanvas(container, h);
    var plotW = s.w - pad.left - pad.right;
    var stepX = plotW / bars.length;
    var bodyW = Math.max(2, Math.min(9, stepX * 0.68));

    function xOf(i) { return pad.left + stepX * i + stepX * 0.5; }
    function yOfP(p) { return pad.top + ((maxP - p) / span) * priceH; }
    function yOfV(v) { return pad.top + priceH + 12 + volH - (v / maxV) * volH; }

    function drawLine(key, color, width, yFn) {
      var ctx = s.ctx;
      var toY = yFn || yOfP;
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = width || 1.15;
      ctx.beginPath();
      var started = false;
      bars.forEach(function(b, i){
        var val = b[key];
        if (val == null || !isFinite(val)) return;
        var x = xOf(i), y = toY(val);
        if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); }
      });
      ctx.stroke();
      ctx.restore();
    }

    function paint(hoverIdx) {
      var ctx = s.ctx;
      ctx.clearRect(0, 0, s.w, s.h);
      ctx.fillStyle = T.bg;
      ctx.fillRect(0, 0, s.w, s.h);

      // Horizontal price grid + Y-axis separator
      ctx.font = '11px ' + T.fontNum;
      ctx.textAlign = 'left';
      for (var g = 0; g <= 4; g++) {
        var gp = minP + (span * g) / 4;
        var gy = Math.round(yOfP(gp)) + 0.5;
        ctx.strokeStyle = T.grid;
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(pad.left, gy); ctx.lineTo(s.w - pad.right, gy); ctx.stroke();
        ctx.fillStyle = T.text;
        ctx.fillText(gp.toFixed(gp >= 100 ? 0 : 1), s.w - pad.right + 7, gy + 4);
      }

      // Overlay levels
      levels.forEach(function(lv){
        var ly = Math.round(yOfP(lv.price)) + 0.5;
        ctx.save();
        ctx.setLineDash([4, 3]);
        ctx.strokeStyle = lv.color || T.accent;
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(pad.left, ly); ctx.lineTo(s.w - pad.right, ly); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = lv.color || T.accent;
        ctx.font = '500 11px ' + T.fontNum;
        ctx.fillText(lv.label + ' $' + lv.price.toFixed(1), pad.left + 4, Math.max(14, ly - 3));
        ctx.restore();
      });

      // Candles & Volume
      bars.forEach(function(b, i){
        var x = xOf(i);
        var up = b.c >= b.o;
        var col = up ? T.up : T.down;
        ctx.strokeStyle = col;
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, yOfP(b.h)); ctx.lineTo(x, yOfP(b.l)); ctx.stroke();
        var topY = yOfP(Math.max(b.o, b.c));
        var botY = yOfP(Math.min(b.o, b.c));
        var bh = Math.max(1.5, botY - topY);
        ctx.fillStyle = col;
        ctx.fillRect(x - bodyW / 2, topY, bodyW, bh);
        ctx.fillStyle = up ? T.volUp : T.volDown;
        var vy = yOfV(b.v);
        ctx.fillRect(x - bodyW / 2, vy, bodyW, Math.max(1, (pad.top + priceH + 12 + volH) - vy));
      });

      drawLine('e10', T.ma5, 1.1);
      drawLine('e20', T.ma10, 1.15);
      drawLine('s50', T.ma20, 1.2);
      drawLine('vsma20', T.ma60, 0.9, yOfV);

      // Active / hovered bar HUD + Y-axis price pill
      var idx = (hoverIdx != null && hoverIdx >= 0 && hoverIdx < bars.length) ? hoverIdx : (bars.length - 1);
      var hb = bars[idx];
      var chg = idx > 0 ? ((hb.c / bars[idx - 1].c - 1) * 100) : 0;
      var barUp = chg >= 0;

      // Crosshair (horizontal + vertical)
      if (hoverIdx != null && hoverIdx >= 0 && hoverIdx < bars.length) {
        var hx = Math.round(xOf(hoverIdx)) + 0.5;
        var hy = Math.round(yOfP(hb.c)) + 0.5;
        ctx.save();
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = T.crosshair;
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(hx, pad.top); ctx.lineTo(hx, h - pad.bottom); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(pad.left, hy); ctx.lineTo(s.w - pad.right, hy); ctx.stroke();
        ctx.restore();
      }

      // Y-axis current/hovered price badge
      var pillY = Math.max(pad.top + 8, Math.min(pad.top + priceH - 8, yOfP(hb.c)));
      ctx.fillStyle = barUp ? T.up : T.down;
      ctx.fillRect(s.w - pad.right + 2, pillY - 9, pad.right - 5, 18);
      ctx.fillStyle = T.page;
      ctx.font = '600 11px ' + T.fontNum;
      ctx.textAlign = 'left';
      ctx.fillText(hb.c.toFixed(hb.c >= 100 ? 1 : 2), s.w - pad.right + 6, pillY + 4);

      // Responsive OHLC HUD (compact on narrow mobile)
      ctx.font = '11px ' + T.fontNum;
      ctx.fillStyle = T.primary;
      ctx.textAlign = 'left';
      var hud = s.w < 430
        ? (hb.t.slice(5) + '  C:' + hb.c.toFixed(2) + ' (' + (barUp ? '+' : '') + chg.toFixed(2) + '%)')
        : (hb.t + '  O:' + hb.o.toFixed(2) + '  H:' + hb.h.toFixed(2) + '  L:' + hb.l.toFixed(2) + '  C:' + hb.c.toFixed(2) + '  (' + (barUp ? '+' : '') + chg.toFixed(2) + '%)');
      ctx.fillText(hud, pad.left + 4, 15);

      // Date ticks
      ctx.fillStyle = T.text;
      ctx.font = '11px ' + T.fontNum;
      ctx.textAlign = 'left';
      ctx.fillText(bars[0].t.slice(5), pad.left + 2, h - 6);
      ctx.textAlign = 'center';
      ctx.fillText(bars[Math.floor(bars.length / 2)].t.slice(5), (s.w - pad.right) / 2, h - 6);
      ctx.textAlign = 'right';
      ctx.fillText(bars[bars.length - 1].t.slice(5), s.w - pad.right, h - 6);
    }

    paint(null);
    observeResize(container, function(){ renderCandleChart(container, payload, opts); });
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
      disconnectObserver(container);
      container.innerHTML = '<div class="empty-box" style="text-align:center;">记账满 1 笔交易后自动生成净值与回撤曲线</div>';
      return;
    }
    var T = theme();
    var h = 210, pad = { top: 22, right: 64, bottom: 22, left: 8 };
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

    ctx.fillStyle = T.bg;
    ctx.fillRect(0, 0, s.w, s.h);
    ctx.strokeStyle = T.grid;
    ctx.lineWidth = 1;
    for (var g = 0; g <= 3; g++) {
      var gv = minV + (span * g) / 3;
      var gy = Math.round(yOf(gv)) + 0.5;
      ctx.beginPath(); ctx.moveTo(pad.left, gy); ctx.lineTo(s.w - pad.right, gy); ctx.stroke();
      ctx.fillStyle = T.text;
      ctx.font = '11px ' + T.fontNum;
      ctx.fillText('$' + Math.round(gv).toLocaleString(), s.w - pad.right + 6, gy + 4);
    }

    var isPositive = vals[vals.length - 1] >= vals[0];
    ctx.beginPath();
    ctx.moveTo(xOf(0), pad.top + plotH);
    points.forEach(function(p, i){ ctx.lineTo(xOf(i), yOf(p.equity)); });
    ctx.lineTo(xOf(points.length - 1), pad.top + plotH);
    ctx.closePath();
    ctx.fillStyle = isPositive ? T.upBg : T.downBg;
    ctx.fill();

    ctx.beginPath();
    points.forEach(function(p, i){
      if (i === 0) ctx.moveTo(xOf(i), yOf(p.equity));
      else ctx.lineTo(xOf(i), yOf(p.equity));
    });
    ctx.strokeStyle = isPositive ? T.up : T.down;
    ctx.lineWidth = 1.6;
    ctx.stroke();

    ctx.fillStyle = T.primary;
    ctx.font = '500 11px ' + T.fontNum;
    var maxDd = Math.min.apply(null, points.map(function(p){ return p.ddPct; }));
    ctx.fillText('净值: $' + Math.round(vals[vals.length - 1]).toLocaleString() + '  |  最大回撤: ' + maxDd.toFixed(2) + '%', pad.left + 4, 15);
    observeResize(container, function(){ renderEquityCurve(container, points); });
  }

  function renderRHistogram(container, bins) {
    if (!bins || !bins.length) {
      disconnectObserver(container);
      container.innerHTML = '<div class="empty-box" style="text-align:center;">暂无 R 分布数据</div>';
      return;
    }
    var T = theme();
    var h = 210, pad = { top: 22, right: 12, bottom: 28, left: 12 };
    var s = setupCanvas(container, h);
    var ctx = s.ctx;
    var maxC = Math.max(1, Math.max.apply(null, bins.map(function(b){ return b.count; })));
    var plotW = s.w - pad.left - pad.right;
    var plotH = h - pad.top - pad.bottom;
    var bw = plotW / bins.length;
    ctx.fillStyle = T.bg;
    ctx.fillRect(0, 0, s.w, s.h);
    bins.forEach(function(b, i){
      var bh = (b.count / maxC) * (plotH - 14);
      var bx = pad.left + i * bw + bw * 0.16;
      var rw = bw * 0.68;
      var by = pad.top + plotH - bh;
      var isNeg = b.label.indexOf('-') !== -1 || b.label.indexOf('<') !== -1;
      ctx.fillStyle = isNeg ? T.down : (b.label.indexOf('2') !== -1 || b.label.indexOf('3') !== -1 ? T.up : T.accent);
      ctx.fillRect(bx, by, rw, Math.max(2, bh));
      ctx.fillStyle = T.primary;
      ctx.font = '500 11px ' + T.fontNum;
      ctx.textAlign = 'center';
      ctx.fillText(String(b.count), bx + rw / 2, by - 4);
      ctx.fillStyle = T.text;
      ctx.font = '11px ' + T.fontNum;
      ctx.fillText(b.label, bx + rw / 2, h - 8);
    });
    observeResize(container, function(){ renderRHistogram(container, bins); });
  }

  window.USStockCharts = {
    renderCandleChart: renderCandleChart,
    renderEquityCurve: renderEquityCurve,
    renderRHistogram: renderRHistogram,
    renderLoadingSkeleton: renderLoadingState,
    renderChartError: renderChartError
  };
})();
