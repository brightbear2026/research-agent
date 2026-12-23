#!/usr/bin/env node
// Read only the inert JSON in a generated index. Never evaluate the supplied HTML.
const {readFileSync} = require("node:fs");
const {dirname, resolve} = require("node:path");
const {parseArgs} = require("node:util");
const {prepare, hits, brief, kinds, when, qc, groups, norm} = require("../templates/research-index.js");

function main() {
  const {values, positionals} = parseArgs({allowPositionals:true, options:{
    index:{type:"string",default:"projects/research-index.html"},
    kind:{type:"string",default:"chapter"}, limit:{type:"string",default:"3"},
    quality:{type:"string",default:"current"}, proof:{type:"string",default:""},
    project:{type:"string"}, brief:{type:"boolean"}, help:{type:"boolean",short:"h"}
  }});
  if (values.help) {
    console.log([
      "node tools/search_research.cjs 关键词 [关键词...] [选项]",
      "--kind chapter|claim|paragraph    默认检索章节结论",
      "--quality current|pass|fail|unknown|old|all    默认隐藏被替代版",
      "--proof strong|counter|both|check|none    支持、反方或缺口筛选",
      "--project 课题目录名    --limit 1到50    --index 索引路径",
      "--brief    以 Markdown 输出所选结果及证据。默认仅输出摘要。"
    ].join("\n"));
    return;
  }
  const limit = Number(values.limit);
  if (!Number.isInteger(limit) || limit < 1 || limit > 50) throw Error("--limit 应为 1 到 50 的整数");
  if (!Object.hasOwn(kinds,values.kind)) throw Error("--kind 参数无效");
  if (!["current","pass","fail","unknown","old","all"].includes(values.quality)) throw Error("--quality 参数无效");
  if (!["","strong","counter","both","check","none"].includes(values.proof)) throw Error("--proof 参数无效");
  const html = readFileSync(values.index,"utf8");
  const token = '<script id="data" type="application/json">';
  const start = html.indexOf(token), end = html.indexOf("</script>",start);
  if (start < 0 || end < 0) throw Error("没有找到索引数据，请重新生成索引");
  const data = JSON.parse(html.slice(start+token.length,end));
  const project = values.project ? data.reports.findIndex(r => r.slug === values.project) : "";
  if (project === -1) throw Error("没有找到指定课题");
  const terms = [...new Set(norm(positionals.join(" ")).split(/\s+/).filter(Boolean))];
  const results = hits(prepare(data).rows,{...values,project,terms,work:null})[values.kind];
  const slice = results.slice(0,limit);
  if (values.brief && slice.length) {
    process.stdout.write(brief(data, slice.map(hit => hit.i), positionals.join(" ")));
    return;
  }
  console.log(kinds[values.kind] + "共匹配 " + results.length + " 条，显示 " + slice.length + " 条。");
  for (const {r,e} of slice) {
    const conditions = [e.conditions, ...(e.limits || []), ...e.gaps, ...r.warnings,
      r.replaced && "后续版本 " + r.replaced].filter(Boolean);
    console.log("\n" + [r.slug,e.chapter,e.id,e.heading].filter(Boolean).join(" / "));
    console.log([when(r),qc(r),groups(e),e.oppose && e.oppose.length + " 条反方材料"].filter(Boolean).join("，"));
    console.log(e.text);
    if (conditions.length) console.log(conditions.join(" "));
    console.log(resolve(dirname(values.index),decodeURIComponent(r.path)) + (e.anchor ? "#" + encodeURIComponent(e.anchor) : ""));
  }
}

try { main(); } catch (e) {
  console.error(e.message);
  process.exitCode = 1;
}
