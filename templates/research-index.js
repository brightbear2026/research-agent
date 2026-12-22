"use strict";

const kinds = {chapter: "章节结论", claim: "研究主张", paragraph: "正文段落"};
const sides = {support: "支持依据", oppose: "反方材料", conflict: "归属待核对"};
const count = n => n.toLocaleString("en-US");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
const norm = s => s.normalize("NFKC").toLowerCase();
const qc = r => r.qc === true ? "上次质检通过" : r.qc === false ? "上次质检未通过" : "无质检记录";
const when = r => r.cutoff ? "资料截至 " + r.cutoff : "资料截止日未登记";
const groups = e => e.kind === "paragraph" ? `${e.refs.length} 条引用` : `${e.groups} 组独立支持来源`;
const pointText = p => [p.id, p.definition, p.value, p.unit, p.stat_time, p.region, p.population_or_scope,
  ...p.limits, ...p.refs.flatMap(r => r.locations.flatMap(l => [l.excerpt, l.locator]))].join(" ");
const sourceText = s => [s.id, s.title, s.org, s.url].join(" ");
const ids = e => Object.keys(sides).flatMap(side => e[side] || []);
const refs = (e, points) => [...new Set([...e.refs, ...ids(e).flatMap(i => points[i].refs.map(r => r.source))])];

function prepare({entries, points, sources, reports}) {
  const works = new Map();
  const evidence = points.map(p => norm(pointText(p)));
  const origins = sources.map(s => norm(sourceText(s)));
  return {works, rows: entries.map((e, i) => {
    const sourceIds = refs(e, points);
    const keys = new Set(sourceIds.map(s => sources[s].work).filter(k => k !== null));
    for (const k of keys) {
      if (!works.has(k)) works.set(k, new Set());
      works.get(k).add(e.report);
    }
    const r = reports[e.report];
    return {i, e, r, keys, text:norm(e.text), title:norm(e.heading + " " + r.title),
      extra: norm([e.id, e.conditions, e.decision, ...(e.limits || [])].join(" ")),
      related:[...ids(e).map(j => evidence[j]), ...sourceIds.map(j => origins[j])]};
  })};
}

function hits(rows, state) {
  const {project, quality, proof, terms, work, sort} = state;
  const buckets = {chapter:[], claim:[], paragraph:[]};
  for (const row of rows) {
    const {e, r, text, title, related, extra, keys} = row;
    if (project !== "" && e.report !== Number(project)) continue;
    if (work !== null && !keys.has(work)) continue;
    if (quality === "current" && r.replaced || quality === "old" && !r.replaced ||
        quality === "pass" && (r.qc !== true || r.replaced) ||
        quality === "fail" && r.qc !== false || quality === "unknown" && r.qc !== null) continue;
    if (proof === "check" && !e.gaps.length) continue;
    if ((proof === "strong" || proof === "both") && !(e.groups >= 2 && e.strong > 0)) continue;
    if ((proof === "counter" || proof === "both") && !e.oppose?.length) continue;
    if (proof === "none" && (e.kind === "paragraph" || e.groups)) continue;
    let score = 0, match = true;
    for (const term of terms) {
      if (text.includes(term)) score += 8;
      else if (title.includes(term)) score += 4;
      else if (extra.includes(term)) score += 2;
      else if (related.some(v => v.includes(term))) score += 1;
      else { match = false; break; }
    }
    if (match) {
      if (terms.length > 1 && text.includes(terms.join(" "))) score += 4;
      // Break text-match ties in favour of traceable passages over captions.
      if (terms.length && e.kind === "paragraph") {
        if (e.refs.length) score += 0.5;
        if (/^(?:图|表)\s*\d/.test(text)) score -= 0.5;
      }
      buckets[e.kind].push({i:row.i, e, r, score});
    }
  }
  const byDate = (a,b) => a.r.cutoff > b.r.cutoff ? -1 : a.r.cutoff < b.r.cutoff ? 1 : 0;
  const byStatus = x => Number(Boolean(x.r.replaced)) * 4 + Number(x.r.qc !== true) * 2 + Number(!!x.e.gaps.length);
  const compare = (a,b) => {
    if (sort === "date") return byDate(a,b) || b.score - a.score;
    if (sort === "groups") return (b.e.groups || 0) - (a.e.groups || 0) || b.score - a.score || byDate(a,b);
    return b.score - a.score || byStatus(a) - byStatus(b) || byDate(a,b) ||
      Number(!!b.e.oppose?.length) - Number(!!a.e.oppose?.length) || (b.e.strong || 0) - (a.e.strong || 0);
  };
  for (const list of Object.values(buckets)) list.sort(compare);
  return buckets;
}

// Escape archived data separately from the Markdown we generate.
const md = s => String(s ?? "").replace(/\s+/g," ").replace(/\\/g,"\\\\")
  .replace(/([`*_[\]<>|~])/g,"\\$1").trim();

function brief(data, chosen, topic = "") {
  const {entries, points, sources, reports} = data;
  const seen = new Map(), bibliography = [];
  const lines = [topic ? "# " + md(topic) + " · 研究简报" : "# 研究简报", "",
    "以下判断和摘录来自归档报告。资料截止日和质检状态沿用原记录。文末按规范化网址合并书目。", ""];
  function cite(i) {
    const s = sources[i], key = s.work === null ? "source:" + i : s.work;
    if (!seen.has(key)) {
      seen.set(key, seen.size + 1);
      const label = [s.org, s.title || s.id, s.date].filter(Boolean).map(md).join("，");
      bibliography.push(`[文献 ${seen.size}] ${label}${s.url ? "  <" + s.url + ">" : "（未登记可用网址）"}`);
    }
    return `[文献 ${seen.get(key)}]`;
  }
  function sourceLine(i, locations = []) {
    const s = sources[i];
    const info = [s.id, s.tier && s.tier + " 级", s.access && "访问 " + s.access, s.location, ...s.limits];
    lines.push(`    - ${cite(i)} ${info.filter(Boolean).map(md).join("，")}`);
    for (const loc of locations) {
      const at = [loc.locator, loc.access_date && "访问 " + loc.access_date].filter(Boolean).join("，");
      if (at) lines.push("      - 原文位置　" + md(at));
      if (loc.excerpt) lines.push("      - 归档摘录　" + md(loc.excerpt));
    }
  }
  for (const [n, i] of chosen.entries()) {
    const e = entries[i], r = reports[e.report];
    const counts = e.kind === "paragraph" ? groups(e) :
      `${e.support.length} 条支持证据，${groups(e)}，${e.oppose.length} 条反方材料`;
    lines.push(`## ${n+1}. ${md(e.heading || r.title)}`, "", md(e.text), "",
      `出自《${md(r.title)}》。${md(when(r))}。${qc(r)}${r.checked ? "（" + md(r.checked) + "）" : ""}。`,
      `归档位置 ${md([r.slug, e.chapter, e.id, kinds[e.kind]].filter(Boolean).join(" / "))}。${counts}。`, "");
    if (r.replaced) lines.push(`**已有后续版本** ${md(r.replaced)}`, "");
    for (const w of [...r.warnings, ...e.gaps]) lines.push("**待核对** " + md(w), "");
    for (const [label, value] of [["适用条件",e.conditions],["时间范围",e.time],["决策含义",e.decision]]) {
      if (value) lines.push(`**${label}** ${md(value)}`, "");
    }
    if (e.limits?.length) lines.push("**局限**", "", ...e.limits.map(l => "- " + md(l)), "");
    for (const [side, label] of Object.entries(sides)) {
      if (!e[side]?.length) continue;
      lines.push("### " + label, "");
      for (const j of e[side]) {
        const p = points[j];
        lines.push(`- **${md(p.id)}** ${md(p.definition || p.value)}`);
        if (p.definition && p.value) lines.push("    - 记录值　" + md(p.value));
        if (p.unit) lines.push("    - 单位或类型　" + md(p.unit));
        const scope = [p.stat_time,p.region,p.population_or_scope].filter(Boolean).map(md);
        if (scope.length) lines.push("    - 统计口径　" + scope.join("，"));
        for (const limit of p.limits) lines.push("    - 局限　" + md(limit));
        for (const ref of p.refs) sourceLine(ref.source,ref.locations);
        if (p.missing.length) lines.push("    - 来源缺失　" + p.missing.map(md).join("，"));
      }
      lines.push("");
    }
    if (e.refs.length) {
      lines.push(e.kind === "paragraph" ? "- 正文引用" : "- 仅列在主张下的来源，未计入支持", "");
      for (const j of e.refs) sourceLine(j);
      lines.push("");
    }
  }
  if (bibliography.length) lines.push("## 来源清单", "", bibliography.join("\n\n"), "");
  return lines.join("\n");
}

function start() {
  const $ = selector => document.querySelector(selector);
  const data = JSON.parse($("#data").textContent);
  $("#data").remove();
  const {entries, reports, points, sources} = data;
  const {rows, works} = prepare(data);
  const query = $("#query"), results = $("#results"), dialog = $("dialog");
  const selected = new Set();
  const reportOrder = reports.map((_,i) => i).sort((a,b) => reports[b].cutoff.localeCompare(reports[a].cutoff));
  const controls = ["project","quality","proof","sort"];
  let kind = "chapter", active = -1, terms = [], work = null, saved = null, limit = 0;
  let buckets, highlight, timer;
  const mark = text => !highlight ? esc(text) : String(text || "").split(highlight)
    .map((s,i) => i%2 ? "<mark>" + esc(s) + "</mark>" : esc(s)).join("");
  const badge = r => `<span class="${r.qc===false ? "warn" : r.qc ? "ok" : ""}">${qc(r)}${r.replaced ? "，已有后续版" : ""}</span>`;
  const link = (r, anchor) => `<a href="${esc(r.path)}${anchor ? "#" + encodeURIComponent(anchor) : ""}" target="_blank" rel="noopener noreferrer">${anchor ? "打开原章节" : "打开原报告"} ↗</a>`;
  const reportCounts = kind => entries.filter(e => e.kind === kind).length;
  const summary = `${reports.length} 份报告　${count(reportCounts("claim"))} 条主张　${count(points.length)} 条证据`;
  $("#scope").textContent = summary;
  const review = entries.filter(e => e.gaps.length).length;
  if (review) {
    const button = document.createElement("button");
    button.className = "link warn";
    button.textContent = `核对 ${review} 条关联异常`;
    button.onclick = () => {
      reset(); $("#quality").value = "all"; $("#proof").value = "check"; search();
    };
    $("#quick").append(button);
  }
  $("#project").innerHTML += reportOrder.map(i => `<option value="${i}">${esc(reports[i].title)}</option>`).join("");
  const examples = ["AI SOC","MCP 网关","智能体 身份","提示注入","光模块"];
  for (const text of examples.filter(t => rows.some(r => norm(t).split(" ").every(x => r.text.includes(x) || r.title.includes(x))))) {
    const button = document.createElement("button");
    button.className = "link";
    button.textContent = text;
    button.onclick = () => { reset(); query.value = text; search(); };
    $("#quick").append(button);
  }

  function listView() {
    $(".shell").classList.remove("reading");
  }

  function reset() {
    work = null; saved = null; kind = "chapter"; query.value = "";
    for (const id of controls) $("#" + id).selectedIndex = 0;
    listView();
  }

  function search(preferred = -1, auto = true) {
    clearTimeout(timer);
    terms = [...new Set(norm(query.value).split(/\s+/).filter(Boolean))];
    const escaped = terms.map(s => s.replace(/[.*+?^${}()|[\]\\]/g,"\\$&"));
    highlight = terms.length ? new RegExp("(" + escaped.join("|") + ")","ig") : null;
    const state = Object.fromEntries(controls.map(id => [id,$("#" + id).value]));
    buckets = hits(rows, {...state, terms, work});
    if (auto && !buckets[kind].length) kind = Object.keys(kinds).find(k => buckets[k].length) || kind;
    $("#mode").hidden = work === null;
    const current = buckets[kind];
    $("#kinds").innerHTML = Object.entries(kinds).map(([k,v]) =>
      `<button data-kind="${k}" aria-pressed="${kind===k}">${v}<small>${count(buckets[k].length)}</small></button>`).join("");
    $("#summary span").textContent = `${count(current.length)} 条结果，来自 ${new Set(current.map(x => x.e.report)).size} 份报告`;
    const position = current.findIndex(hit => hit.i===preferred);
    active = position >= 0 ? preferred : (current[0]?.i ?? -1);
    limit = 0; results.replaceChildren(); results.scrollTop = 0;
    if (!current.length) {
      results.innerHTML = '<div class="empty">这个分类下没有匹配项。可切换到其他分类，或减少筛选条件。<br><button data-reset>清除筛选</button></div>';
    } else {
      more(Math.max(36, position + 1));
      if (position > 0) results.querySelector('[aria-current=true]')?.scrollIntoView({block:"nearest"});
    }
    detail();
  }

  function more(amount = 36) {
    const current = buckets[kind];
    $("#more")?.remove();
    const chunk = current.slice(limit, limit + amount);
    const html = chunk.map(({i,e,r}) => {
      const found = terms.map(t => norm(e.text).indexOf(t)).filter(v => v>=0);
      const start = found.length ? Math.max(0, Math.min(...found)-28) : 0;
      const excerpt = (start ? "…" : "") + e.text.slice(start, start+145);
      const counters = e.oppose?.length ? `<span>${e.oppose.length} 条反方材料</span>` : "";
      const flag = e.gaps.length ? '<span class="warn">关联待核对</span>' : "";
      return `<button data-hit="${i}" class="hit" aria-current="${active===i}">
        <span class="row"><span class="topic">${mark(r.title)}</span><small>${esc(r.cutoff || "日期不详")}</small></span>
        <span class="heading">${mark(e.heading || r.title)}</span>
        <span class="snippet">${mark(excerpt)}</span>
        <small class="row"><span>${groups(e)}</span>${counters}${flag}
          ${r.qc===true && !r.replaced ? "" : badge(r)}${selected.has(i)?'<b class="ok">已选</b>':""}</small>
      </button>`;
    }).join("");
    limit += chunk.length;
    results.insertAdjacentHTML("beforeend",html + (limit < current.length ? '<button id="more">显示更多结果</button>' : ""));
  }

  function pick(i, open = true) {
    results.querySelector('[aria-current=true]')?.setAttribute("aria-current", "false");
    active = i;
    const hit = results.querySelector(`[data-hit="${i}"]`);
    hit?.setAttribute("aria-current","true");
    hit?.scrollIntoView({block:"nearest"});
    detail();
    if (open && matchMedia("(max-width:820px)").matches) {
      $(".shell").classList.add("reading");
      $("#back").focus();
    }
  }

  function source(i, locations = []) {
    const s = sources[i];
    const n = works.get(s.work)?.size || 0;
    const name = mark(s.title || s.url || s.id);
    const title = s.url ? `<a target="_blank" rel="noopener noreferrer" href="${esc(s.url)}">${name} ↗</a>` : name;
    return `<div class="source">
      <small>${[s.id, s.org, s.tier && "来源等级 " + s.tier, s.date, s.access && "访问 " + s.access].filter(Boolean).map(mark).join("　")}</small>
      <h3>${title}</h3>
      ${s.location ? `<small>${mark(s.location)}</small>` : ""}
      ${locations.map(l => `${l.excerpt ? `<blockquote><span class="label">归档摘录</span>${mark(l.excerpt)}</blockquote>` : ""}
        <small>${mark(l.locator)} ${l.access_date && l.access_date !== s.access ? "（访问 " + esc(l.access_date) + "）" : ""}</small>`).join("")}
      ${s.limits.map(l => `<small class="warn">${mark(l)}</small>`).join("")}
      ${n>1 ? `<button class="link" data-work="${i}">查看引用同一网址的 ${n} 份报告</button>` : ""}
    </div>`;
  }

  function proof(side) {
    const e = entries[active];
    const keys = Object.keys(sides).filter(k => e[k]?.length);
    if (!keys.length) return;
    // Open the matching material even if the term occurs only in a counterexample.
    const unseen = terms.filter(t => !rows[active].text.includes(t) && !rows[active].title.includes(t));
    const matches = i => {
      const p = points[i];
      if (work !== null) return p.refs.some(ref => sources[ref.source].work === work);
      if (!unseen.length) return false;
      const value = norm(pointText(p) + " " + p.refs.map(ref => sourceText(sources[ref.source])).join(" "));
      return unseen.some(t => value.includes(t));
    };
    const focus = $("#proof").value === "check" && e.conflict.length ? "conflict" : keys.find(k => e[k].some(matches));
    const current = side || focus || keys[0];
    const expanded = e[current].find(matches) ?? e[current][0];
    $("#proof-tabs").innerHTML = keys.map(k =>
      `<button data-side="${k}" aria-pressed="${k===current}">${sides[k]} <small>${e[k].length}</small></button>`).join("");
    $("#evidence").innerHTML = e[current].map(i => {
      const p = points[i], scope = [p.stat_time,p.region,p.population_or_scope].filter(Boolean);
      return `<details ${i===expanded ? "open":""}><summary><small>${esc(p.id)}</small>${mark(p.definition || p.value)}</summary>
        <div class="evidence">
        ${p.value && p.definition ? `<p class="value"><span class="label">记录值</span>${mark(p.value)} ${mark(p.unit)}</p>` : ""}
        ${scope.length ? `<p><span class="label">统计口径</span>${scope.map(mark).join("，")}</p>` : ""}
        ${p.limits.map(l => `<p class="warn"><span class="label">局限</span>${mark(l)}</p>`).join("")}
        ${p.refs.map(r => source(r.source,r.locations)).join("")}
        ${p.missing.length ? `<small class="warn">缺失来源 ${esc(p.missing.join("、"))}</small>` : ""}
        </div></details>`;
    }).join("");
  }

  function detail() {
    $("article").scrollTop = 0;
    if (active < 0) {
      $("#detail").innerHTML = '<p class="empty">选中检索结果后，可在这里核对原文、适用条件与出处。</p>';
      return;
    }
    const {r, e} = rows[active];
    const bounds = [["适用条件",e.conditions], ["时间范围",e.time], ["决策含义",e.decision],
      ...(e.limits || []).map(l => ["局限",l])].filter(([,v]) => v);
    const notices = [...r.warnings, ...e.gaps];
    if (r.replaced) notices.push("后续版本为 " + (reports.find(t => t.slug===r.replaced)?.title || r.replaced));
    if (e.conflict?.length) notices.push("正反重复的证据暂时从双方统计中剔除。");
    if (e.kind!=="paragraph" && !e.groups) notices.push("这条记录未关联可计数的独立支持来源。请回到报告核对。");
    const picked = selected.has(active);
    $("#detail").innerHTML = `
      <div class="row between">
        <div class="row meta"><span>${esc(when(r))}</span>${badge(r)}<span>${link(r,e.anchor)}</span></div>
        <button class="${picked?"":"primary"}" id="add">${picked ? "从简报移除" : "加入简报"}</button>
      </div>
      <h2>${mark(e.heading || r.title)}</h2>
      <p class="statement ${e.text.length>200 || kind==="paragraph" ? "long":""}">${mark(e.text)}</p>
      <p class="reportline">${mark(r.title)}　${esc(e.id || "")}</p>
      ${notices.length ? `<div class="notice">${notices.map(esc).join("　")}</div>` : ""}
      ${bounds.length ? `<div class="bounds">${bounds.map(([k,v]) => `<p><b>${k}</b>${mark(v)}</p>`).join("")}</div>` : ""}
      ${kind!=="paragraph" ? `<div class="row between evidence-head"><h3>${groups(e)}</h3>
        <small>其中 ${e.strong} 组含 A 或 B 级来源</small></div>
        <div id="proof-tabs" class="tabs"></div><div id="evidence"></div>` : ""}
      ${e.refs.length ? `<h3 class="evidence-head">${kind==="paragraph" ? "本段引用" : "主张所列资料（未计入支持）"}</h3>
        ${e.refs.map(i => source(i)).join("")}` : ""}
      ${kind==="paragraph" && !e.refs.length ? '<div class="notice">本段未匹配到编号引文，请结合原报告上下文阅读。</div>' : ""}`;
    proof();
  }

  function updateSelection(i) {
    if (selected.has(i)) selected.delete(i);
    else selected.add(i);
    $("#picked").textContent = selected.size;
    const label = results.querySelector(`[data-hit="${i}"] small.row`);
    if (selected.has(i)) label?.insertAdjacentHTML("beforeend",'<b class="ok">已选</b>');
    else label?.querySelector("b")?.remove();
    if (active === i) {
      $("#add").textContent = selected.has(i) ? "从简报移除" : "加入简报";
      $("#add").classList.toggle("primary", !selected.has(i));
    }
  }

  function show(title, html, footer = "") {
    $("#dtitle").textContent = title;
    $("#content").innerHTML = html;
    $(".dfoot").hidden = !footer;
    $(".dfoot").innerHTML = footer;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }

  function catalog() {
    const amounts = value => reports.filter(r => r.qc === value).length;
    const conflicts = entries.filter(e => e.conflict?.length).length;
    show("报告目录", `<div class="info">
      <b>${summary}</b><p>${amounts(true)} 份上次核心质检通过，${amounts(false)} 份未通过，${amounts(null)} 份无记录。质检只反映当时的检查结果。</p>
      <p>章节结论与主张取自章节数据。正文取自终稿的段落和列表，略过表格、代码块和文末书目。没有章节数据的报告仍可查正文。</p>
      <p>支持来源按生产者、网址及已登记的转载关系分组。来源等级沿用原记录。多源支持要求至少两组独立来源，其中至少一组含 A 或 B 级材料。</p>
      <p>${conflicts} 条记录把同一证据列入正反双方。选“关联待核对”可逐条查看。</p>
      <small>索引仅在本地运行，收录文字与来源链接。分享前请导出所选条目。</small></div>` +
      reportOrder.map(i => {
        const r = reports[i], c = r.counts;
        return `<div class="catalog"><div class="row between"><small>${esc(when(r))}　${badge(r)} ${esc(r.checked)}</small>${link(r)}</div>
          <p><button class="link" data-report="${i}">${esc(r.title)}</button></p>
          <small>${c.chapter||0} 条章节结论　${c.claim||0} 条主张　${c.paragraph||0} 段正文</small>
          ${r.warnings.length ? `<p class="warn">${esc(r.warnings.join("。"))}</p>` : ""}</div>`;
      }).join(""));
  }

  function basket() {
    const chosen = [...selected];
    if (!chosen.length) {
      show("我的简报",'<p class="info">在判断或段落旁点击“加入简报”，可以跨报告选取材料。导出时会保留正反证据、适用条件和原始出处。</p>');
      return;
    }
    const list = chosen.map((i,n) => {
      const {r,e} = rows[i];
      return `<div class="catalog"><div class="row between"><small>${n+1}. ${kinds[e.kind]}　${badge(r)}　${groups(e)}</small>
        <button data-remove="${i}">移除</button></div>
        <p><button class="link" data-goto="${i}">${esc(e.heading || r.title)}</button></p><p>${esc(e.text)}</p>
        <small>${esc(r.title)}　${esc(when(r))}</small>
        ${e.gaps.length ? `<p class="warn">${esc(e.gaps.join("，"))}</p>` : ""}</div>`;
    }).join("");
    show(`我的简报（${chosen.length}）`, list,
      '<small>选择仅在本页保留。刷新或关闭前请导出。</small><button id="download" class="primary">导出 Markdown</button>');
  }

  function download() {
    const text = brief(data,[...selected]);
    const url = URL.createObjectURL(new Blob([text], {type:"text/markdown;charset=utf-8"}));
    const a = document.createElement("a");
    a.href = url;
    a.download = `研究简报-${selected.size}条.md`;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  function follow(i) {
    const s = sources[i];
    const previous = saved || {kind, active, query:query.value, values:controls.map(k => $("#" + k).value)};
    reset();
    saved = previous;
    work = s.work;
    $("#quality").value = "all";
    $("#mode span").textContent = `同一网址的引用　${s.title || s.url}`;
    search();
  }

  $("#mode button").onclick = () => {
    const prev = saved;
    reset(); kind = prev.kind; query.value = prev.query;
    controls.forEach((id,i) => $("#" + id).value = prev.values[i]);
    search(prev.active);
  };
  $("#catalog").onclick = catalog;
  $("#basket").onclick = basket;
  $("#close").onclick = () => dialog.close();
  $("#back").onclick = () => {
    listView();
    results.querySelector('[aria-current=true]')?.focus();
  };
  $("#reset").onclick = () => { reset(); search(); };
  $("#kinds").onclick = event => {
    const tab = event.target.closest("[data-kind]");
    if (tab) {kind=tab.dataset.kind; search(-1,false);}
  };
  results.onclick = event => {
    const hit = event.target.closest("[data-hit]");
    if (hit) pick(Number(hit.dataset.hit));
    else if (event.target.id === "more") more();
    else if (event.target.hasAttribute("data-reset")) {reset(); search();}
  };
  $("#detail").onclick = event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.side) proof(button.dataset.side);
    if (button.id === "add") updateSelection(active);
    if ("work" in button.dataset) follow(Number(button.dataset.work));
  };
  dialog.onclick = event => {
    const button = event.target.closest("button");
    if (!button) return;
    const d = button.dataset;
    if ("report" in d) {
      dialog.close(); reset();
      $("#project").value = d.report;
      $("#quality").value = "all";
      search();
    } else if ("remove" in d) {
      updateSelection(Number(d.remove)); basket();
    } else if ("goto" in d) {
      dialog.close(); reset();
      const i = Number(d.goto);
      $("#quality").value = "all";
      $("#project").value = entries[i].report;
      kind = entries[i].kind; search(i); pick(i);
    } else if (button.id === "download") download();
  };
  query.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(() => search(), 110);
  };
  for (const id of controls) $("#" + id).onchange = () => {
    if (id === "project" && $("#project").value !== "") $("#quality").value = "all";
    search();
  };
  document.addEventListener("keydown", event => {
    if (dialog.open || event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return;
    if (event.key === "/" && document.activeElement !== query) {
      event.preventDefault(); listView(); query.focus(); query.select();
    } else if (event.key === "Enter" && document.activeElement === query) {
      search(); query.blur(); if (active >= 0) pick(active);
    } else if (event.key === "Escape") {
      listView();
    } else if (event.target.closest(".hit") && ["ArrowDown","ArrowUp"].includes(event.key)) {
      const next = event.key==="ArrowDown" ? event.target.nextElementSibling : event.target.previousElementSibling;
      if (next?.matches(".hit")) {
        event.preventDefault();
        pick(Number(next.dataset.hit),false);
        next.focus();
      }
    }
  });
  search();
}
if (typeof document !== "undefined") start();

if (typeof module !== "undefined" && module.exports) {
  module.exports = {prepare, hits, brief, kinds, when, qc, groups, norm};
}
