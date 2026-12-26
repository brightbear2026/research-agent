// Compare the published point values at a different threshold, never edit the report's decision.
// Integer hundredths avoid rounding near inclusive boundaries. Only unambiguous percentages qualify.
all('article > .threshold-table').forEach(table => {
  const rule = table.previousElementSibling;
  if (!rule?.matches('.line.threshold')) return;
  const parsed = rule.textContent.normalize('NFKC').match(/(不低于|不高于) (\d+(?:\.\d{1,2})?)%[。]/g);
  if (parsed?.length !== 1) return;
  const [,direction,value] = parsed[0].match(/(不低于|不高于) ([\d.]+)%/);
  const ticks = raw => Math.round(Number(raw) * 100);
  const goal = ticks(value);
  const values = [];
  for (const row of table.querySelectorAll('tbody tr')) {
    if (row.cells.length !== 3) return;
    const verdict = row.cells[2].textContent.split('（与资料')[0];
    if (verdict.startsWith('不纳入')) continue;
    const raw = row.cells[1].textContent.normalize('NFKC').match(/^(\d+(?:\.\d{1,2})?)%$/);
    if (!raw || !['达到','未达到'].includes(verdict)) return;
    const v = ticks(raw[1]);
    if ((direction === '不低于' ? v >= goal : v <= goal) !== (verdict === '达到')) return;
    values.push(v);
  }
  const points = [...new Set(values)].sort((a,b) => a-b);
  if (points.length < 2 || points.length > 8 || Math.max(goal, ...points) > 10000) return;
  const low = points[0], high = points[points.length-1];
  const min = Math.max(0, Math.min(low, goal) - 500), max = Math.min(10000, Math.max(high, goal) + 500);
  const percent = n => (n / 100) + '%';
  const panel = document.createElement('section');
  panel.className = 'threshold-lab';
  panel.setAttribute('aria-label', '门槛敏感性模拟');
  panel.innerHTML = '<div class="trial-head"><strong>如果调整门槛，判断会变吗？</strong><button type="button"></button></div>' +
    '<p class="trial-result" aria-live="polite"></p><div class="trial-scale" aria-hidden="true"></div>' +
    '<input type="range" aria-label="模拟门槛，单位为百分比"><div class="trial-range"></div>' +
    '<small>实心点达标，空心点未达标。拖动滑块可模拟其他门槛，原报告的判断保持不变。</small>';
  const slider = panel.querySelector('input'), scale = panel.querySelector('.trial-scale');
  slider.min = min / 100;
  slider.max = max / 100;
  slider.step = [100, 10, 1].find(s => [...points,goal].every(n => n % s === 0)) / 100;
  const reset = panel.querySelector('button');
  reset.textContent = '恢复 ' + percent(goal);
  // Only label the two extremes. The table contains every source and precise value.
  const showLabels = (high - low) / (max - min) > .26;
  for (const v of points) {
    const mark = document.createElement('span');
    mark.style.left = 100 * (v-min) / (max-min) + '%';
    mark.title = percent(v);
    if (showLabels && (v === low || v === high)) {
      const label = document.createElement('b');
      label.style.left = 'clamp(26px, ' + mark.style.left + ', calc(100% - 26px))';
      label.textContent = percent(v);
      scale.append(label);
    }
    scale.append(mark);
  }
  for (const n of [min,max]) {
    const label = document.createElement('span');
    label.textContent = percent(n);
    panel.querySelector('.trial-range').append(label);
  }
  function updateTrial() {
    const boundary = ticks(slider.value);
    const met = points.map(v => direction === '不低于' ? v >= boundary : v <= boundary);
    const result = met.every(Boolean) ? '全部读数都达到门槛' : met.some(Boolean) ?
      '不同记录给出相反判断' : '全部读数都未达到门槛';
    scale.querySelectorAll('span').forEach((node,i) => node.classList.toggle('met',met[i]));
    panel.querySelector('.trial-result').textContent = direction + ' ' + percent(boundary) + ' 时，' + result + '。';
    slider.setAttribute('aria-valuetext', percent(boundary));
    reset.disabled = boundary === goal;
  }
  slider.oninput = updateTrial;
  reset.onclick = () => {slider.value = goal/100; updateTrial();};
  slider.value = goal/100;
  updateTrial();
  // Keep the existing table expansion control next to its table.
  const next = table.nextElementSibling;
  const anchor = next?.matches('.expand') ? next : table;
  const summary = anchor.nextElementSibling;
  (summary?.matches('.line.answer') ? summary : anchor).after(panel);
});
