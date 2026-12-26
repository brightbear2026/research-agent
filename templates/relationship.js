// Bind on the document so a zoomed copy works independently, even after the original is closed.
all('.relation-map', body).forEach(map => {
  const player = document.createElement('div');
  player.className = 'rel-player';
  const status = document.createElement('output');
  status.setAttribute('aria-live', 'polite');
  for (const [action, label] of [['start', '逐条看'], ['previous', '上一条'], ['next', '下一条']]) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.read = action;
    button.textContent = label;
    button.hidden = action !== 'start';
    player.append(button);
  }
  player.append(status);
  map.append(player);
});
document.addEventListener('click', event => {
  const button = event.target.closest('.rel-player button');
  if (!button) return;
  const map = button.closest('.relation-map');
  const steps = all('.rel-steps li', map);
  const current = steps.findIndex(step => step.classList.contains('selected'));
  const move = button.dataset.read;
  const n = move === 'start' ? (current < 0 ? 0 : -1) : current + (move === 'next' ? 1 : -1);
  if (n < -1 || n >= steps.length) return;
  const active = n !== -1;
  map.classList.toggle('reading', active);
  steps.forEach((step, i) => step.classList.toggle('selected', n === i));
  all('[data-edge]', map).forEach(edge => edge.classList.toggle('selected', Number(edge.dataset.edge) === n));
  const edge = map.querySelector('.rel-edge.selected');
  const endpoints = active ? [edge.dataset.from, edge.dataset.to] : [];
  all('[data-node]', map).forEach(node => node.classList.toggle('selected', endpoints.includes(node.dataset.node)));
  map.querySelector('[data-read=start]').textContent = active ? '看全图' : '逐条看';
  for (const action of ['previous', 'next']) {
    const control = map.querySelector('[data-read=' + action + ']');
    control.hidden = !active;
    control.disabled = action === 'previous' ? n === 0 : n === steps.length-1;
    if (active && control === button && control.disabled) map.querySelector('[data-read=start]').focus({preventScroll:true});
  }
  const output = map.querySelector('output');
  output.textContent = active ? (n+1) + ' / ' + steps.length + '　' + steps[n].textContent : '';
  const scroller = map.querySelector('.rel-scroll');
  if (active) {
    const rect = edge.getBoundingClientRect();
    scroller.scrollLeft += rect.x + rect.width/2 - scroller.getBoundingClientRect().x - scroller.clientWidth/2;
  } else scroller.scrollLeft = 0;
});
