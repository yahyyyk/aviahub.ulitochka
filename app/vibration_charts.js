(() => {
  const tick = new Intl.NumberFormat('ru-RU', {maximumSignificantDigits: 4});
  const time = new Intl.NumberFormat('ru-RU', {maximumSignificantDigits: 8});
  const value = new Intl.NumberFormat('ru-RU', {maximumSignificantDigits: 6});
  const groups = new Map();

  function channelState(channel) {
    if (!groups.has(channel)) {
      const buttons = new Map([...channel.querySelectorAll('button[data-vib-window]')]
        .map(button => [Number(button.dataset.vibWindow), button]));
      const state = {renderers: [], active: null, selected: null};
      state.show = index => {
        if (state.active === index) return;
        buttons.get(state.active)?.removeAttribute('data-vib-active');
        buttons.get(index)?.setAttribute('data-vib-active', '');
        state.active = index;
        for (const render of state.renderers) render(index);
      };
      state.choose = index => {
        buttons.get(state.selected)?.setAttribute('aria-pressed', 'false');
        buttons.get(index)?.setAttribute('aria-pressed', 'true');
        state.selected = index;
        state.show(index);
      };
      for (const [index, button] of buttons) {
        button.setAttribute('aria-pressed', 'false');
        button.addEventListener('click', () => state.choose(index));
      }
      groups.set(channel, state);
    }
    return groups.get(channel);
  }

  function fitEnvelope(series, xAt) {
    // At narrow widths preserve both extrema of each visible group.
    const bins = new Map();
    for (const [index, [x, low]] of series[0].points.entries()) {
      const high = series[1].points[index][1];
      const key = Math.floor(xAt(x) / 3);
      const bin = bins.get(key);
      if (bin) {
        bin.lastX = x;
        bin.low = Math.min(bin.low, low);
        bin.high = Math.max(bin.high, high);
      } else {
        bins.set(key, {firstX: x, lastX: x, low, high});
      }
    }
    return series.map((line, index) => ({
      ...line,
      points: [...bins.values()].map(({firstX, lastX, low, high}) =>
        [(firstX + lastX) / 2, index === 0 ? low : high]),
    }));
  }

  function gridTicks(min, max) {
    const target = (max - min) / 4;
    const magnitude = 10 ** Math.floor(Math.log10(target));
    const step = ([1, 2, 2.5, 5, 10].find(factor => factor * magnitude >= target) || 10) * magnitude;
    const first = Math.ceil(min / step);
    const last = Math.floor(max / step);
    return Array.from({length: last - first + 1}, (_, index) => (first + index) * step);
  }

  function fillEnvelope(ctx, [first, second], xAt, yAt) {
    let span = [];
    const fillSpan = () => {
      if (!span.length) return;
      ctx.beginPath();
      const [x, y] = span[0];
      ctx.moveTo(xAt(x), yAt(y));
      for (const [x, y] of span.slice(1)) ctx.lineTo(xAt(x), yAt(y));
      for (let i = span.length - 1; i >= 0; i--) ctx.lineTo(xAt(span[i][0]), yAt(span[i][2]));
      if (span.length === 1) ctx.stroke();
      else { ctx.closePath(); ctx.fill(); }
      span = [];
    };
    for (const [i, [x, y]] of first.points.entries()) {
      const other = second.points[i];
      if (other?.[0] === x && Number.isFinite(y) && Number.isFinite(other[1])) span.push([x, y, other[1]]);
      else fillSpan();
    }
    fillSpan();
  }

  for (const figure of document.querySelectorAll('.vib-plot')) {
    const canvas = figure.querySelector('canvas');
    const payload = figure.querySelector('script[type="application/json"]');
    if (!canvas || !payload) continue;
    const {series, rate, xLimits, windows, threshold, bands = [], unit = '', envelope = false, zones = [], zeroBased = false} = JSON.parse(payload.textContent);
    const zoneByKey = new Map(zones.map(zone => [zone.key, zone]));
    const first = series.find(line => line.points.length)?.points;
    if (!first) continue;
    const background = document.createElement('canvas');
    const ctx = background.getContext('2d');
    const screen = canvas.getContext('2d');
    if (!ctx || !screen) continue;

    const [xMin, xMax] = xLimits ?? [first[0][0], first.at(-1)[0]];
    const xSpan = xMax - xMin || 1;
    const hasThreshold = Number.isFinite(threshold);
    const positions = new Map();
    const pointsBySeries = windows ? series.map(line => new Map(line.points.map(point => [point[3], point]))) : [];
    let yMin = windows || zeroBased ? 0 : Infinity;
    let yMax = hasThreshold ? threshold : -Infinity;
    for (const line of series) {
      for (const [x, y, , index] of line.points) {
        if (windows) positions.set(index, x);
        if (!Number.isFinite(y)) continue;
        yMin = Math.min(y, yMin);
        yMax = Math.max(y, yMax);
      }
    }
    if (!Number.isFinite(yMin)) yMin = 0;
    if (!Number.isFinite(yMax)) yMax = yMin + 1;
    const zoneTicks = zones.slice(1).filter(({min}) => min <= yMax * 4);
    if (zoneTicks.length) yMax = Math.max(yMax, zoneTicks.at(-1).min);
    const padding = (yMax - yMin) * .07 || Math.abs(yMin) * .07 || .01;
    if (!windows && !zeroBased) yMin -= padding;
    yMax += padding;

    const indexes = [...positions.keys()].sort((a, b) => positions.get(a) - positions.get(b));
    const state = windows ? channelState(figure.closest('.vib-channel') || figure) : null;
    const output = figure.querySelector('output.vib-plot-reading');
    const hint = output?.textContent ?? '';
    let frame;

    function show(index) {
      if (!frame) return;
      const {xAt, yAt, top, bottom, indicator, danger, ratio} = frame;
      screen.setTransform(1, 0, 0, 1, 0, 0);
      screen.clearRect(0, 0, canvas.width, canvas.height);
      screen.drawImage(background, 0, 0);
      if (!positions.has(index)) {
        if (output) output.value = hint;
        return;
      }
      screen.setTransform(ratio, 0, 0, ratio, 0, 0);
      const x = xAt(positions.get(index));
      screen.strokeStyle = indicator;
      screen.lineWidth = 1;
      screen.beginPath();
      screen.moveTo(x, top);
      screen.lineTo(x, bottom);
      screen.stroke();
      const metrics = series.map(({label, color}, i) => {
        const point = pointsBySeries[i].get(index);
        const y = point?.[1];
        if (!Number.isFinite(y)) return `${label} —`;
        const zone = zoneByKey.get(point[4]);
        screen.strokeStyle = hasThreshold && y > threshold ? danger : zone?.color || color;
        screen.lineWidth = 2;
        screen.beginPath();
        screen.arc(x, yAt(y), 5, 0, Math.PI * 2);
        screen.stroke();
        return `${label} ${value.format(y)}${unit ? ` ${unit}` : ''}${zone ? ` (${zone.label})` : ''}`;
      });
      if (output) output.value = [`Окно ${time.format(index)}`, `${time.format(positions.get(index))} с`, ...metrics].join(' · ');
    }

    function layout() {
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (width < 85 || height < 65) return;
      const style = getComputedStyle(figure);
      const css = (name, fallback) => style.getPropertyValue(name).trim() || fallback;
      const ratio = Math.min(devicePixelRatio || 1, 2);
      background.width = canvas.width = Math.round(width * ratio);
      background.height = canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.font = `12px ${css('--sans', 'system-ui')}`;
      const ticks = gridTicks(yMin, yMax);
      const labels = ticks.concat(zoneTicks.map(zone => zone.min));
      const left = Math.min(width * .32, Math.max(34, ...labels.map(y => ctx.measureText(tick.format(y)).width + 11)));
      const right = width - 10, top = 13, bottom = height - 27;
      const yAt = y => bottom - (y - yMin) / (yMax - yMin) * (bottom - top);
      const xAt = x => left + (x - xMin) / xSpan * (right - left);
      const danger = css('--vib-danger', '#982f28');
      frame = {left, right, top, bottom, xAt, yAt, ratio, danger, indicator: css('--sea', '#175a47')};

      for (const zone of zones) {
        const lower = Math.max(yMin, zone.min);
        const upper = Math.min(yMax, zone.max ?? yMax);
        if (upper <= lower) continue;
        ctx.fillStyle = zone.fill;
        ctx.fillRect(left, yAt(upper), right - left, yAt(lower) - yAt(upper));
      }
      if (hasThreshold) {
        ctx.fillStyle = css('--red-bg', '#fae9e5');
        ctx.globalAlpha = .6;
        for (const {start_s: start, end_s: end} of bands) {
          const a = xAt(Math.max(start, xMin)), b = xAt(Math.min(end, xMax));
          if (a < b) ctx.fillRect(a, top, b - a, bottom - top);
        }
        ctx.globalAlpha = 1;
      }
      const gridLine = y => {
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(right, y);
        ctx.stroke();
      };
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.strokeStyle = css('--line', '#d8e3db');
      ctx.fillStyle = css('--muted', '#4a6056');
      const separateLabels = zoneTicks.filter((zone, index) =>
        index === 0 || Math.abs(yAt(zone.min) - yAt(zoneTicks[index - 1].min)) >= 11);
      for (const y of ticks) {
        if (hasThreshold && Math.abs(yAt(y) - yAt(threshold)) < 11) continue;
        if (separateLabels.some(zone => Math.abs(yAt(y) - yAt(zone.min)) < 11)) continue;
        gridLine(yAt(y));
        ctx.fillText(tick.format(y), left - 6, yAt(y), left - 8);
      }
      ctx.setLineDash([4, 4]);
      for (const zone of zoneTicks) {
        ctx.fillStyle = ctx.strokeStyle = zone.color;
        gridLine(yAt(zone.min));
        if (separateLabels.includes(zone)) ctx.fillText(tick.format(zone.min), left - 6, yAt(zone.min), left - 8);
      }
      ctx.setLineDash([]);
      ctx.fillStyle = css('--muted', '#4a6056');
      const divisions = xMin === xMax ? 0 : width < 400 ? 2 : 4;
      ctx.textBaseline = 'top';
      for (let i = 0; i <= divisions; i++) {
        const x = xMin + xSpan * (i / (divisions || 1));
        ctx.textAlign = i === 0 ? 'left' : i === divisions ? 'right' : 'center';
        const label = windows ? x : rate ? x / rate : Math.round(x);
        ctx.fillText((windows || rate ? tick : time).format(label), xAt(x), bottom + 7);
      }
      const drawable = envelope ? fitEnvelope(series, xAt) : series;
      if (envelope) {
        ctx.fillStyle = ctx.strokeStyle = css('--sea', '#175a47');
        ctx.globalAlpha = .18;
        fillEnvelope(ctx, drawable, xAt, yAt);
        ctx.globalAlpha = 1;
      }
      if (envelope && yMin <= 0 && yMax >= 0) {
        ctx.strokeStyle = css('--muted', '#4a6056');
        ctx.globalAlpha = .55;
        gridLine(yAt(0));
        ctx.globalAlpha = 1;
      }
      if (hasThreshold) {
        ctx.strokeStyle = ctx.fillStyle = danger;
        ctx.textAlign = 'right';
        ctx.textBaseline = 'middle';
        ctx.setLineDash([5, 4]);
        gridLine(yAt(threshold));
        ctx.setLineDash([]);
        ctx.fillText(tick.format(threshold), left - 6, yAt(threshold));
      }

      const markerBackground = css('--wash', '#f6f8f6');
      for (const {color, points} of drawable) {
        ctx.lineWidth = windows ? 1.6 : 1.25;
        ctx.strokeStyle = color;
        ctx.beginPath();
        let open = false;
        for (const [x, y] of points) {
          if (!Number.isFinite(y)) { open = false; continue; }
          if (open) ctx.lineTo(xAt(x), yAt(y));
          else ctx.moveTo(xAt(x), yAt(y));
          open = true;
        }
        ctx.stroke();
        points.forEach(([x, y, partial, , zoneKey], i) => {
          if (!Number.isFinite(y)) return;
          const zone = zoneByKey.get(zoneKey);
          const exceeds = hasThreshold && y > threshold;
          const isolated = !Number.isFinite(points[i - 1]?.[1]) && !Number.isFinite(points[i + 1]?.[1]);
          if (!zone && !exceeds && !partial && !isolated && (!windows || points.length * 5 > right - left)) return;
          const px = xAt(x), py = yAt(y);
          ctx.beginPath();
          if (exceeds) {
            ctx.moveTo(px, py - 4.5);
            ctx.lineTo(px + 4.5, py + 3.5);
            ctx.lineTo(px - 4.5, py + 3.5);
            ctx.closePath();
          } else {
            ctx.arc(px, py, zone ? 4 : partial ? 3.5 : 2.4, 0, 2 * Math.PI);
          }
          ctx.fillStyle = exceeds ? danger : zone?.color || (partial ? markerBackground : color);
          ctx.fill();
          if (partial && !exceeds) {
            ctx.strokeStyle = zone ? markerBackground : color;
            ctx.stroke();
          }
        });
      }
      show(state?.active);
    }

    if (state && indexes.length) {
      state.renderers.push(show);
      const fromPointer = event => {
        if (!frame) return null;
        const box = canvas.getBoundingClientRect();
        const x = (event.clientX - box.left) * canvas.clientWidth / box.width;
        const y = (event.clientY - box.top) * canvas.clientHeight / box.height;
        const {left, right, top, bottom} = frame;
        if (x < left || x > right || y < top || y > bottom) return null;
        const position = xMin + xSpan * (x - left) / (right - left);
        let low = 0, high = indexes.length - 1;
        while (low < high) {
          const middle = Math.floor((low + high) / 2);
          const split = (positions.get(indexes[middle]) + positions.get(indexes[middle + 1])) / 2;
          if (position <= split) high = middle; else low = middle + 1;
        }
        return indexes[low];
      };
      canvas.addEventListener('pointermove', event => {
        if (event.pointerType !== 'touch') state.show(fromPointer(event) ?? state.selected);
      });
      canvas.addEventListener('pointerleave', () => state.show(state.selected));
      canvas.addEventListener('click', event => {
        const index = fromPointer(event);
        if (index !== null) state.choose(index);
      });
      canvas.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight Home End Escape');
      canvas.addEventListener('keydown', event => {
        const current = indexes.indexOf(state.active);
        let next;
        if (event.key === 'ArrowLeft') next = Math.max(0, current - 1);
        else if (event.key === 'ArrowRight') next = Math.min(indexes.length - 1, current + 1);
        else if (event.key === 'Home') next = 0;
        else if (event.key === 'End') next = indexes.length - 1;
        else if (event.key !== 'Escape') return;
        event.preventDefault();
        state.choose(indexes[next] ?? null);
      });
    }

    if ('ResizeObserver' in window) new ResizeObserver(layout).observe(canvas);
    else window.addEventListener('resize', layout);
    layout();
  }
})();
