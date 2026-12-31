"""Prepare and validate a local source review. This code never grades its own answers."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

if __package__:
    from . import adaptive, analysis_review, claim_support, discovery, editorial_review, inquiry, semantic_review, source_comparison, synthesis
    from .source_identity import background_sources, canonical_url_key
else:
    import adaptive
    import analysis_review
    import claim_support
    import discovery
    import editorial_review
    import inquiry
    import semantic_review
    import source_comparison
    import synthesis
    from source_identity import background_sources, canonical_url_key


FILE = "data/independent_review.json"
INPUTS = ("report/_assembled_report.md", "report/research_report.md", "data/claim_ledger.json",
          "data/chapter_meta.json", "data/citations.csv", "sources/delivery_brief.json",
          "data/analysis_review.json", "data/glossary.md")


def local(root, name):
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f"{name} 必须位于本课题内且不能是符号链接")
    return path


def policy(brief):
    mode = brief.get("review_policy", "legacy")
    if "review_policy" in brief and mode not in ("standard", "always"):
        raise ValueError("review_policy 应为 standard 或 always")
    return mode


def evidence_policy(brief):
    if "evidence_policy" not in brief:
        return None
    if brief["evidence_policy"] != "per_claim" or policy(brief) == "legacy":
        raise ValueError("evidence_policy 应为 per_claim，须同时登记 review_policy")
    return "per_claim"


def semantic_policy(brief):
    if "semantic_review" not in brief:
        return False
    if brief["semantic_review"] is not True or evidence_policy(brief) != "per_claim":
        raise ValueError("semantic_review 应为 true，需同时启用 per_claim 分项复核")
    return True


def _text(value):
    return isinstance(value, str) and value.strip() not in {"", "-", "待填", "待核", "TODO"}


def packet(root, *, require_questions=True, scan_only=False):
    digest = hashlib.sha256()
    data = {}
    for name in INPUTS:
        if scan_only and name not in ("data/chapter_meta.json", "data/citations.csv"):
            continue
        path = local(root, name)
        if not path.is_file() and name in ("data/analysis_review.json", "data/glossary.md"):
            continue
        raw = path.read_bytes()
        digest.update(name.encode() + b"\0" + hashlib.sha256(raw).digest())
        if name in ("data/chapter_meta.json", "data/citations.csv"):
            data[name] = raw.decode("utf-8-sig")
    chapters = json.loads(data["data/chapter_meta.json"])
    refs = {canonical_url_key(r["url"]) for r in csv.DictReader(io.StringIO(data["data/citations.csv"])) if r.get("url")}
    questions = {}
    for ch in chapters:
        sources = {s["source_id"]: s for s in ch["sources"]}
        evidence = {p["evidence_id"]: p for p in ch["data_points"]}
        for q in ch.get("research_questions", []):
            if q.get("priority") != "P0":
                continue
            key = ch["chapter_id"] + "/" + q["question_id"]
            if key in questions:
                raise ValueError(f"重复必答题 {key}")
            pins = []
            for eid in q.get("evidence_ids", []):
                point = evidence[eid]
                for loc in point.get("provenance", []):
                    sid = loc["source_id"]
                    if sid not in point["source_ids"]:
                        continue
                    url = sources[sid]["url"]
                    if (url and canonical_url_key(url) in refs and
                            all(_text(loc.get(k)) for k in ("locator", "excerpt", "access_date"))):
                        pins.append({"evidence_id": eid, "source_id": sid, "url": url,
                                     "locator": loc["locator"], "excerpt": loc["excerpt"]})
            questions[key] = {
                "question": q["question"], "answer": q.get("answer"), "status": q["status"],
                "gap": q.get("gap_reason"), "impact": q.get("decision_impact"), "sources": pins,
            }
            if "decision_response" in q:
                questions[key]["decision_response"] = q["decision_response"]
    if require_questions and not questions:
        raise ValueError("未登记 P0 必答题")
    return digest.hexdigest(), questions


def _snapshot(root, brief, *, questions=None, decision=None):
    """Read only the current topic. A decision-only scan also works on old archives."""
    if decision:
        questions = {}
    elif questions is None:
        _, questions = packet(root, require_questions=False, scan_only=True)
    chapters = json.loads(local(root, "data/chapter_meta.json").read_text(encoding="utf-8-sig"))
    with local(root, "data/citations.csv").open(encoding="utf-8-sig", newline="") as f:
        citations = list(csv.DictReader(f))
    local(root, analysis_review.REVIEW_PATH)
    local(root, ".research-workflow.json")
    entries = analysis_review.load(root, brief, chapters, citations)
    if decision:
        if decision not in entries:
            raise ValueError(f"未登记的分析问题 {decision}")
        entries = {decision: entries[decision]}
    return claim_support.contexts(questions, entries, chapters), semantic_review.decisions(entries)


def scan(root, brief, *, questions=None, decision=None):
    records, _ = _snapshot(root, brief, questions=questions, decision=decision)
    return records


def _background_indexes(root, brief, questions):
    """Compute exclusions per question, so an author can also study the same subject directly."""
    excluded = {}
    scoped = {k: v for k, v in brief["question_map"].items() if v.get("background_organizations")}
    if not scoped:
        return excluded
    chapters = json.loads(local(root, "data/chapter_meta.json").read_text(encoding="utf-8-sig"))
    with local(root, "data/citations.csv").open(encoding="utf-8-sig", newline="") as f:
        refs = list(csv.DictReader(f))
    sources = {(ch["chapter_id"], s["source_id"]): s for ch in chapters for s in ch["sources"]}
    for key, link in scoped.items():
        blocked = background_sources(link["background_organizations"], chapters, refs)
        excluded[key] = {
            part: [i for i, pin in enumerate(questions[part]["sources"])
                   if id(sources[part.split("/")[0], pin["source_id"]]) in blocked]
            for part in link["parts"]
        }
    return excluded


def _preview_body(root):
    path = local(root, "report/research_report.md")
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    if text.rstrip().endswith("# 研究报告标题\n\n> 待填充。"):
        return None
    return text


def editorial_view(root, brief, body=None):
    if not synthesis.plan(brief, adaptive.state_at(root)):
        raise ValueError("总编辑检查需要登记原题与 question_map")
    baseline = local(root, "report/_assembled_report.md").read_text(encoding="utf-8")
    if body is None:
        path = local(root, "report/research_report.md")
        body = path.read_text(encoding="utf-8") if path.is_file() else baseline
    return editorial_review.inspect(brief, baseline, body)


def prepare(root):
    """Use exclusive creation. Keep filled reviews intact even after reassembly."""
    digest, questions = packet(root)
    result = {"digest": digest, "mode": "", "author": "", "reviewer": "", "items": {}}
    for key, question in questions.items():
        result["items"][key] = {
            "context": question, "verdict": "", "source_index": None, "basis": "",
            "reason": "", "alternative": "", "change_if": "", "search_for": "", "stop_when": "",
        }
    brief = json.loads(local(root, "sources/delivery_brief.json").read_text(encoding="utf-8"))
    semantic = semantic_policy(brief)
    if evidence_policy(brief):
        records, decisions = _snapshot(root, brief, questions=questions)
        result["support"] = claim_support.template(records)
        if semantic:
            semantic_review.prepare(result, records, decisions)
    if synthesis.plan(brief, adaptive.state_at(root)):
        synthesis.prepare(result, brief, questions, local(root, "report/research_report.md").read_text(encoding="utf-8"),
                          _background_indexes(root, brief, questions))
        if brief.get("editorial_review"):
            editorial_review.prepare(result, editorial_view(root, brief))
    if brief.get("research_policy") == "adaptive":
        body = local(root, "report/research_report.md").read_text(encoding="utf-8")
        inquiry.prepare_review(result, inquiry.challenges(body, brief.get("challenges", [])))
    with local(root, FILE).open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")
    return result


def evaluate(root, brief, state, depth, *, body=None):
    """Return a scorecard section. A missing or unresolved required review fails strict QC."""
    result = {"mode": "not_required", "errors": [], "warnings": [], "follow_up": []}
    errors = result["errors"]
    try:
        rule = policy(brief)
        if state.get("outline_review_policy", rule) != rule:
            raise ValueError("评审要求与大纲阶段不一致")
        evidence = evidence_policy(brief)
        if state.get("outline_evidence_policy", evidence) != evidence:
            raise ValueError("分项核验要求与大纲阶段不一致")
        semantic = semantic_policy(brief)
        if state.get("outline_semantic_review", semantic) is not semantic:
            raise ValueError("语义复核要求与大纲阶段不一致")
        cross = source_comparison.policy(brief)
        if state.get("outline_cross_source_review", cross) is not cross:
            raise ValueError("跨来源复核要求与大纲阶段不一致")
        path = local(root, FILE)
        if state.get("outline_research_policy"):
            adaptive.policy(brief, state)
        original = synthesis.plan(brief, state)
        required = bool(original) or rule == "always" or (rule == "standard" and depth != "快速")
        if evidence and brief.get("analysis_plan"):
            required = True
        if discovery.policy(brief, state) and brief.get("p0_questions"):
            chapters = json.loads(local(root, "data/chapter_meta.json").read_text(encoding="utf-8-sig"))
            with local(root, "data/citations.csv").open(encoding="utf-8-sig", newline="") as stream:
                discoveries = discovery.inspect(chapters, list(csv.DictReader(stream)), brief["p0_questions"])
            result["signals"] = discoveries["signals"]
            result["follow_up"].extend(discoveries["follow_up"])
            errors.extend(f"{x['question']} {x['reason']}" for x in discoveries["follow_up"])
            for signal in discoveries["signals"]:
                target = signal.get("question") or "、".join(signal["evidence"])
                result["warnings"].append(f"{target} {signal['check']}")
            if discoveries["blocks"]:
                required = True
                if body is None:
                    body = local(root, "report/research_report.md").read_text(encoding="utf-8")
                visible = analysis_review._paragraphs(body)
                for key, block in discoveries["blocks"].items():
                    if body.count(block) != 1 or not analysis_review._paragraphs(block) <= visible:
                        errors.append(f"{key} 正文的决策说明被删改、隐藏或重复，请回到章节记录重新组装")
        challenges = {}
        manuscript = ""
        if brief.get("research_policy") == "adaptive" or state.get("outline_research_policy") == "adaptive":
            if brief.get("research_policy") != "adaptive":
                raise ValueError("自主研究策略与大纲不符")
            manuscript = local(root, "report/research_report.md").read_text(encoding="utf-8")
            challenges = inquiry.challenges(manuscript, brief.get("challenges", []))
            required = required or bool(challenges)
        if not path.exists() and not required:
            return result
        result["mode"] = "pending"
        if not path.exists():
            raise ValueError(f"缺少 {FILE}，请运行 tools/independent_review.py --root <课题目录> --prepare")
        form = json.loads(path.read_text(encoding="utf-8"))
        digest, questions = packet(root)
        if not isinstance(form, dict) or form.get("digest") != digest:
            raise ValueError("评审记录与当前稿件或证据不符，请保存旧记录后重新评审")
        items = form.get("items")
        if not isinstance(items, dict) or set(items) != set(questions):
            raise ValueError("评审项必须与当前 P0 必答题逐一对应")
        mode = form.get("mode")
        if mode not in ("independent", "self") or not all(_text(form.get(k)) for k in ("author", "reviewer")):
            errors.append("须登记作者、评审者和评审方式 independent 或 self")
        elif (form["author"].strip().casefold() == form["reviewer"].strip().casefold()) != (mode == "self"):
            errors.append("同一作者只能标记 self 自审，独立评审须另有评审者")
        else:
            result["mode"] = mode
            if mode == "self":
                result["warnings"].append("本稿由作者自审，未经独立评审")
        if evidence:
            records, decisions = _snapshot(root, brief, questions=questions)
            bindings = claim_support.validate(records, form.get("support"), result, _text)
            if semantic:
                semantic_review.validate(form, records, decisions, bindings, result, _text)
        if challenges or "challenges" in form:
            inquiry.validate_review(form, challenges, manuscript, result)
        if original:
            synthesis.validate(form, brief, questions,
                               body if body is not None else local(root, "report/research_report.md").read_text(encoding="utf-8"),
                               result, _background_indexes(root, brief, questions))
            if brief.get("editorial_review"):
                editorial_review.validate(form, editorial_view(root, brief, body), result)
        result["questions"] = len(questions)
        for key, q in questions.items():
            item = items[key]
            if not isinstance(item, dict) or item.get("context") != q:
                errors.append(f"{key} 评审上下文已改变，请按原始问题和证据重新复核")
                continue
            verdict = item.get("verdict")
            if verdict == "needs_research":
                target, stop = item.get("search_for"), item.get("stop_when")
                if not _text(target) or not _text(stop) or not _text(item.get("reason")):
                    errors.append(f"{key} 请说明补研原因、查找目标和停止条件")
                else:
                    result["follow_up"].append({"question": key, "reason": item["reason"],
                                                "search_for": target, "stop_when": stop})
                    errors.append(f"{key} 需定向补研：{target}。停止条件：{stop}")
                continue
            expected = "supported" if q["status"] == "answered" else "limited"
            if verdict != expected or not all(_text(item.get(k)) for k in ("reason", "alternative", "change_if")):
                errors.append(f"{key} 待复核：应为 {expected}，需填写依据、替代解释与改判条件")
            index = item.get("source_index")
            if q["status"] == "unanswered":
                if index is not None or item.get("basis"):
                    errors.append(f"{key} 未回答的问题不能登记为已核实")
            elif type(index) is not int or not 0 <= index < len(q["sources"]):
                errors.append(f"{key} 请选取本题已引用且有原文定位的证据（source_index 从 0 开始），缺少时回到章节补研")
            elif item.get("basis") not in ("original", "excerpt"):
                errors.append(f"{key} 需声明核对原文 original 或仅核对摘录 excerpt")
            elif item["basis"] == "excerpt":
                if q["status"] == "answered":
                    errors.append(f"{key} 只读摘录不能确认完整回答，请核原文或如实披露缺口")
                else:
                    result["warnings"].append(f"{key} 仅核对留存摘录，未复核原文")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error) as exc:
        errors.append(f"评审记录无效：{exc}")
    return result


def demo():
    """A standalone contrast using the same rule engine as a project scan."""
    print("模拟案例 · 同一个百分比能支持哪些结论？")
    source = "试点期间总工时减少 10%。"
    print(f"摘录　{source}")
    for claim in ("工时下降 10%", "高峰期可减少 10% 的人手", "工时增加 10%", "所有团队工时都减少 10%"):
        question = {"answer": claim, "status": "answered", "sources": [{"excerpt": source}]}
        records = claim_support.contexts({"sample": question}, {}, [])
        flags = semantic_review.scan(records, {})
        print(f"\n陈述　{claim}")
        if flags:
            for flag in flags:
                label = "需修正" if flag["level"] == "conflict" else "待复核"
                print(f"{label}　{flag['reason']}")
        else:
            print("未触发规则，仍需核对原文和适用范围。")


def main():
    p = argparse.ArgumentParser(description="为本课题的 P0 问题准备复核表，或核验已填记录")
    p.add_argument("--root", type=Path, help="课题目录，演示模式无需填写")
    action = p.add_mutually_exclusive_group()
    action.add_argument("--demo", action="store_true", help="演示相同数字下的语义差异，不读取课题")
    action.add_argument("--scan", action="store_true", help="只读检查数字、日期和语义差异，需另核原文")
    p.add_argument("--decision", help="仅扫描指定分析问题，如 D1")
    action.add_argument("--understanding", action="store_true", help="只读核对原题、主笔理解和关联的分章问题")
    action.add_argument("--editorial", action="store_true", help="只读对照每道原题的组装稿和交付稿，缺交付稿时预检组装稿")
    action.add_argument("--prepare", action="store_true", help="生成待填表，不覆盖已有评审")
    args = p.parse_args()
    if args.demo:
        if args.root is not None or args.decision is not None:
            p.error("--demo 不读取课题，请移除 --root 与 --decision")
        demo()
        return 0
    if args.root is None:
        p.error("请用 --root 指定课题目录")
    root = args.root.resolve()
    try:
        if args.decision and not args.scan:
            p.error("--decision 须与 --scan 一起使用")
        if args.understanding:
            brief = json.loads(local(root, "sources/delivery_brief.json").read_text(encoding="utf-8"))
            state = adaptive.state_at(root)
            synthesis.enabled(brief, state)
            if not brief.get("question_understanding"):
                raise ValueError("本课题还未登记 question_understanding，旧课题可继续使用原验收方式")
            if brief.get("question_map") or state.get("outline_synthesis"):
                synthesis.plan(brief, state)
            view = {}
            for key, item in brief["question_understanding"].items():
                parts = brief.get("question_map", {}).get(key, {}).get("parts", [])
                view[key] = {"question": brief["questions"][int(key[1:])-1], **item,
                             "parts": {p: brief["p0_question_text"][p] for p in parts}}
            print(json.dumps(view, ensure_ascii=False, indent=2))
            return 0
        if args.editorial:
            brief = json.loads(local(root, "sources/delivery_brief.json").read_text(encoding="utf-8"))
            preview = _preview_body(root)
            if preview is None:
                preview = local(root, "report/_assembled_report.md").read_text(encoding="utf-8")
                manuscript = "assembled"
            else:
                manuscript = "final"
            view = editorial_view(root, brief, preview)
            print(json.dumps({"manuscript": manuscript, "originals": view}, ensure_ascii=False, indent=2))
            return 0
        if args.scan:
            brief = json.loads(local(root, "sources/delivery_brief.json").read_text(encoding="utf-8"))
            records, decisions = _snapshot(root, brief, decision=args.decision)
            summary = {"missing_numbers": [], "missing_dates": [],
                       "semantic_flags": semantic_review.scan(records, decisions),
                       "decisions": decisions, "records": records}
            for key, ctx in records.items():
                for unit in ctx["units"]:
                    if unit.get("matches") == []:
                        summary["missing_" + unit["category"] + "s"].append(
                            {"key": key, "clause": unit["clause"], "figure": unit["figure"]})
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        if args.prepare:
            form = prepare(root)
            count = sum(len(row["checks"]) for row in form.get("support", {}).values())
            extra = f"，{count} 项分句及数字" if count else ""
            if "originals" in form:
                extra += f"，{len(form['originals'])} 项原题，{len(form['decision_checks'])} 张决策图"
            print(f"已创建 {FILE}，{len(form['items'])} 道分章题{extra}待复核。填写方法见 references/independent_review.md")
            return 0
        brief = json.loads(local(root, "sources/delivery_brief.json").read_text(encoding="utf-8"))
        state = local(root, ".research-workflow.json")
        state = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {}
        if not local(root, FILE).is_file():
            p.error(f"未找到 {FILE}，请先运行 --prepare")
        result = evaluate(root, brief, state, "标准")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(bool(result["errors"]))
    except FileExistsError:
        p.error(f"{FILE} 已存在，未覆盖。如需重新评审，请先将旧记录改名保存")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
