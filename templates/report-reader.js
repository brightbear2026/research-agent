const byId = id => document.getElementById(id);
const all = (selector, base = document) => Array.from(base.querySelectorAll(selector));
const root = document.documentElement, body = document.body;
const menu = byId('menu'), outline = byId('outline'), filter = byId('filter');
const narrow = matchMedia('(max-width: 960px)');
const viewer = byId('viewer'), content = byId('content'), zoom = byId('zoom');
const canPreview = typeof viewer.showModal === 'function';
const title = document.querySelector('.current'), initialTitle = title.textContent;
const sections = all('#outline a[href^="#sec-"], #outline a[href="#references-section"]').map(link => ({
  link, heading: byId(link.hash.slice(1)), group: link.closest('.group')
})).filter(item => item.heading);
const groups = all('.group');
let active = null;

function setOpen(group, open) {
  const button = group.querySelector('.fold');
  if (!button) return;
  button.setAttribute('aria-expanded', String(open));
  group.querySelector('.sub').hidden = !open;
}
function showOutline(show) {
  if (!outline) return;
  outline.hidden = !show;
  menu.setAttribute('aria-expanded', String(show));
  body.classList.toggle('focus', !show);
}
function resetLayout() { showOutline(!narrow.matches); }
if (outline) {
  groups.forEach(group => {
    const fold = group.querySelector('.fold');
    setOpen(group, groups.length === 1);
    if (fold) fold.onclick = () => setOpen(group, fold.getAttribute('aria-expanded') !== 'true');
  });
  menu.onclick = () => {
    showOutline(outline.hidden);
    if (narrow.matches && !outline.hidden) (filter || outline.querySelector('a')).focus();
  };
  document.addEventListener('click', event => {
    if (!narrow.matches || outline.hidden || menu.contains(event.target)) return;
    if (!outline.contains(event.target) || event.target.closest('a')) showOutline(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || viewer.open) return;
    if (filter && filter.value) {
      filter.value = '';
      filter.dispatchEvent(new Event('input'));
    } else if (narrow.matches && !outline.hidden) {
      showOutline(false);
      menu.focus();
    }
  });
  if (filter) filter.oninput = () => {
    const term = filter.value.trim().toLowerCase();
    const matches = node => node.textContent.toLowerCase().includes(term);
    outline.classList.toggle('searching', Boolean(term));
    groups.forEach(group => {
      const whole = matches(group.querySelector('.group-head a'));
      const children = all('.sub a', group);
      children.forEach(link => {link.hidden = !whole && !matches(link);});
      group.hidden = !whole && !children.some(link => !link.hidden);
      setOpen(group, term ? !group.hidden : groups.length === 1 || (active && active.group === group));
    });
    byId('empty').hidden = groups.some(group => !group.hidden);
  };
  narrow.addEventListener('change', resetLayout);
  resetLayout();
}

function update() {
  const total = root.scrollHeight - innerHeight;
  const progress = total > 0 ? Math.max(0, Math.min(scrollY / total, 1)) : 0;
  byId('progress').style.transform = 'scaleX(' + progress + ')';
  let low = 0, high = sections.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (sections[mid].heading.getBoundingClientRect().top <= 110) low = mid + 1;
    else high = mid;
  }
  const current = sections[low - 1] || null;
  if (current === active) return;
  if (active) {
    active.link.removeAttribute('aria-current');
    active.group.classList.remove('active');
  }
  const searching = filter && filter.value.trim();
  if (!searching && (!active || !current || active.group !== current.group)) {
    if (active && groups.length > 1) setOpen(active.group, false);
    if (current) setOpen(current.group, true);
  }
  active = current;
  title.textContent = active ? active.heading.textContent : initialTitle;
  if (!active) return;
  active.link.setAttribute('aria-current', 'location');
  active.group.classList.add('active');
  if (!outline.hidden && !searching && !outline.matches(':hover,:focus-within') && active.link.offsetHeight) {
    const box = active.link.getBoundingClientRect();
    if (box.top < 70 || box.bottom > innerHeight - 20) outline.scrollTop += box.top - innerHeight / 3;
  }
}
let pending = false;
function schedule() {
  if (pending) return;
  pending = true;
  requestAnimationFrame(() => { pending = false; update(); });
}
addEventListener('scroll', schedule, {passive:true});
addEventListener('resize', schedule);
addEventListener('load', schedule);
document.addEventListener('load', schedule, true);
byId('print').onclick = () => window.print();
let closedDetails = [];
addEventListener('beforeprint', () => {
  closedDetails = all('main details:not([open])');
  closedDetails.forEach(node => {node.open = true;});
});
addEventListener('afterprint', () => {
  closedDetails.forEach(node => {node.open = false;});
  closedDetails = [];
});
function theme(dark) {
  root.dataset.theme = dark ? 'dark' : 'light';
  byId('theme').setAttribute('aria-pressed', String(dark));
  byId('theme').textContent = dark ? '浅色' : '深色';
}
try { theme(localStorage.getItem('dr-theme') === 'dark'); } catch (_) { theme(false); }
byId('theme').onclick = () => {
  theme(root.dataset.theme !== 'dark');
  try { localStorage.setItem('dr-theme', root.dataset.theme); } catch (_) {}
};
byId('evidence').onclick = () => {
  byId('evidence').setAttribute('aria-pressed', String(body.classList.toggle('evidence')));
};

// Keep the original link for keyboard navigation, copied URLs and script-free readers.
const modified = event => event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button > 0;
function preview(kind, label, node, trigger) {
  viewer.className = kind;
  byId('viewer-title').textContent = label;
  zoom.hidden = kind !== 'image';
  zoom.textContent = '原始尺寸';
  content.replaceChildren(node);
  zoom.onclick = () => {
    zoom.textContent = node.classList.toggle('actual') ? '适应宽度' : '原始尺寸';
  };
  viewer.onclose = () => {
    content.replaceChildren();
    zoom.onclick = null;
    trigger.focus({preventScroll:true});
  };
  viewer.showModal();
  content.scrollTo(0, 0);
}
byId('close').onclick = () => viewer.close();
viewer.onclick = event => {
  if (event.target !== viewer) return;
  const box = viewer.getBoundingClientRect();
  if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) viewer.close();
};
function cleanClone(node) {
  const copy = node.cloneNode(true);
  copy.removeAttribute('id');
  copy.removeAttribute('role');
  copy.removeAttribute('tabindex');
  all('[id]', copy).forEach(el => el.removeAttribute('id'));
  return copy;
}
function activate(node, handler) {
  node.tabIndex = 0;
  node.setAttribute('role', 'button');
  node.addEventListener('click', handler);
  node.onkeydown = event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    handler(event);
  };
}
if (canPreview) {
  let lastCitation = null;
  function showImage(img, trigger) {
    const copy = cleanClone(img);
    copy.removeAttribute('class');
    copy.onclick = () => zoom.click();
    preview('image', img.alt || '原图', copy, trigger);
  }
  document.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (!link || modified(event)) return;
    if (viewer.contains(link)) {
      if (link.hash && link.getAttribute('href').startsWith('#')) viewer.close();
      return;
    }
    if (link.closest('sup.cite')) {
      const ref = byId(link.hash.slice(1));
      if (!ref) return;
      event.preventDefault();
      lastCitation = link;
      const note = document.createElement('div');
      const copy = cleanClone(ref);
      all('button', copy).forEach(btn => btn.remove());
      all('a', copy).forEach(a => {
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        if (/^https?:$/.test(a.protocol) && a.textContent.trim() === a.getAttribute('href')) {
          a.title = a.href;
          a.textContent = '查看原文 · ' + a.hostname;
        }
      });
      note.append(...copy.childNodes);
      const jump = document.createElement('a');
      jump.href = link.hash;
      jump.className = 'return';
      jump.textContent = '在文末查看这条文献';
      note.append(jump);
      preview('reference', link.getAttribute('aria-label'), note, link);
      return;
    }
    const img = link.querySelector('img') || (link.hash.startsWith('#original-') && byId(link.hash.slice(1)));
    if (img && (link.matches('.source-capture') || link.hash.startsWith('#original-'))) {
      event.preventDefault();
      showImage(img, link);
    }
  });
  const firstCitations = new Map();
  all('article sup.cite a').forEach(link => {
    if (!firstCitations.has(link.hash)) firstCitations.set(link.hash, link);
  });
  all('li[id^="ref-"]').forEach(ref => {
    const first = firstCitations.get('#' + ref.id);
    if (!first) return;
    const back = makeButton('返回正文', () => {
      const source = lastCitation && lastCitation.hash === '#' + ref.id ? lastCitation : first;
      source.focus({preventScroll:true});
      source.scrollIntoView({block:'center'});
    });
    back.className = 'backref';
    ref.append(back);
  });
  all('article .report-visual').forEach(figure => {
    const plot = figure.querySelector('.viz-plot');
    const caption = cleanClone(figure.querySelector('figcaption'));
    all('sup', caption).forEach(node => node.remove());
    const button = makeButton('放大图解', () => {
      const copy = cleanClone(plot);
      all('svg', copy).forEach(svg => {
        svg.removeAttribute('aria-labelledby');
        svg.setAttribute('aria-label', svg.querySelector('desc').textContent);
      });
      preview('diagram', caption.textContent, copy, button);
    });
    figure.querySelector('.viz-label').append(button);
  });
  all('article figure img').forEach(img => {
    if (!img.closest('a')) activate(img, () => showImage(img, img));
  });
  all('article .mermaid').forEach(diagram => {
    diagram.setAttribute('aria-label', '放大图表');
    activate(diagram, () => preview('diagram', '图表', cleanClone(diagram), diagram));
  });
  all('article .table-wrap:not(.metric-table)').forEach(wrap => {
    const button = makeButton('展开表格', () => preview('table', '表格', cleanClone(wrap), button));
    button.className = 'expand';
    wrap.after(button);
  });
}
const visuals = all('article .report-visual');
if (outline && visuals.length) {
  const list = document.createElement('details');
  list.className = 'visual-index';
  const label = document.createElement('summary');
  label.textContent = '按图阅读（' + visuals.length + '）';
  list.append(label);
  visuals.forEach((figure, i) => {
    const a = document.createElement('a');
    a.href = '#' + figure.id;
    const title = cleanClone(figure.querySelector('figcaption'));
    all('sup', title).forEach(node => node.remove());
    a.textContent = String(i+1).padStart(2, '0') + '　' + title.textContent;
    list.append(a);
  });
  outline.querySelector('.index-title').after(list);
}
body.classList.add('ready');
update();
