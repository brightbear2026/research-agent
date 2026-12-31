"""Keep the original question, the author's interpretation and the answer distinct.

String matches are cues for a human review. Only the author can decide which
evidence supports a conclusion or whether an interpretation is appropriate.
"""
from __future__ import annotations

import re
import unicodedata


def _norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).casefold()


def _text(s):
    return isinstance(s, str) and _norm(s) not in {"", "-", "todo", "待填", "待定", "待核", "..."}


def _lex(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s).casefold().strip())


def _matches(text, phrase, rule):
    # Match the longest complete term first. "利润率" alone cannot attest to
    # "利润" when the author has explicitly marked the former as a proxy.
    terms = [phrase, *rule.get("aliases", []), *rule.get("proxies", [])]
    names = {_lex(s): s for s in terms}
    alternatives = sorted(names, key=len, reverse=True)

    def pattern(term):
        left = r"(?<![a-z0-9])" if term[0].isascii() and term[0].isalnum() else ""
        right = r"(?![a-z0-9])" if term[-1].isascii() and term[-1].isalnum() else ""
        return left + re.escape(term) + right

    regex = "|".join(pattern(t) for t in alternatives)
    body = _lex(text)
    found = dict.fromkeys(names[m[0]] for m in re.finditer(regex, body))
    nearby = rule.get("proxies", [])
    return [s for s in found if s not in nearby], [s for s in found if s in nearby]


def kickoff(brief, state, intents):
    """Validate before the first search. Legacy studies have no interpretation record."""
    records = brief.get("question_understanding")
    for frozen in ((state or {}).get("kickoff_understanding"),
                   (state or {}).get("outline_synthesis", {}).get("question_understanding")):
        if frozen is not None and frozen != records:
            raise ValueError("启动时登记的问题理解已变动，请保留原题、口径与容易混淆的问题")
    if "question_understanding" not in brief:
        return None
    if not brief.get("editorial_review") or not brief.get("synthesis_review"):
        raise ValueError("问题理解需要保留原题和总编辑复核")
    expected = {f"M{i}": q for i, q in enumerate(brief["questions"], 1)}
    if not isinstance(records, dict) or set(records) != set(expected):
        raise ValueError("question_understanding 须按原题顺序分别填写 M1、M2 等")
    for key, question in expected.items():
        item = records[key]
        if not isinstance(item, dict) or not all(_text(item.get(name)) for name in ("reading", "purpose", "near_miss")):
            raise ValueError(f"{key} 请写出对原题的理解 reading、读者想判断的事 purpose 和容易答错的问题 near_miss")
        if not _text(item.get("intent")) or item["intent"] not in intents:
            raise ValueError(f"{key} 请用 intent 指定原题要求的主要研究任务")
        if set(item) - {"reading", "purpose", "near_miss", "intent", "terms", "focus"}:
            raise ValueError(f"{key} 问题理解有未知字段，请按 references/synthesis.md 核对")
        if _norm(item["near_miss"]).rstrip("?") in {_norm(s).rstrip("?") for s in
                                                     (question, item["reading"], item["purpose"])}:
            raise ValueError(f"{key} near_miss 须指出另一个看似相关却不能替代原题的问题")
        terms = item.get("terms")
        if not isinstance(terms, dict) or not all(_text(k) and _text(v) for k, v in terms.items()):
            raise ValueError(f"{key} 用 terms 说明有歧义的词怎么理解。没有歧义可填空对象")
        focus = item.get("focus")
        if not isinstance(focus, dict) or not focus:
            raise ValueError(f"{key} 请用 focus 标明原题不能遗漏的关键词或短语")
        for phrase, rule in focus.items():
            if not _text(phrase) or _norm(phrase) not in _norm(question):
                raise ValueError(f"{key} focus 的“{phrase}”须来自用户原题，推断和释义另写")
            if not isinstance(rule, dict) or set(rule) - {"aliases", "proxies"}:
                raise ValueError(f"{key} “{phrase}”仅接受 aliases 和 proxies")
            labels = [phrase]
            for field in ("aliases", "proxies"):
                values = rule.get(field, [])
                if not isinstance(values, list) or not all(_text(s) for s in values):
                    raise ValueError(f"{key} {phrase}.{field} 须为短语数组")
                labels.extend(values)
            if len(set(map(_norm, labels))) != len(labels):
                raise ValueError(f"{key} “{phrase}”的同义表述与替代指标不能重叠")
            if not _matches(item["reading"], phrase, rule)[0]:
                raise ValueError(f"{key} 复述遗漏“{phrase}”，请核对原题或补充同义表述")
    return records


def outline(brief):
    """A decomposition can use other wording, provided the author links and explains it."""
    labels = brief["p0_question_text"]
    for key, item in brief["question_understanding"].items():
        link = brief["question_map"][key]
        if link["intent"] != item["intent"]:
            raise ValueError(f"{key} 大纲将原题的 {item['intent']} 改为了 {link['intent']}，请核对要回答的问题")
        bridges = link.get("bridges", {})
        if not isinstance(bridges, dict) or set(bridges) - set(item["focus"]):
            raise ValueError(f"{key} bridges 须按本题 focus 中的原词登记")
        for phrase, rule in item["focus"].items():
            if phrase in bridges:
                b = bridges[phrase]
                if not isinstance(b, dict) or b.get("part") not in link["parts"] or not _text(b.get("reason")):
                    raise ValueError(f"{key} “{phrase}”请关联本题的分章题并解释如何回答原题")
            elif not any(_matches(labels[p], phrase, rule)[0] for p in link["parts"]):
                raise ValueError(f"{key} 关联的分章题未覆盖“{phrase}”，请补题或用 bridges 说明如何推断")


def inspect(item, passages):
    """Inspect the lead answer only. A keyword in a heading or footnote is insufficient."""
    lead = passages[0] if passages else ""
    lead = re.sub(r"^(?:【研究判断】|判断|结论)[：:]?", "", lead)
    first = re.split(r"[。！？!?]", lead, maxsplit=1)[0]
    findings = []
    for phrase, rule in item["focus"].items():
        matches, proxies = _matches(lead, phrase, rule)
        early, indirect = _matches(first, phrase, rule)
        if not matches:
            issue = "proxy_only" if proxies else "missing"
        elif indirect and not early:
            issue = "proxy_first"
        else:
            continue
        findings.append({"focus": phrase, "issue": issue, "proxies": indirect or proxies})
    return {"intent": item["intent"], "reading": item["reading"], "purpose": item["purpose"], "terms": item["terms"],
            "near_miss": item["near_miss"], "lead": lead, "findings": findings}


def prompts(check):
    for finding in check["findings"]:
        phrase = finding["focus"]
        proxy = "、".join(finding["proxies"])
        if finding["issue"] == "proxy_first":
            yield f"开头先说了“{proxy}”。请先回答原题的“{phrase}”，再解释局部观察。"
        elif finding["issue"] == "proxy_only":
            yield f"首段提到“{proxy}”，还需回答“{phrase}”。核实两者是否能互相替代。"
        else:
            yield f"首段未找到“{phrase}”。请核对是否遗漏，或指出等义表达。"


def verify_answer(key, item, review, check):
    """A partial answer may name the actual target in its explicit limitation."""
    answer = review["answer"]
    limit = review["limit"]
    if _norm(answer) not in _norm(check["lead"]):
        raise ValueError(f"{key} 请从本题开头的直接回答摘录 answer，不能用后文的背景或理由代替")
    for phrase, rule in item["focus"].items():
        matched, proxy = _matches(answer, phrase, rule)
        if not matched and proxy:
            if review["status"] in ("partial", "unresolved") and _matches(limit, phrase, rule)[0]:
                continue
            raise ValueError(f"{key} 回答只提到“{'、'.join(proxy)}”，没有交代“{phrase}”。"
                             "请回答原题，或将未决部分和证据限制明确写出")


def evidence_checks(item, link, questions, excluded):
    """Locate potential substitutes in registered excerpts, omitting background-only records.

    A different language or a calculation from components can also cause a miss.
    The reviewer's assessment must explain the connection for a complete answer.
    """
    checks = []
    for phrase, rule in item["focus"].items():
        if not rule.get("proxies"):
            continue
        seen, adjacent = False, {}
        for part in link["parts"]:
            for i, pin in enumerate(questions[part].get("sources", [])):
                if i in excluded.get(part, []):
                    continue
                hits, proxies = _matches(pin["excerpt"], phrase, rule)
                seen |= bool(hits)
                if proxies:
                    adjacent[f"{part}/{i}"] = proxies
        if adjacent and not seen:
            checks.append({"focus": phrase, "sources": adjacent})
    return checks


def check_assessment(key, row, result):
    ctx = row["context"]
    for item in ctx.get("indirect_evidence", []):
        phrase = item["focus"]
        rule = ctx["understanding"]["focus"][phrase]
        present, substitutes = _matches(row["assessment"], phrase, rule)
        examples = {term for terms in item["sources"].values() for term in terms}
        note = f"{key} 已登记摘录可定位“{'、'.join(sorted(examples))}”，未直接定位“{phrase}”。请核对原文、译名或推算依据。"
        if row["status"] == "answered" and not (present and examples.intersection(substitutes)):
            raise ValueError(note + "如判断已完整回答，须在 assessment 解释两者的关系。")
        result["warnings"].append(note)
