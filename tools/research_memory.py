#!/usr/bin/env python3
"""Build local research briefs, topic watches and a durable evidence review queue."""
from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
from datetime import date, datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, StrictUndefined

if __package__:
    from . import analysis_review, research_index as index
else:
    import analysis_review
    import research_index as index

PAGE = "research-memory.html"
STORE = ".research-memory"
WATCH = "research_watch.json"
MARKER = "<!-- research-agent:research-memory -->"
LABELS = {"accepted": "严格验收通过", "legacy": "历史资料，待重核", "qc_failed": "质检未通过",
          "qc_required": "未完成严格验收", "qc_stale": "验收后有改动", "retired": "已有替代版本"}
ROLES = {"support": "支持", "oppose": "反方", "conflict": "正反共用"}
TYPES = {"chapter": "章节结论", "claim": "主张", "decision": "决策问题"}
KINDS = {"changed": "依据或判断更新", "removed": "原判断移除", "watch": "专题新增资料",
         "status": "档案状态更新", "cross": "跨报告数值差异"}
FIELDS = {"role": "证据作用", "value": "取值", "unit": "单位", "definition": "定义",
          "stat_time": "时期", "region": "地区", "population_or_scope": "对象", "limits": "限制",
          "refs": "来源或引文", "missing": "缺失来源", "finding": "观察", "effects": "验证作用"}
SCOPE = ("definition", "unit", "region", "population_or_scope", "stat_time")


def read(path, default=None):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"无法解析 {path}") from exc


def key(*parts):
    return json.dumps(parts, ensure_ascii=False, separators=(",", ":"))


def day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return ""


def terms_list(terms):
    if not isinstance(terms, list) or any(not isinstance(t, str) or not t.strip() for t in terms):
        raise ValueError("关键词须为非空字符串组成的数组")
    return list(dict.fromkeys(t.strip() for t in terms))


def watches(root):
    path = root / WATCH
    if path.is_symlink():
        raise ValueError(f"{WATCH} 不能是符号链接")
    data = read(path, {})
    if not isinstance(data, dict) or any(not k.strip() or not terms_list(v) for k, v in data.items()):
        raise ValueError(f"{WATCH} 须为专题名称到关键词数组的映射")
    return {name: terms_list(terms) for name, terms in data.items()}


def status(folder, override):
    if override.get("superseded_by"):
        return "retired"
    qc = read(folder / "data/qc_debt.json", {})
    if not isinstance(qc, dict):
        raise ValueError(f"{folder.name} 质检记录格式有误")
    if qc.get("core_passed") is False:
        return "qc_failed"
    if "strict" in qc or "delivery_digest" in qc:
        return index.acceptance(folder)[0]
    return "legacy"


def material(ch):
    """Use the same scoped evidence joins as the archive search page."""
    catalog = index.Index()
    warnings = []
    for field in ("data_points", "sources", "claims"):
        values = ch.get(field, [])
        if not isinstance(values, list) or any(not isinstance(v, dict) for v in values):
            raise ValueError(f"{ch['chapter_id']} 的 {field} 格式错误")
    catalog.chapter(ch, index.Headings(), warnings)
    if warnings:
        raise ValueError(" / ".join(warnings))
    raw = {index.plain(s.get("source_id")): s for s in ch.get("sources", [])}

    def ref(i, locations=()):
        src = catalog.sources[i]
        origin = index.web_url(raw[src["id"]].get("origin_url")) or src["url"]
        return {"id": src["id"], "url": src["url"], "title": src["title"], "org": src["org"],
                "tier": src["tier"], "date": src["date"], "origin": index.canonical_url_key(origin),
                "quotes": sorted([[p["locator"], p["excerpt"]] for p in locations]),
                "location": src["location"], "limits": src["limits"]}

    claims = {index.plain(c.get("claim_id")): c for c in ch.get("claims", [])}
    for entry in catalog.entries:
        record = ch["chapter_conclusion"] if entry["kind"] == "chapter" else claims[entry["id"]]
        points = {}
        for role, label in ROLES.items():
            for number in entry[role]:
                p = catalog.points[number]
                refs = [ref(r["source"], r["locations"]) for r in p["refs"]]
                points[p["id"]] = {**p, "role": label, "refs": sorted(refs, key=lambda r: r["id"])}
        yield {**{k: entry[k] for k in ("chapter", "heading", "kind", "id", "text", "conditions",
                                        "decision", "time", "limits", "groups", "strong", "gaps")},
               "confidence": index.plain(record.get("confidence")),
               "points": points, "direct": [ref(i) for i in entry["refs"]]}


def decisions(folder, chapters):
    """Carry forward a decision, its uncertainty and each checked observation, never a vote."""
    if not (folder / "data/analysis_review.json").exists():
        return
    config = read(folder / "sources/delivery_brief.json", {})
    if not isinstance(config, dict):
        raise ValueError(f"{folder.name} 交付约定格式错误")
    with (folder / "data/citations.csv").open(encoding="utf-8-sig", newline="") as f:
        results = analysis_review.load(folder, config, chapters, list(csv.DictReader(f)))
    points = {(c["chapter_id"], p["evidence_id"]): p for c in chapters for p in c.get("data_points", [])}
    for did, result in results.items():
        evidence = {}
        for fact in result["facts"]:
            code = "/".join(fact[k] for k in ("chapter", "evidence", "source"))
            raw = points[fact["chapter"], fact["evidence"]]
            src = {"id": fact["source"], "url": index.web_url(fact["url"]),
                   "title": f"原文 [{fact['citation']}]", "org": "", "tier": fact["tier"] or "",
                   "origin": index.canonical_url_key(fact["url"]), "location": fact["locator"],
                   "quotes": [[fact["locator"], fact["excerpt"]]], "limits": []}
            evidence[code] = {k: index.plain(raw.get(k)) for k in (*SCOPE, "value")}
            evidence[code].update(id=code, role="观察", refs=[src], missing=[],
                                  limits=index.strings(raw.get("limitations")),
                                  finding=fact["finding"], effects=fact["effects"])
        yield {"chapter": "综合判断", "heading": result["question"], "kind": "decision", "id": did,
               "text": result["judgment"], "conditions": result["change_if"], "decision": result["action"],
               "time": "", "groups": result["independent_groups"], "strong": 0, "gaps": [], "direct": [],
               "limits": [result["comparison"], result.get("gap", "")], "points": evidence,
               "preferred": result["preferred"], "hypotheses": result["hypotheses"]}


def scan(root):
    reports, rows = {}, {}
    for folder, md, override in index.archives(root):
        slug = folder.name
        if re.search(r"-backup-\d{8}-\d{6}(-\d+)?$", slug):
            continue
        for rel in ("data/chapter_meta.json", "data/qc_debt.json", "sources/delivery_brief.json",
                    "data/analysis_review.json", "data/citations.csv", ".research-workflow.json"):
            if not (folder / rel).resolve().is_relative_to(folder.resolve()):
                raise ValueError(f"{slug} 元数据越界")
        title, cutoff, body = index.report_header(folder, md, override)
        if "待填充。" in body and "# 研究报告标题" in body:
            continue
        html = md.with_suffix(".html")
        target = html if html.is_file() and html.resolve().is_relative_to(folder.resolve()) else md
        report = {"title": title or slug, "cutoff": day(cutoff), "status": status(folder, override),
                  "path": quote(target.relative_to(root).as_posix()), "count": 0, "eligible": 0}
        reports[slug] = report
        workflow_state = read(folder / ".research-workflow.json", {})
        if (isinstance(workflow_state, dict) and workflow_state.get("workflow_status") in ("running", "planned")
                and report["status"] == "legacy"):
            report["status"] = "qc_required"
        meta = folder / "data/chapter_meta.json"
        if not meta.is_file():
            continue
        chapters = read(meta)
        if isinstance(chapters, dict):
            chapters = chapters.get("chapters")
        if not isinstance(chapters, list) or not chapters:
            raise ValueError(f"{slug} 章节元数据缺失或为空")
        seen, findings = set(), []
        for ch in chapters:
            if not isinstance(ch, dict) or not (cid := index.plain(ch.get("chapter_id"))) or cid in seen:
                raise ValueError(f"{slug} 缺少有效且唯一的章节编号")
            seen.add(cid)
            findings.extend(material(ch))
        findings.extend(decisions(folder, chapters))
        for row in findings:
            code = key(slug, row["chapter"], row["kind"], row["id"])
            if code in rows:
                raise ValueError(f"{slug} 判断编号重复")
            usable = (report["status"] in ("legacy", "accepted") and not row["gaps"] and
                      any(p["role"] in ("支持", "观察") and any(r["url"] for r in p["refs"])
                          for p in row["points"].values()))
            rows[code] = {**row, "slug": slug, "usable": usable}
            report["count"] += 1
            report["eligible"] += int(usable)
    return {"version": 1, "reports": reports, "rows": rows, "topics": watches(root)}


def pattern(term):
    words = r"[\s-]*".join(re.escape(s) for s in term.split())
    left = r"(?<![a-z0-9])" if term[0].isascii() and term[0].isalnum() else ""
    right = r"(?![a-z0-9])" if term[-1].isascii() and term[-1].isalnum() else ""
    return re.compile(left + words + right, re.I)


def rank(data, terms, exclude="", as_of=""):
    if as_of and not day(as_of):
        raise ValueError("截止日期应采用 YYYY-MM-DD")
    patterns = [pattern(t) for t in terms_list(terms)]
    ranked = []
    for code, row in data["rows"].items():
        report = data["reports"][row["slug"]]
        when = report["cutoff"]
        if not row["usable"] or row["slug"] == exclude or (as_of and (not when or when > day(as_of))):
            continue
        text = row["text"]
        if row["kind"] == "decision":
            text += " " + row["heading"] + " " + " ".join(row["limits"])
        hits = sum(bool(p.search(text)) for p in patterns)
        heading = sum(bool(p.search(row["heading"])) for p in patterns)
        if not hits and not heading:
            continue
        score = (bool(hits), row["kind"] == "decision", hits, heading, report["status"] == "accepted", bool(row["strong"]),
                 any(p["role"] == "反方" for p in row["points"].values()), when, row["groups"])
        ranked.append((score, code))
    return [code for _, code in sorted(ranked, reverse=True)]


def concise(value, limit=130):
    text = " ".join(index.plain(value).split())
    return text[:limit] + "…" if len(text) > limit else text or "—"


def changes(old, new):
    def diff(a, b, fields, prefix=""):
        for field, label in fields.items():
            if field == "refs":
                for sid in sorted({r["id"] for r in a[field] + b[field]}):
                    left, right = (next((r for r in x[field] if r["id"] == sid), {}) for x in (a, b))
                    for k, name in (("url", "链接"), ("origin", "原始来源"), ("tier", "层级"),
                                    ("org", "机构"), ("title", "标题"), ("date", "发布日期"),
                                    ("location", "定位"), ("quotes", "摘录"), ("limits", "限制")):
                        before, after = left.get(k), right.get(k)
                        if k == "url" and index.canonical_url_key(before or "") == index.canonical_url_key(after or ""):
                            continue
                        if before != after:
                            yield f"{prefix}{sid} {name} · {concise(before)} → {concise(after)}"
                continue
            if field == "confidence" and field not in a:
                continue
            if a.get(field) != b.get(field):
                yield f"{prefix}{label} · {concise(a.get(field))} → {concise(b.get(field))}"

    yield from diff(old, new, {"text": "原判断", "heading": "题目", "preferred": "倾向",
                               "hypotheses": "竞争性解释", "conditions": "适用条件", "time": "时间", "confidence": "置信度",
                               "decision": "决策含义", "limits": "限制", "direct": "直引来源",
                               "gaps": "关联缺口", "groups": "独立来源组数", "strong": "强来源组数"})
    for eid in sorted(old["points"].keys() | new["points"].keys()):
        before, after = old["points"].get(eid), new["points"].get(eid)
        if not before or not after:
            point = before or after
            yield f"{'移除' if before else '新增'}{point['role']}证据 {eid} · {concise(point['value'])}"
        else:
            yield from diff(before, after, FIELDS, f"{eid} ")


def comparisons(data):
    """Match only complete, same-period, same-source measurements from distinct reports."""
    groups = defaultdict(dict)
    for code, row in data["rows"].items():
        when = data["reports"][row["slug"]]["cutoff"]
        if not row["usable"] or not when:
            continue
        for p in row["points"].values():
            scope = tuple(p[k] for k in SCOPE)
            unknown = {"", "—", "-", "未知", "不详", "未披露", "未说明", "n/a", "null"}
            if any(v.lower() in unknown for v in scope) or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?%?", p["value"]):
                continue
            for ref in p["refs"]:
                if ref["origin"]:
                    groups[scope, ref["origin"]][code, p["id"]] = (when, row["slug"], p["value"])
    for (scope, origin), group in groups.items():
        for (code, eid), (when, slug, value) in group.items():
            for (other, pid), (later, target, updated) in group.items():
                if (target == slug or later <= when or value.endswith("%") != updated.endswith("%")
                        or Decimal(value.rstrip("%")) == Decimal(updated.rstrip("%"))):
                    continue
                other_row = data["rows"][other]
                yield (code, eid, target, other_row["chapter"], pid, value, updated, scope, origin)


def update(old, data):
    events = list(old.get("events", []))
    data["events"] = events
    if not old:
        return

    def add(kind, slug, subject, detail, code=""):
        events.append({"id": f"R{len(events)+1:05d}", "kind": kind, "slug": slug, "code": code,
                       "subject": subject, "detail": detail, "note": "",
                       "detected": datetime.now().astimezone().isoformat(timespec="seconds")})

    for slug, report in old["reports"].items():
        new = data["reports"].get(slug)
        if not new:
            add("status", slug, report["title"], ["本次未找到原报告，请检查目录或归档状态"])
            continue
        if new["status"] != report["status"]:
            add("status", slug, report["title"], [LABELS[report["status"]] + " → " + LABELS[new["status"]]])
        if report["count"] and not new["count"]:
            raise ValueError(f"{slug} 的结构化判断全部消失，保留上一次快照，请检查章节文件")
    for code, row in old["rows"].items():
        slug = row["slug"]
        current = data["rows"].get(code)
        if current:
            diff = list(changes(row, current))
            if diff:
                add("changed", slug, row["text"], diff, code)
        elif slug in data["reports"]:
            add("removed", slug, row["text"], [f"{row['chapter']} · {row['id']}"], code)
    for code, eid, target, chapter, pid, a, b, scope, origin in sorted(set(comparisons(data)) - set(comparisons(old))):
        row = data["rows"][code]
        add("cross", row["slug"], row["text"],
            [f"{row['chapter']} / {eid} 与 {target} / {chapter} / {pid} · {a} → {b}",
             " · ".join(scope), origin], code)
    for name, terms in data["topics"].items():
        if old["topics"].get(name) != terms:
            continue
        additions = defaultdict(list)
        prior = set(rank(old, terms))
        for code in rank(data, terms):
            if code not in prior:
                row = data["rows"][code]
                additions[row["slug"]].append(row["text"])
        for slug, hits in additions.items():
            add("watch", slug, name, [f"新增 {len(hits)} 条相关判断", *hits[:3]])


def samples(row, terms):
    """Show one representative item per side, preferring a directly traceable match."""
    if row["kind"] == "decision":
        for p in row["points"].values():
            ref = p["refs"][0]
            if ref["url"]:
                yield {"role": "观察", "evidence": p["id"], "value": p["finding"],
                       "source": ref, "locator": ref["location"], "limits": p["limits"]}
        return
    pats = [pattern(t) for t in terms]
    for label in ROLES.values():
        pairs = [(p, r) for p in row["points"].values() if p["role"] == label
                 for r in p["refs"] if r["url"]]
        if not pairs:
            continue

        def score(pair):
            p, ref = pair
            target = " ".join([p["definition"], p["value"], p["population_or_scope"], ref["title"]])
            return (sum(bool(rx.search(target)) for rx in pats), bool(ref["quotes"]), ref["tier"] in ("A", "B"))

        p, ref = max(pairs, key=score)
        loc = ref["quotes"][0][0] if ref["quotes"] else ref["location"]
        yield {"role": label, "evidence": p["id"], "value": " · ".join(filter(None, [
               p["definition"], p["value"], p["unit"], p["population_or_scope"], p["region"], p["stat_time"]])),
               "source": ref, "locator": loc, "limits": p["limits"] + ref["limits"]}


def select(data, codes, limit):
    seen, result = set(), []
    for code in codes:
        row = data["rows"][code]
        chapter = (row["slug"], row["chapter"])
        text = row["text"].rstrip("。")[:42]
        if chapter in seen or text in seen:
            continue
        seen.update([chapter, text])
        result.append(code)
        if len(result) == limit:
            break
    return result


def md_text(text):
    return re.sub(r"([\\\[\]<>*_~$!#\x60|])", r"\\\1", " ".join(text.split()))


def brief(data, terms, *, exclude="", as_of="", prefix="", limit=5):
    codes = select(data, rank(data, terms, exclude, as_of), limit)
    lines = [MARKER, "# 历史研究回查", "", "检索词　" + md_text(" / ".join(terms)),
             "资料截止　" + (day(as_of) or "按各报告原有日期"), "",
             "> 仅供历史复盘。旧判断可能已失效，不能直接用作当前结论。请按本题口径回看原文并独立查找反证。"
             "章节判断每种证据作用最多展示一条样本，来源组数按整条判断计算。", ""]
    if not codes:
        lines.append("未找到符合条件的结构化判断。请从原始资料开始调查。")
    for i, code in enumerate(codes, 1):
        row = data["rows"][code]
        report = data["reports"][row["slug"]]
        pending = [e["id"] for e in data.get("events", []) if not e["note"] and e["code"] == code]
        lines.extend([f"## {i}. {md_text(row['text'])}", "",
                      f"[{md_text(report['title'])}]({prefix}{report['path']}) · "
                      f"{report['cutoff'] or '截止日期未知'} · {LABELS[report['status']]}",
                      "", md_text(f"{row['slug']} / {row['chapter']} / {TYPES[row['kind']]} / {row['id']}") +
                      f"　{'观察材料' if row['kind'] == 'decision' else '支持材料'}共 {row['groups']} 组独立来源", ""])
        if pending:
            lines.extend(["**待复核 " + "、".join(pending) + "**　请先查看专题跟踪页的变化记录。", ""])
        if row["kind"] == "decision":
            choice = row["preferred"]
            verdict = row["hypotheses"][choice]["claim"] if choice else "未决，证据尚不能区分不同解释"
            lines.extend(["研究问题　" + md_text(row["heading"]), ""])
            for ident, option in row["hypotheses"].items():
                lines.append(f"- **{md_text(ident)}**　{md_text(option['claim'])} {md_text(option['prediction'])}")
            lines.extend(["", "解释选择　" + md_text(verdict), "",
                          "改判条件　" + md_text(row["conditions"]), "",
                          "建议核验　" + md_text(row["decision"]), ""])
        conditions = " / ".join(filter(None, [row["conditions"] if row["kind"] != "decision" else "",
                                             row["time"], *row["limits"]]))
        if conditions:
            lines.extend(["适用条件与限制　" + md_text(conditions), ""])
        for item in samples(row, terms):
            ref = item["source"]
            label = " · ".join(filter(None, [ref["tier"], ref["org"], ref["title"] or ref["id"]]))
            link = quote(ref["url"], safe=":/?%&=+-._~#,@")
            loc = " / ".join(filter(None, [item["locator"], *item["limits"]]))
            lines.append(f"- **{item['role']}** {md_text(item['evidence'])}　{md_text(item['value'])} "
                         f"[{md_text(label)}]({link}) " + md_text(loc))
        if row["kind"] != "decision" and not any(p["role"] == "反方" and any(r["url"] for r in p["refs"]) for p in row["points"].values()):
            lines.append("- 未列出可回查的反方原文，优先补查相反结果和失效条件。")
        lines.append("")
    return "\n".join(lines) + "\n"


def render(data):
    env = Environment(loader=FileSystemLoader(index.TEMPLATE_DIR), autoescape=True, undefined=StrictUndefined)
    topics = []
    for name, terms in data["topics"].items():
        codes = rank(data, terms)
        groups = defaultdict(list)
        for code in codes:
            groups[data["rows"][code]["slug"]].append(code)
        reports = sorted(groups, key=lambda slug: data["reports"][slug]["cutoff"], reverse=True)
        topics.append({"name": name, "terms": terms, "count": len(codes), "reports": [
            {"slug": slug, "count": len(groups[slug]), "rows": [
                (data["rows"][k], list(samples(data["rows"][k], terms)))
                for k in select(data, groups[slug], 3)]} for slug in reports]})
    return env.get_template("research-memory.html.j2").render(
        data=data, topics=topics, kinds=KINDS, labels=LABELS, marker=MARKER,
        eligible=sum(r["eligible"] for r in data["reports"].values()),
        pending=sum(not e["note"] for e in data["events"]),
        reports=sorted(data["reports"].items(), key=lambda x: x[1]["cutoff"], reverse=True))


def protect(path):
    if path.is_symlink():
        raise ValueError(f"不能写入符号链接 {path}")
    if path.exists():
        with path.open(encoding="utf-8") as fh:
            if MARKER not in fh.read(256):
                raise ValueError(f"保留已有文件 {path}")


def atomic(path, value):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        try:
            f.write(value)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


@contextmanager
def locked(store):
    """Serialize hosts sharing a projects folder. OS releases the lock after a crash."""
    if store.is_symlink() or (store / "lock").is_symlink():
        raise ValueError("知识库路径不能是符号链接")
    store.mkdir(exist_ok=True)
    with (store / "lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


def refresh(root, *, review=None):
    root = root.resolve()
    state = root / STORE / "state.json"
    page = root / PAGE
    with locked(state.parent):
        protect(page)
        if state.is_symlink():
            raise ValueError("快照不能是符号链接")
        old = snapshot(root)
        data = scan(root)
        if old.get("reports") and not data["reports"]:
            raise ValueError("未找到任何报告，已保留上次快照")
        update(old, data)
        if review:
            ident, note = review
            event = next((e for e in old.get("events", []) if e["id"] == ident), None)
            if not event or event["note"] or not note.strip():
                raise ValueError("请使用未复核的编号，并填写处理意见")
            event["note"] = note.strip()
            event["reviewed"] = datetime.now().astimezone().isoformat(timespec="seconds")
        html = render(data)
        if old != data or review:
            atomic(state, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        atomic(page, html)
        return data


def snapshot(root):
    state = root / STORE / "state.json"
    if state.is_symlink() or state.parent.is_symlink():
        raise ValueError("快照不能是符号链接")
    old = read(state, {})
    if state.exists() and (not isinstance(old, dict) or old.get("version") != 1 or
                           not isinstance(old.get("events"), list) or
                           not all(isinstance(old.get(k), dict) for k in ("reports", "rows", "topics"))):
        raise ValueError("快照格式或版本错误，已保留原文件")
    return old


def leads(root: Path, slug: str, terms: list[str], since: str, as_of: str) -> list[dict]:
    """Opt-in bibliography lookup. Never open previous judgments, reviews or the global snapshot."""
    if not slug or slug.startswith(".") or Path(slug).name != slug or "/" in slug or "\\" in slug:
        raise ValueError("只能选择一个直接子目录")
    if not day(since) or not day(as_of) or day(since) > day(as_of):
        raise ValueError("请提供有效的起止日期，格式 YYYY-MM-DD")
    folder = root / slug
    path = folder / "data/citations.csv"
    if folder.is_symlink() or not path.resolve().is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError("未找到所选课题的本地文献表")
    patterns = [pattern(t) for t in terms_list(terms)]
    found = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"publish_date", "access_date", "url", "title"} <= set(reader.fieldnames or []):
            raise ValueError("文献表缺少日期、标题或链接")
        for item in reader:
            published = day(item["publish_date"])
            accessed = day(item["access_date"])
            if not day(since) <= published <= accessed <= day(as_of):
                continue
            # No old report text, results, interpretation or quote enters the output.
            haystack = " ".join(item.get(k) or "" for k in ("author_org", "title"))
            url = index.web_url(item.get("url"))
            if url and any(rx.search(haystack) for rx in patterns):
                ident = index.canonical_url_key(url)
                if ident not in found or published > found[ident]["published"]:
                    found[ident] = {"url": url, "published": published, "accessed": accessed}
    return sorted(found.values(), key=lambda r: (r["published"], r["url"]), reverse=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", default=Path("projects"), type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("refresh")
    links = commands.add_parser("leads", help="只查指定文献表，按发布日期筛选，返回网址和日期")
    links.add_argument("--from-report", required=True)
    links.add_argument("--since", required=True)
    links.add_argument("--as-of", required=True)
    links.add_argument("terms", nargs="+")
    query = commands.add_parser("brief", help="仅供历史复盘，含原判断")
    query.add_argument("terms", nargs="+")
    query.add_argument("--as-of", default="")
    query.add_argument("--exclude", default="")
    action = commands.add_parser("review")
    action.add_argument("id")
    action.add_argument("--note", required=True)
    args = parser.parse_args()
    root = args.projects.resolve()
    try:
        if args.command == "leads":
            rows = leads(root, args.from_report, args.terms, args.since, args.as_of)
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        elif args.command == "brief":
            data = scan(root)
            old = snapshot(root)
            update(old, data)
            for event in data["events"][len(old.get("events", [])):]:
                event["id"] = "尚未登记，请刷新专题页"
            print(brief(data, args.terms, exclude=args.exclude, as_of=args.as_of,
                        prefix=quote(root.as_posix()) + "/"), end="")
        else:
            review = (args.id, args.note) if args.command == "review" else None
            data = refresh(root, review=review)
            print(f"{root / PAGE}  {len(data['reports'])} 份报告，{len(data['rows'])} 条结构化判断，"
                  f"{sum(r['eligible'] for r in data['reports'].values())} 条可回查，"
                  f"{sum(not e['note'] for e in data['events'])} 项待复核")
    except (ValueError, OSError, KeyError, TypeError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
